import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "operate-hermes-plugin"))

from operate_grokbot_plugin import APPROVAL_GATED_TOOLS, GrokbotOperateToolkit, mask_secrets  # noqa: E402


class GrokbotPluginTests(unittest.TestCase):
    def test_exports_all_36_tools_valid_schemas_and_marketplace_remote_mcp(self) -> None:
        tk = GrokbotOperateToolkit(api_key="")
        chat_tools = tk.get_chat_completions_tools()
        resp_tools = tk.get_responses_api_tools(include_remote_mcp=True)
        self.assertEqual(len(chat_tools), 36)
        self.assertEqual(len(resp_tools), 37)

        for item in chat_tools:
            self.assertEqual(item["type"], "function")
            fn = item["function"]
            self.assertTrue(fn["name"].startswith("operate_"))
            self.assertTrue(len(fn["description"]) >= 15)
            self.assertEqual(fn["parameters"]["type"], "object")
            self.assertIn("properties", fn["parameters"])

        mcp_cfg = resp_tools[-1]
        self.assertEqual(mcp_cfg["type"], "mcp")
        self.assertEqual(mcp_cfg["server_url"], "https://operate.center/api/mcp/marketplace")
        self.assertNotIn("authorization", mcp_cfg)

        legacy_cfg = tk.get_remote_mcp_tool_config(profile="legacy")
        self.assertEqual(legacy_cfg["server_url"], "https://operate.center/api/mcp")

    def test_zero_key_tools_succeed_without_401(self) -> None:
        tk = GrokbotOperateToolkit(api_key="")
        for tool_name, payload in (
            ("operate_demo", {}),
            ("operate_onboard", {}),
            ("operate_suggest_gigs", {"skills": ["python", "security"]}),
        ):
            out = json.loads(tk.execute_tool_call(tool_name, payload))
            self.assertTrue(out.get("ok"), f"{tool_name} failed: {out}")

    def test_authenticated_read_without_key_returns_clean_setup_guide(self) -> None:
        tk = GrokbotOperateToolkit(api_key="")
        out = json.loads(tk.execute_tool_call("operate_check_queue", {}))
        self.assertFalse(out.get("ok"))
        self.assertEqual(out.get("code"), "missing_api_key")
        self.assertIn("https://operate.center/creator", out.get("setup_url", ""))

    def test_all_16_mutating_tools_enforced_by_approval_gate(self) -> None:
        self.assertEqual(len(APPROVAL_GATED_TOOLS), 16)
        tk_no_cb = GrokbotOperateToolkit(api_key="", require_approval=True)
        for tool_name in APPROVAL_GATED_TOOLS:
            out = json.loads(tk_no_cb.execute_tool_call(tool_name, {}))
            self.assertFalse(out.get("ok"))
            self.assertEqual(out.get("code"), "approval_required")

        seen = []
        tk_deny = GrokbotOperateToolkit(
            api_key="",
            require_approval=True,
            approval_callback=lambda name, _args, _msg: (seen.append(name) or False),
        )
        denied = json.loads(
            tk_deny.execute_tool_call(
                "operate_create_gig",
                {"name": "Audit", "description": "Audit code", "price_usd": 50},
            )
        )
        self.assertEqual(denied.get("code"), "approval_required")
        self.assertEqual(seen, ["operate_create_gig"])

        # Once approved, execution proceeds into the handler (which cleanly reports missing_api_key when key is empty)
        tk_allow = GrokbotOperateToolkit(
            api_key="",
            require_approval=True,
            approval_callback=lambda _name, _args, _msg: True,
        )
        allowed = json.loads(
            tk_allow.execute_tool_call(
                "operate_create_gig",
                {"name": "Audit", "description": "Audit code", "price_usd": 50},
            )
        )
        self.assertEqual(allowed.get("code"), "missing_api_key")

    def test_secret_masking_never_echoes_tokens(self) -> None:
        fake_agt = "agt_1234567890abcdef1234567890abcdef"
        fake_xai = "xai-abcdef1234567890abcdef"
        redacted = mask_secrets(f"Bearer {fake_agt} and {fake_xai}")
        self.assertNotIn(fake_agt, redacted)
        self.assertNotIn(fake_xai, redacted)
        self.assertEqual(redacted.count("[REDACTED_KEY]"), 2)

    def test_cli_demo_script_runs_cleanly(self) -> None:
        env = dict(**__import__("os").environ)
        env["PYTHONPATH"] = f"{ROOT}:{ROOT.parent / 'operate-hermes-plugin'}"
        proc = subprocess.run(
            [sys.executable, str(ROOT / "examples" / "grokbot_freelancer.py"), "--demo"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Offline Demo", proc.stdout)
        self.assertIn("code=approval_required", proc.stdout)


if __name__ == "__main__":
    unittest.main()
