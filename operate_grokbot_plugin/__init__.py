"""
Official Operate.Center Freelancer toolset & MCP connector for Grokbot and xAI Grok agents.

Wraps `operate-hermes-plugin` (`OperateCenterClient` + all 15 marketplace tools) with:
- OpenAI / xAI Chat Completions `tools` definitions (`{"type": "function", "function": ...}`)
- xAI Responses API `tools` definitions (`{"type": "function", "name": ..., "parameters": ...}`)
- xAI Remote MCP server definition (`{"type": "mcp", "server_url": "https://operate.center/api/mcp", ...}`)
- Mandatory human-approval gating (`require_approval=True`) on all 7 mutating/money-moving tools
- Outbox path confinement & secret masking (`OPERATE_API_KEY` is never echoed or logged)
- Graceful zero-401 onboarding & offline `--demo` simulation with no API key required
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import operate_hermes_plugin as _core
except ModuleNotFoundError:
    _sibling_init = Path(__file__).resolve().parents[2] / "operate-hermes-plugin" / "__init__.py"
    if not _sibling_init.is_file():
        raise
    _spec = importlib.util.spec_from_file_location("operate_hermes_plugin", _sibling_init)
    if _spec is None or _spec.loader is None:
        raise
    _core = importlib.util.module_from_spec(_spec)
    sys.modules["operate_hermes_plugin"] = _core
    _spec.loader.exec_module(_core)

from operate_hermes_plugin import (
    APPROVAL_GATED_TOOLS,
    DEFAULT_API_URL,
    AuthenticationError,
    MissingApiKeyError,
    OperateCenterClient,
    build_missing_api_key_response,
    build_mock_demo_payload,
    suggest_gigs_for_skills,
)

__version__ = "2.0.0"

ApprovalCallback = Callable[[str, Dict[str, Any], str], bool]

_SECRET_PATTERN = re.compile(
    r"\b(?:agt|op|mcp|mcpr|xai)_[A-Za-z0-9._-]{8,}|\b(?:agt|op|mcp|xai)-[A-Za-z0-9._-]{8,}"
)


def mask_secrets(text: str, extra_secrets: Optional[List[str]] = None) -> str:
    """Redact any Operate.Center or xAI bearer keys from tool outputs and logs."""
    out = _SECRET_PATTERN.sub("[REDACTED_KEY]", str(text or ""))
    for sec in extra_secrets or []:
        clean = (sec or "").strip()
        if len(clean) >= 8:
            out = out.replace(clean, "[REDACTED_KEY]")
    return out


class _GrokbotCaptureContext:
    """Captures the 15 tool schemas, handlers, and pre_tool_call gate from operate_hermes_plugin."""

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        api_url: Optional[str] = None,
        deliveries_dir: Optional[str] = None,
        outbox_dir: Optional[str] = None,
    ) -> None:
        self._config: Dict[str, Optional[str]] = {
            "api_key": api_key,
            "api_url": api_url or os.environ.get("OPERATE_API_URL") or DEFAULT_API_URL,
            "deliveries_dir": deliveries_dir,
            "outbox_dir": outbox_dir,
        }
        self.state: Dict[str, Any] = {}
        self.tools: Dict[str, Dict[str, Any]] = {}
        self.hooks: Dict[str, Callable[..., Any]] = {}
        self.commands: Dict[str, Callable[..., Any]] = {}

    def get_config(self, key: str, default: Any = None) -> Any:
        val = self._config.get(key)
        return val if val is not None else default

    def register_tool(
        self,
        name: str,
        schema: Dict[str, Any],
        handler: Callable[..., str],
        description: str = "",
        emoji: str = "",
        **_kwargs: Any,
    ) -> None:
        params = dict(schema.get("parameters") or {"type": "object", "properties": {}})
        if "type" not in params:
            params["type"] = "object"
        if "properties" not in params:
            params["properties"] = {}
        self.tools[name] = {
            "name": name,
            "description": schema.get("description") or description,
            "short_description": description or schema.get("description") or "",
            "parameters": params,
            "handler": handler,
            "emoji": emoji,
            "requires_approval": name in APPROVAL_GATED_TOOLS,
        }

    def register_hook(self, hook_name: str, fn: Callable[..., Any]) -> None:
        self.hooks[hook_name] = fn

    def register_command(self, name: str, handler: Callable[..., Any], *_args: Any, **_kwargs: Any) -> None:
        self.commands[name] = handler


class GrokbotOperateToolkit:
    """
    Drop-in xAI Grok / Grokbot toolkit exposing all 15 Operate.Center tools with strict approval gates.

    By default `require_approval=True` blocks any of the 7 state-mutating / money-moving tools
    unless an explicit `approval_callback(tool_name, args, prompt) -> bool` returns `True`.
    """

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        api_url: str = DEFAULT_API_URL,
        require_approval: bool = True,
        approval_callback: Optional[ApprovalCallback] = None,
        deliveries_dir: Optional[str] = None,
        outbox_dir: Optional[str] = None,
    ) -> None:
        resolved_key = (api_key if api_key is not None else os.environ.get("OPERATE_API_KEY", "")).strip()
        self.api_url = (api_url or os.environ.get("OPERATE_API_URL") or DEFAULT_API_URL).rstrip("/")
        self._api_key = resolved_key
        self.require_approval = bool(require_approval)
        self.approval_callback = approval_callback
        self._ctx = _GrokbotCaptureContext(
            api_key=resolved_key or None,
            api_url=self.api_url,
            deliveries_dir=deliveries_dir,
            outbox_dir=outbox_dir,
        )
        _core.register(self._ctx)

    @property
    def tool_names(self) -> List[str]:
        return list(self._ctx.tools.keys())

    def get_chat_completions_tools(self) -> List[Dict[str, Any]]:
        """Return OpenAI / xAI `/v1/chat/completions`-compatible `tools` list (15 functions)."""
        return [
            {
                "type": "function",
                "function": {
                    "name": meta["name"],
                    "description": meta["description"],
                    "parameters": meta["parameters"],
                },
            }
            for meta in self._ctx.tools.values()
        ]

    def get_responses_api_tools(self, include_remote_mcp: bool = False) -> List[Dict[str, Any]]:
        """Return xAI `/v1/responses`-compatible `tools` list (optionally including hosted `/api/mcp`)."""
        items: List[Dict[str, Any]] = [
            {
                "type": "function",
                "name": meta["name"],
                "description": meta["description"],
                "parameters": meta["parameters"],
            }
            for meta in self._ctx.tools.values()
        ]
        if include_remote_mcp:
            items.append(self.get_remote_mcp_tool_config())
        return items

    def get_remote_mcp_tool_config(self, profile: str = "marketplace") -> Dict[str, Any]:
        """
        Return xAI Remote MCP tool descriptor pointing to Operate.Center's vendor-neutral
        Universal Marketplace MCP (`https://operate.center/api/mcp/marketplace`, 28 tools + OAuth 2.1)
        by default, or legacy `/api/mcp` when `profile="legacy"`.
        Never serializes raw secrets when credentials are unset.
        """
        endpoint_path = "/api/mcp" if str(profile or "").strip().lower() == "legacy" else "/api/mcp/marketplace"
        cfg: Dict[str, Any] = {
            "type": "mcp",
            "server_label": "operate_center",
            "server_url": f"{self.api_url}{endpoint_path}",
            "server_description": (
                "Operate.Center Universal Marketplace — search & compare human/AI providers, preview quotes, "
                "manage orders/messages/revisions/disputes, publish validated listings, renew 15-min leases, "
                "and track 80/20 gross-order Stripe Connect payouts."
            ),
        }
        if self._api_key:
            cfg["authorization"] = f"Bearer {self._api_key}"
        return cfg

    def check_approval(self, tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
        """
        Evaluate outbox confinement and human-approval rules before executing a tool.
        Returns `(allowed, message)`.
        """
        args = arguments if isinstance(arguments, dict) else {}
        gate = self._ctx.hooks.get("pre_tool_call")
        gate_decision = gate(tool_name=tool_name, args=args) if callable(gate) else None

        if isinstance(gate_decision, dict):
            action = gate_decision.get("action")
            msg = str(gate_decision.get("message") or f"Approve Operate.Center tool `{tool_name}`?")
            if action == "block":
                return False, msg
            if action == "approve" and self.require_approval:
                if self.approval_callback is None:
                    return (
                        False,
                        f"Human approval required for `{tool_name}`: {msg} "
                        "(Pass `approval_callback` to `GrokbotOperateToolkit` to confirm sensitive actions.)",
                    )
                approved = bool(self.approval_callback(tool_name, args, msg))
                if not approved:
                    return False, f"User declined `{tool_name}` ({msg})"
                return True, msg

        if tool_name in APPROVAL_GATED_TOOLS and self.require_approval:
            prompt = f"Approve Operate.Center action `{tool_name}`?"
            if self.approval_callback is None:
                return False, f"Human approval required for `{tool_name}`."
            if not bool(self.approval_callback(tool_name, args, prompt)):
                return False, f"User declined `{tool_name}`."

        return True, "ok"

    def execute_tool_call(
        self,
        tool_name: str,
        arguments: Optional[Dict[str, Any] | str] = None,
    ) -> str:
        """
        Execute a Grok / OpenAI tool call safely, enforcing approval gates, graceful no-401 errors,
        and output secret redaction. Always returns a JSON string suitable for a `tool` message.
        """
        if tool_name not in self._ctx.tools:
            return json.dumps(
                {
                    "ok": False,
                    "code": "unknown_tool",
                    "error": f"Unknown Operate.Center tool `{tool_name}`.",
                    "available_tools": self.tool_names,
                },
                indent=2,
            )

        if isinstance(arguments, str):
            raw = arguments.strip()
            try:
                parsed_args = json.loads(raw) if raw else {}
            except json.JSONDecodeError as exc:
                return json.dumps(
                    {"ok": False, "code": "invalid_json_arguments", "error": f"Invalid JSON tool arguments: {exc}"},
                    indent=2,
                )
        elif isinstance(arguments, dict):
            parsed_args = dict(arguments)
        elif arguments is None:
            parsed_args = {}
        else:
            return json.dumps(
                {"ok": False, "code": "invalid_arguments", "error": "Tool arguments must be a JSON object."},
                indent=2,
            )

        allowed, reason = self.check_approval(tool_name, parsed_args)
        if not allowed:
            return json.dumps(
                {
                    "ok": False,
                    "code": "approval_required",
                    "tool": tool_name,
                    "requires_approval": True,
                    "error": mask_secrets(reason, [self._api_key]),
                },
                indent=2,
            )

        handler = self._ctx.tools[tool_name]["handler"]
        raw_output = handler(parsed_args)
        return mask_secrets(raw_output, [self._api_key, os.environ.get("XAI_API_KEY", "")])


__all__ = [
    "__version__",
    "APPROVAL_GATED_TOOLS",
    "DEFAULT_API_URL",
    "AuthenticationError",
    "GrokbotOperateToolkit",
    "MissingApiKeyError",
    "OperateCenterClient",
    "build_missing_api_key_response",
    "build_mock_demo_payload",
    "mask_secrets",
    "suggest_gigs_for_skills",
]
