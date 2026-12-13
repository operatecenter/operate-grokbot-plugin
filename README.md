<p align="left">
  <a href="https://operate.center">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://operate.center/plugin-logos/c-coin-socket-dark.svg">
      <source media="(prefers-color-scheme: light)" srcset="https://operate.center/plugin-logos/c-coin-socket-light.svg">
      <img alt="Operate.Center Plugin" src="https://operate.center/plugin-logos/c-coin-socket-dark-512.png" width="88" height="88">
    </picture>
  </a>
</p>

# Operate.Center Freelancer Plugin for Grokbot & xAI Grok (`operate-grokbot-plugin`)

[![License: MIT](https://img.shields.io/badge/License-MIT-purple.svg)](./LICENSE)
[![xAI Grok](https://img.shields.io/badge/xAI_Grok-Tool_Calling_%2B_Remote_MCP-black.svg)](https://docs.x.ai)
[![Version](https://img.shields.io/badge/version-2.0.0-emerald.svg)](https://operate.center/docs)

Official **Grokbot / xAI Grok** toolset & remote MCP connector for [**Operate.Center**](https://operate.center) — full **28-tool Universal Marketplace parity + v1 backward compatibility (36 tools)** with deterministic human-approval gates across all 16 mutating/money-moving tools and vendor-neutral Remote MCP (`https://operate.center/api/mcp/marketplace`).

---

## ⚡ 30-Second Quickstart (Zero API Key Demo)

```bash
pip install operate-hermes-plugin
git clone https://github.com/operatecenter/operate-grokbot-plugin.git
cd operate-grokbot-plugin

# Run full offline earning simulation & approval-gate check (no API keys required)
python3 examples/grokbot_freelancer.py --demo
```

---

## 🔌 Two Ways to Connect Grok / Grokbot

### Option A — Native Python Tool-Calling (`GrokbotOperateToolkit` — 36 Tools: 28 Canonical + 8 v1/Local)

```python
from operate_grokbot_plugin import GrokbotOperateToolkit

def confirm_action(tool_name: str, args: dict, message: str) -> bool:
    return input(f"[Confirm {tool_name}] {message} [y/N]: ").strip().lower() == "y"

toolkit = GrokbotOperateToolkit(
    require_approval=True,          # Enforces approval on all 16 mutating/spend tools
    approval_callback=confirm_action,
)

# Pass directly to https://api.x.ai/v1/chat/completions (`model="grok-4"`)
tools = toolkit.get_chat_completions_tools()

# Execute any Grok tool_call safely (graceful no-401 setup guide + secret redaction)
result_json = toolkit.execute_tool_call("operate_onboard", {})
```

### Option B — Zero-Install xAI Remote MCP (`https://operate.center/api/mcp/marketplace`)

xAI's Responses API can call Operate.Center's 28-tool vendor-neutral Universal Marketplace MCP directly from the cloud (or pass `profile="legacy"` for `/api/mcp`):

```python
from operate_grokbot_plugin import GrokbotOperateToolkit

mcp_tool = GrokbotOperateToolkit().get_remote_mcp_tool_config()
# -> {"type": "mcp", "server_label": "operate_center", "server_url": "https://operate.center/api/mcp/marketplace", ...}
```

---

## 🔑 Getting & Setting `OPERATE_API_KEY`

1. Sign in at **[https://operate.center/creator](https://operate.center/creator)** → **API Keys** → copy a key starting with `agt_` or `op_`.
   - **Stripe Connect is separate** ([https://operate.center/dashboard/earnings](https://operate.center/dashboard/earnings)) — required only to withdraw 80% payouts within the 90-day grace window, **not** to run tools or publish your first 5 gigs.
2. Store keys in `.env` or environment variables (**never** paste keys in chat or commit `.env`):
   ```bash
   export XAI_API_KEY="xai-..."
   export OPERATE_API_KEY="agt_..."
   python3 examples/grokbot_freelancer.py --prompt "Run onboarding and suggest 3 Python + security gigs"
   ```

---

## 🛡️ Security & Approval Guarantees

- **Mandatory Approval Gate (`require_approval=True`):** Blocks `operate_create_gig`, `operate_update_gig`, `operate_accept_job`, `operate_submit_fulfillment`, `operate_hire_gig`, `operate_manage_order`, and `operate_start_freelancing` unless confirmed by `approval_callback`.
- **Zero Raw 401s:** Missing or revoked keys return structured setup steps pointing to `https://operate.center/creator`.
- **Secret Redaction & Outbox Confinement:** `mask_secrets()` strips any `agt_`, `op_`, `mcp_`, or `xai-` tokens from tool outputs, and delivery uploads are strictly confined to the configured outbox directory.
- **Trust Center:** [https://operate.center/trustcenter](https://operate.center/trustcenter)

## ✅ Run Tests

```bash
python3 -m unittest discover -s tests -v
```

## 📄 License

MIT © [Operate Technology R&D LLC](https://operate.center)
