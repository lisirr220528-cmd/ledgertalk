<div align="center">

# 📒 LedgerTalk

**An AI bookkeeping assistant for students — keep your books in plain language.**

![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Fetch.ai](https://img.shields.io/badge/Fetch.ai-uAgent-1B1B3A?style=for-the-badge)
![License: MIT](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)
![Merry Shipmas 2026](https://img.shields.io/badge/Merry_Shipmas-2026-red?style=for-the-badge)

[![Website](https://img.shields.io/badge/Website-xinyiyh.xyz-2F81F7?style=flat-square)](https://xinyiyh.xyz)

</div>

LedgerTalk is an AI bookkeeping assistant built for students living on a monthly allowance. Chat with it in plain Chinese — it splits, categorises and records your entries, tracks your budget, and tells you how much you can spend each day. It runs as a **Fetch.ai uAgent** (hireable on ASI:One / Agentverse) and was built for **Merry Shipmas 2026**. Learn more at [xinyiyh.xyz](https://xinyiyh.xyz).

## ✨ Features

| Feature | What it does |
| --- | --- |
| 💬 Plain-language entry | Type things like `买零食12.53晚饭18` — LedgerTalk splits and records each item |
| 🗂️ Auto-categorisation | Entries are sorted into spending categories automatically |
| 🎯 Budget tracking | See how much of your monthly budget is left, plus your daily allowance |
| ❓ Ask anytime | Ask `还剩多少` to check your remaining budget |
| 🤖 Fetch.ai agent | Hire LedgerTalk on ASI:One / Agentverse as a uAgent |
| 🌐 No-login demo | `demo.html` in this repo runs the same local parser in your browser |

## 🏗️ Architecture

LedgerTalk is a Python-based Fetch.ai uAgent: a local, deterministic parser turns plain-Chinese messages into structured bookkeeping entries (amount, category, income/expense), updates your budget state, and replies with your remaining budget and daily allowance. The same parser powers the no-login `demo.html` page, so the web demo and the agent behave consistently. Details of each module are in *How it works* below.

---

# LedgerTalk — hire a bookkeeping agent

LedgerTalk is a Fetch.ai uAgent you can hire on ASI:One to keep your books in plain Chinese. Send **买零食12.53晚饭18** and it splits, categorises and records both entries, then reports how much of your monthly budget is left and your daily allowance. Ask **还剩多少** anytime. Built for students living on a monthly allowance.

- **Live agent (ASI:One):** https://asi1.ai/ai/agent1qwajcr78sgr0fl4xfxz4hdkhvr5dy0pt5926xnvdwhg4j3gn5fxpw0zma83
- **Agentverse profile:** https://agentverse.ai/agents/details/agent1qwajcr78sgr0fl4xfxz4hdkhvr5dy0pt5926xnvdwhg4j3gn5fxpw0zma83/profile
- **Demo page:** `demo.html` in this repo (no-login, same local parser)

## Try it

```
生活费3000到了
买零食12.53晚饭18
退款20，昨天买的零食退了
和室友AA晚饭60，我付了30
还剩多少
```

Handles multi-entry split, refunds as offsets (not income), AA splits (only your share), automatic categories, and living-expense-period balance + daily allowance. Each hirer's ledger is isolated and persisted in `ctx.storage`.

## How it works

- `agentverse_paste.py` — the deployed Agentverse **hosted** agent (single file, Agent Chat Protocol, parser inlined).
- `agent.py` — local mailbox uAgent version.
- `agent_tools.py` — tool layer (`parse_transactions`, `record_message`, `get_summary`, `handle_message`) for agent frameworks.
- `bookkeeping.py` — parser + Markdown ledger + summary CLI. Parsing is local and deterministic: no LLM key, no per-message cost.
- `nebius_llm.py` — optional **Nebius Token Factory** LLM parser (OpenAI-compatible, `https://api.tokenfactory.nebius.com/v1/`), enabled by setting `NEBIUS_API_KEY`; falls back to the local parser.

## Run locally

```bash
pip install -r requirements.txt
export AGENT_SEED_PHRASE="your-own-long-random-seed"
python3 agent.py          # local mailbox agent
python3 run_tests.py      # 20-case parser suite
python3 test_agent_tools.py
python3 bookkeeping.py "买零食12.53晚饭18"
```

Optional Nebius parsing:

```bash
export NEBIUS_API_KEY="your-token-factory-key"   # never commit keys
python3 nebius_llm.py
```

## Merry Shipmas

Built for Merry Shipmas 2026 — Fetch.ai "Get your agent hired" (main) + Nebius Token Factory (power-up). See `SUBMISSION.md`.
