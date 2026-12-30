<div align="center">

# 📒 LedgerTalk

**A Chinese-language bookkeeping agent that helps students turn everyday chat messages into a categorized ledger and track their monthly allowance.**

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Fetch.ai](https://img.shields.io/badge/Fetch.ai-uAgent-1B1B3A?style=for-the-badge)
![License: MIT](https://img.shields.io/badge/License-MIT-green?style=for-the-badge)
![Merry Shipmas 2026](https://img.shields.io/badge/Merry_Shipmas-2026-red?style=for-the-badge)

[ASI:One chat](https://asi1.ai/ai/agent1qwajcr78sgr0fl4xfxz4hdkhvr5dy0pt5926xnvdwhg4j3gn5fxpw0zma83) · [Agentverse profile](https://agentverse.ai/agents/details/agent1qwajcr78sgr0fl4xfxz4hdkhvr5dy0pt5926xnvdwhg4j3gn5fxpw0zma83/profile) · [Website](https://xinyiyh.xyz)

</div>

LedgerTalk is a [Fetch.ai uAgent](https://uagents.fetch.ai/) built for **Merry Shipmas 2026**. Both chat agents use a local, rule-based parser, so recording expenses does not require an LLM API key. Optional LLM parsing, including **Nebius Token Factory**, is available as a separate Python module, through the command-line tool, and in the tool layer when `LEDGERTALK_USE_LLM=1` is set together with an API key.

## Demo

The conversation below was generated with the local agent tool layer. The first message is dated **2026-12-08**; the rest are dated **2026-12-12**.

| User message | Meaning |
| --- | --- |
| 生活费3000到了 | My monthly allowance of 3,000 yuan arrived. |
| 买零食12.53晚饭18 | Snacks cost 12.53; dinner cost 18. |
| 退款20，昨天买的零食退了 | Got a 20-yuan refund for snacks bought yesterday. |
| 和室友AA晚饭60，我付了30 | Split a 60-yuan dinner with my roommate; I paid 30. |
| 还剩多少 | How much do I have left? |

```text
> 生活费3000到了
已记录：收入 ¥3000 生活费｜生活费3000到了
剩余 ¥3000.00，日均可用 ¥96.77。

> 买零食12.53晚饭18
已记录：支出 ¥12.53 餐饮｜买零食12.53
已记录：支出 ¥18 餐饮｜买零食12.53晚饭18
剩余 ¥2969.47，日均可用 ¥109.98。

> 退款20，昨天买的零食退了
已记录：退款 ¥20 餐饮｜退款20，昨天买的零食退了
剩余 ¥2989.47，日均可用 ¥110.72。

> 和室友AA晚饭60，我付了30
已记录：支出 ¥30 餐饮｜和室友AA晚饭60，我付了30
剩余 ¥2959.47，日均可用 ¥109.61。

> 还剩多少
本期已花 ¥60.53，退款 ¥20.00，剩余 ¥2959.47，距下期 27 天，日均可用 ¥109.61。
```

Parsing `买零食12.53晚饭18` on 2026-12-12 produces two structured entries:

```json
[
  {"date": "2026-12-12", "type": "支出", "amount": "12.53", "category": "餐饮", "note": "买零食12.53"},
  {"date": "2026-12-12", "type": "支出", "amount": "18", "category": "餐饮", "note": "买零食12.53晚饭18"}
]
```

All amounts are in Chinese yuan (CNY). Entry types are `收入` (income), `支出` (expense), and `退款` (refund).

To try LedgerTalk without installing anything, chat with the [agent on ASI:One](https://asi1.ai/ai/agent1qwajcr78sgr0fl4xfxz4hdkhvr5dy0pt5926xnvdwhg4j3gn5fxpw0zma83), or open [`demo.html`](demo.html) in a browser. Since v6 the browser demo embeds the same rule parser as the hosted agent, transpiled to JavaScript, so it gives the same replies, rejections and summaries. It keeps entries only in the current page.

## Features

- **Multiple entries in one message.** The local parser recognizes category keywords followed by amounts, such as `午饭25，打车18`, even when entries are written without separators.
- **Automatic categories.** Expenses are categorized as 餐饮 (food), 交通 (transport), 通讯 (phone and internet), 订阅 (subscriptions), 学习 (education), or 生活 (daily living). Unmatched entries fall back to 其他 (other).
- **Refunds and shared bills.** Refunds are recorded separately and added back to the balance rather than counted as income. For a shared bill, include `AA` and what you personally paid, for example `和室友AA晚饭60，我付了30`; only your own payment is recorded.
- **Relative and explicit dates.** Use `今天`, `昨天`, `前天`, `大前天`, or a date such as `12月10日`, `2026-12-10`, or the Chinese-numeral form `十二月十日`. Undated entries use today in `Asia/Shanghai`, and each clause can carry its own date. Relative weekdays such as `本周一`, `这周一`, and `上周一` resolve to that day, with weeks starting on Monday. Future dates (`明天`, `后天`, `下周`, `次周一`, a later weekday in `本周` or `这周`, `明年`, or a date after today) are rejected with a message instead of being recorded. This also applies to `星期` and `礼拜` forms and to whitespace inside these weekday expressions. By convention, a weekday without a prefix, such as `周三`, `星期五`, `礼拜天`, or `周日`, refers to that day of the current week in `Asia/Shanghai`, with Monday as the first day. If that day is later than today, the entry is rejected; if it is today or earlier, that date is recorded. Recurring expressions such as `每周三`, `每周末`, and `每个周末` are not treated as a specific date. `周末`, `星期末`, and `礼拜末` mean Saturday of the current week, including with `本` or `这`; if that Saturday is in the future, the entry is rejected, and on Saturday or Sunday it is recorded as that Saturday. `下周末` and `次周末` are future dates and are rejected. Greetings such as `周末愉快` and `周末快乐`, and publication names such as `周末版`, are not treated as dates. Before parsing, all Unicode format characters (category Cf, including zero-width characters, word joiner, byte order mark, bidirectional marks, and soft hyphen), variation selectors (U+FE00–U+FE0F and U+E0100–U+E01EF), and U+034F (combining grapheme joiner) are removed and whitespace is normalized. A line break inside a date is removed, while a line break between entries still separates them. Invalid dates such as `2026-02-30` are rejected.
- **Allowance-based budget periods.** The earliest income entry categorized as `生活费` (for example `生活费3000到了`) sets the start of the budget cycle, counting only entries dated today or earlier. Periods repeat monthly from that original date and end on the same day of the following month, or on the last day of a shorter month. Each boundary is calculated from the original date, so a cycle starting January 31 starts its next periods on the last day of February and then on March 31. Additional allowance recorded in the same or a later period adds to income; it does not start a new period. When a period ends, the next one starts automatically and the previous balance carries forward, including a negative balance. Entries dated before the first allowance are not included in period summaries.
- **Balance and daily allowance.** Ask `还剩多少` to see spending, refunds, remaining balance, days left, and the daily allowance. The balance is the carried-over amount plus this period's income, minus this period's expenses, plus this period's refunds. The daily allowance is the remaining balance divided by the number of days until the next period. If no allowance has been recorded, the reply shows spending and refunds for the current calendar month instead.
- **Separate ledgers per user.** Both chat agents keep one ledger per sender address and communicate using the Agent Chat Protocol.
- **Command line and Python API.** Save a Markdown ledger from the terminal, or embed the tool layer in another application.
- **Optional LLM parsing.** Use Nebius Token Factory or another OpenAI-compatible API, with a fallback to local rules if the LLM call fails. If the local rules recognize no entries, the LLM result is discarded and nothing is recorded. The local rules always determine the number, order, dates, types, amounts, and any specific (non-`其他`) categories of entries. LLM entries are matched one-to-one to same-amount rule entries using type, note text overlap, category agreement, and positional order (when extra same-amount LLM entries exist, an extra entry of a different type, or one without a note-overlap anchor, cannot preempt an anchored rule entry; if the rule note has no content tokens, a matching specific category also serves as an anchor). This does not resolve every ambiguity: if two LLM entries have the same amount, the same type, and equally generic or equally matching notes with no distinguishing lexical anchor, matching falls back to category, date, positional proximity, and input order. An extra entry that happens to tie with the intended one can therefore still supply the note. A matched LLM entry can only refine `note` and fill `category` when the rules fell back to `其他`; rule-parsed dates and specific categories are never overwritten, and extra or unmatched LLM entries are discarded.

## Architecture

```mermaid
flowchart TD
    User["Student"] -->|"Agent Chat Protocol"| Local["Local uAgent<br/>agent.py"]
    User -->|"Agent Chat Protocol"| Hosted["Agentverse hosted agent<br/>agentverse_paste.py<br/>inlined local parser"]
    Terminal["Terminal"] --> CLI["CLI<br/>bookkeeping.py"]
    Browser["Browser"] --> Demo["Browser demo<br/>demo.html (same rule parser)"]

    Local --> Tools["Tool layer<br/>agent_tools.py"]
    Tools --> Core["Local parser and summaries<br/>bookkeeping.py"]
    CLI --> Core
    CLI -.->|"optional LLM_API_KEY"| Other["OpenAI-compatible API"]

    Script["Custom Python script"] --> Nebius["Optional Nebius parser<br/>nebius_llm.py"]
    Nebius -.->|"optional NEBIUS_API_KEY"| TF["Nebius Token Factory"]
    Nebius -.->|"no key or failure"| Core

    Local --> DB[("SQLite ledger per sender<br/>ledger_store.py")]
    Hosted --> Store[("Agentverse ctx.storage per sender")]
    CLI --> MD[("Markdown ledger")]
```

| Version | Use it for | Ledger storage |
| --- | --- | --- |
| [`agent.py`](agent.py) | Running your own mailbox agent locally and connecting it to Agentverse | SQLite file via [`ledger_store.py`](ledger_store.py), `LEDGERTALK_DB` (default `data/ledgertalk.sqlite3`); read again after a restart if that file remains on disk |
| [`agentverse_paste.py`](agentverse_paste.py) | Deploying a self-contained hosted agent on Agentverse | Agentverse `ctx.storage`, keyed by `ledger:<sender>`; platform retention unknown |
| [`bookkeeping.py`](bookkeeping.py) | Bookkeeping from the terminal | Markdown file, `ledger.md` by default |
| [`demo.html`](demo.html) | A quick no-login browser demonstration | Current page memory only |

The hosted agent carries its own copy of the parser and summary rules from `bookkeeping.py`, kept in sync with it, so both versions apply the same date, amount, and currency checks. The hosted agent stores ledgers in Agentverse `ctx.storage`; it does not use the local SQLite file.

## Quick start

Requires Python 3.10 or later (the requirement of the pinned `uagents==0.25.5`). The commands below use a macOS/Linux shell.

### 1. Install

```bash
git clone https://github.com/lisirr220528-cmd/ledgertalk.git
cd ledgertalk
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

The CLI, local parser, tool layer, and tests use only the Python standard library. This installation was tested in a fresh virtual environment on Linux with Python 3.13.5.

### 2. Set environment variables

```bash
export AGENT_SEED_PHRASE="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export AGENT_PORT=8001

# Optional: Nebius Token Factory parsing (not used by the chat agents)
# python -m pip install openai
# export NEBIUS_API_KEY="your-token-factory-key"
# export NEBIUS_MODEL="Qwen/Qwen3-30B-A3B-Instruct-2507"   # optional override
```

Save your seed phrase somewhere safe and reuse it to keep the same agent address. `AGENT_SEED_PHRASE` is required: if it is unset, empty, or equal to the old public development seed `ledgertalk-dev-seed-change-me`, `agent.py` refuses to start and exits with an error. Optionally set `LEDGERTALK_DB` to choose the SQLite ledger file (default `data/ledgertalk.sqlite3`). Keep the seed and any API keys out of version control.

[`.env.example`](.env.example) lists the basic settings, but LedgerTalk does **not** load `.env` files automatically. Export variables in your shell or configure them in your hosting environment.

### 3. Run the agent

```bash
python agent.py
```

On a successful start with the default port, the terminal shows output like this (abridged):

```text
INFO:     [LedgerTalk]: Starting agent with address: agent1...
INFO:     [LedgerTalk]: Agent inspector available at https://agentverse.ai/inspect/?uri=http%3A//127.0.0.1%3A8001&address=agent1...
INFO:     [LedgerTalk]: Starting server on http://0.0.0.0:8001 (Press CTRL+C to quit)
INFO:     [LedgerTalk]: Starting mailbox client for https://agentverse.ai
WARNING:  [LedgerTalk]: Agent mailbox not found: create one using the agent inspector
INFO:     [uagents.registration]: Registration on Almanac API successful
WARNING:  [uagents.registration]: I do not have enough funds to register on Almanac contract
...
INFO:     [LedgerTalk]: Manifest published successfully: AgentChatProtocol
INFO:     [LedgerTalk]: Agent registration status updated to active
```

The address depends on your seed phrase. The mailbox warning is expected until you connect the agent in the next step. In a fresh-environment test, the warning about funds for the Almanac contract appeared, but registration on the Almanac API still succeeded and the agent became active. To check that the server is responding, open `http://127.0.0.1:8001/agent_info`, which returns the same address, the port, and the agent type (`mailbox`). Stop the agent with **Ctrl+C**.

### 4. Connect the local agent to Agentverse

Follow the [Fetch.ai mailbox guide](https://uagents.fetch.ai/docs/agentverse/mailbox):

1. Keep `agent.py` running and open the **Agent inspector** URL from the terminal in a browser on the same machine. Sign in to [Agentverse](https://agentverse.ai/).
2. If Chrome blocks access to the local agent, allow **Local network access** for the site. See the mailbox guide for the browser setting.
3. In the [Local Agent Inspector](https://uagents.fetch.ai/docs/agentverse/inspector), click **Connect** and select **Mailbox**. No code changes are needed because `agent.py` already sets `mailbox=True`.
4. Wait for the terminal to log `Successfully registered as mailbox agent in Agentverse`. The agent then appears among your agents on Agentverse with a **Mailbox** tag.
5. Open the agent's dashboard. Check that the chat protocol is listed under **Protocols** in **Profile**, then use **Chat with Agent** to open a chat on ASI:One. Send `生活费3000到了` to start a ledger. The agent must be running to process messages immediately; the mailbox holds incoming messages until the agent collects them.

Use a separate mailbox for each local agent. On the free tier, log in to Agentverse at least once every 30 days to prevent the mailbox or hosted agent from being deactivated ([Agentverse subscriptions and quotas](https://docs.agentverse.ai/documentation/advanced-usages/agentverse-subscriptions-and-quotas)).

The startup above was tested locally. Connecting an account mailbox requires a signed-in Agentverse account; those connection steps are taken from the official documentation.

### Agentverse hosted deployment

[`agentverse_paste.py`](agentverse_paste.py) is the self-contained hosted version. It has a separate copy of the parser and writes each sender's ledger to Agentverse `ctx.storage` and reads it back when handling later messages; how long Agentverse keeps this storage is unknown. Use this file for hosted deployment; the root `agent.py` imports other local modules and configures a local mailbox agent.

1. Sign in to [Agentverse](https://agentverse.ai/) and open the **Agents** tab. Click **+ Launch an Agent**, choose **Generate Agent**, and enter a short description such as "A Chinese-language bookkeeping assistant for students." See [Hosted Agents](https://docs.agentverse.ai/documentation/create-agents/hosted-agents).
2. Open the new agent and select **Build**. Replace the contents of the hosted `agent.py` with the entire contents of [`agentverse_paste.py`](agentverse_paste.py). If the generated project contains other files, make sure the entry point is the LedgerTalk code. See the [Hosted Code Editor](https://docs.agentverse.ai/documentation/create-agents/hosted-code-editor) and [chat protocol guide](https://docs.agentverse.ai/documentation/getting-started/enable-chat-protocol).
3. Apply the changes and start the agent with **Run** ([Allowed Imports](https://docs.agentverse.ai/documentation/advanced-usages/allowed-imports) describes this control). The hosted chat agent needs no environment variables or secrets. See [Hosted agent variables and secrets](#hosted-agent-variables-and-secrets).
4. Check **Build → Agent Logs** for errors. If the agent is stopped, start it from its dashboard.
5. In **Profile → Protocols**, confirm that the Agent Chat Protocol appears. The file already registers it with `agent.include(protocol, publish_manifest=True)`.
6. Send `生活费3000到了`, then `午饭25，打车18`, and `还剩多少` using **Chat with Agent** or the **Testing** tab. Inspect the stored ledger under **Build → Agent Storage**.
7. Complete the profile, README, handle, and description so users can discover the agent on Agentverse and ASI:One ([setup guide](https://docs.agentverse.ai/documentation/agent-discovery/setup-guide)).

Developers working locally can alternatively use the [Agentverse CLI](https://docs.agentverse.ai/documentation/advanced-usages/agentverse-cli), whose `avctl hosting deploy` command deploys a hosted agent or updates and restarts an existing one. The hosted deployment steps above follow the official documentation; a new hosted deployment was not performed for this README.

## Usage

### Chat commands

| Input | Result |
| --- | --- |
| `生活费3000到了` | Records allowance income; the earliest such entry sets the monthly budget cycle, and later ones add to income |
| `工资1200` | Records other income without starting a new allowance period |
| `午饭25，打车18` | Records a food expense and a transport expense |
| `昨天晚饭30` | Records yesterday's dinner |
| `花了15买礼物` | Records a generic expense in 其他 |
| `退款20，昨天买的零食退了` | Records a refund dated today, when the refund was reported |
| `和室友AA晚饭60，我付了30` | Records only the 30 yuan you paid |
| `还剩多少` | Reports the current period's balance without recording anything |
| `今天没花钱` | Records nothing |

Use Arabic numerals for amounts, with at most two decimal places (for example `12.53`). `毛` and `角` are tenths of a yuan and `分` is a hundredth: `15毛` is 1.5 yuan, `5分` is 0.05 yuan, and `3块2毛5分` is 3.25 yuan. Clock times and durations, such as `19点5分`, `19:30`, `3小时`, and `20分钟`, are not amounts: `晚饭19点5分 25` records 25 yuan, while `晚饭19点5分` asks for an amount. Amounts written with Chinese numerals are rejected with a request to use Arabic digits. If a shared-bill message does not state your payment with `我付了`, `我出了`, or `我支付了`, the message is not recorded and the parser asks you to add `我付了X`.

Balance queries are recognized by these phrases: `还剩多少`, `剩多少钱`, `余额多少`, `还有多少`, `花了多少`, `已花多少`, `支出了多少`, `日均多少`, `查账`, and `汇总`. A message that combines transactions and a query, such as `晚饭18，还剩多少`, records the transactions first and then reports the balance.

### Command line

```bash
python bookkeeping.py --ledger ledger.md --date 2026-12-08 "生活费3000到了"
python bookkeeping.py --ledger ledger.md --date 2026-12-12 "午饭25，打车18"
python bookkeeping.py --ledger ledger.md --date 2026-12-12 "还剩多少"

# Interactive mode; type quit, exit, or q to leave
python bookkeeping.py
```

- `--ledger` sets the Markdown ledger path (default: `ledger.md`).
- `--date` sets the date used as "today" in `YYYY-MM-DD` format (default: the system date).

The CLI appends entries to a Markdown table:

```markdown
| 日期 | 类型 | 金额(¥) | 分类 | 说明 |
|---|---|---:|---|---|
| 2026-12-08 | 收入 | 3000 | 生活费 | 生活费3000到了 |
| 2026-12-12 | 支出 | 25 | 餐饮 | 午饭25 |
| 2026-12-12 | 支出 | 18 | 交通 | 打车18 |
```

### Python API

```python
from agent_tools import LedgerTalkTools

tools = LedgerTalkTools()  # in memory
# tools = LedgerTalkTools(ledger_path="ledger.md")  # persist to Markdown

preview = tools.parse_transactions("买零食12.53晚饭18", today="2026-12-12")
print(preview["entries"])  # does not store anything

tools.handle_message("生活费3000到了", today="2026-12-08")
print(tools.handle_message("买零食12.53晚饭18", today="2026-12-12")["reply"])
print(tools.get_summary(today="2026-12-12")["summary"])
```

`record_message(text, today=None)` parses and stores entries and returns them with a summary. `handle_message()` decides between a balance query and a new record. `tool_specs()` returns JSON schemas that other agent frameworks can use to register these functions. `LedgerTalkTools()` keeps entries in memory; `LedgerTalkTools(ledger_path="ledger.md")` persists to a Markdown file; `LedgerTalkTools(store=LedgerStore(path), owner=sender)` persists to SQLite. By default the tool layer uses the local parser. With `LEDGERTALK_USE_LLM=1` and a key, it also asks the LLM, but only when the local parser found at least one entry. If the local parser found none, nothing is recorded and the user is asked to resend the message with an amount. An empty LLM result, or one with fewer entries than the local parser found, keeps all local results. Otherwise each local entry keeps its type and amount. LLM entries are grouped by amount and matched one-to-one with local entries in the same amount bucket, using the type, note, category, date, and positional signals described above; each LLM entry can be used at most once, and extra or unmatched LLM entries are discarded. The local rules keep their parsed dates and specific (non-`其他`) categories. A matched LLM entry can only refine the `note`, fill `category` when the local category is `其他` (or empty), or fill `date` only if the local date itself is empty. Empty or missing LLM fields leave the local values unchanged.

### Optional Nebius Token Factory parsing

`nebius_llm.py` sends the message to `https://api.tokenfactory.nebius.com/v1/` and normalizes the model's response into the same entry format. This matches the base URL in the current [Nebius Token Factory API documentation](https://docs.tokenfactory.nebius.com/api-reference/introduction).

**Default model:** `Qwen/Qwen3-30B-A3B-Instruct-2507`. This is a low-cost multilingual instruct model. Nebius lists it as available on [serverless public endpoints](https://nebius.com/models/Qwen/Qwen3-30B-A3B-Instruct-2507) and supports structured output for it. The previous default at commit `99b3a03`, `moonshotai/Kimi-K2.5`, was removed from Nebius Token Factory Serverless on **June 22, 2026** ([Nebius deprecation notice](https://docs.tokenfactory.nebius.com/june-2026-deprecation-notice)). Nebius does not automatically redirect requests for removed models; apply the patch or set `NEBIUS_MODEL` when using that commit. To use another model, set `NEBIUS_MODEL`.

Create an API key in [Nebius Token Factory](https://tokenfactory.nebius.com/), install the optional dependency, and list the models available to your account ([listing models](https://docs.tokenfactory.nebius.com/api-reference/examples/list-of-models)):

```bash
python -m pip install openai
export NEBIUS_API_KEY="your-token-factory-key"

curl https://api.tokenfactory.nebius.com/v1/models \
  -H "Authorization: Bearer $NEBIUS_API_KEY"
```

You can also copy a model ID from the **Models** page in Nebius Token Factory. Choose a text-generation model and check the [recent deprecation notices](https://docs.tokenfactory.nebius.com/model-deprecations-december-2026). For example, the [November 2026 notice](https://docs.tokenfactory.nebius.com/november-2026-deprecation-notice) names `moonshotai/Kimi-K3` as a replacement for older Kimi models.

```bash
# Optional: override the default model with an ID from your model list
# export NEBIUS_MODEL="Qwen/Qwen3-30B-A3B-Instruct-2507"
python nebius_llm.py
```

```python
from nebius_llm import parse_with_fallback

entries = parse_with_fallback("买零食12.53晚饭18", today="2026-12-12")
print(entries)
```

`parse_with_fallback()` uses Nebius when `NEBIUS_API_KEY` is set and falls back to the local parser when the key is missing or the call raises an error. Calling `nebius_parse()` directly raises an error if no key is configured. Export `NEBIUS_MODEL` before running Python to override the default.

`parse_with_fallback()` and `bookkeeping.parse_transactions()` return no entries, without calling the LLM, if the local rules recognize none. The lower-level `nebius_parse()` and `llm_parse()` functions return the LLM's own validated output and do not save anything. The Nebius module only returns parsed entries; it does not save them. The tool layer calls it only when `LEDGERTALK_USE_LLM=1` and `NEBIUS_API_KEY` are both set. Setting `NEBIUS_API_KEY` alone does not change how the chat agents or `bookkeeping.py` parse messages.

To use Nebius from the CLI, configure the CLI's generic OpenAI-compatible variables instead:

```bash
export LLM_API_KEY="your-token-factory-key"
export LLM_BASE_URL="https://api.tokenfactory.nebius.com/v1/"
export LLM_MODEL="Qwen/Qwen3-30B-A3B-Instruct-2507"   # or replace with an ID from your model list
python bookkeeping.py "晚饭18"
```

The endpoint and model status were checked against Nebius documentation on December 29, 2026. No Nebius API key was available, so live Nebius requests could not be tested here; the model list requires authentication. Without a key, the local fallback was tested successfully.

## Configuration

The following table applies to the local agent, the local tool layer, and the command line. See the hosted-agent section below for `agentverse_paste.py`.

| Variable | Default | Used by | Description |
| --- | --- | --- | --- |
| `AGENT_SEED_PHRASE` | None (required) | `agent.py` (local agent identity) | Secret seed that determines the local agent's identity. Missing, empty, or the public development seed: the agent refuses to start |
| `LEDGERTALK_DB` | `data/ledgertalk.sqlite3` | `agent.py` (opens `ledger_store.LedgerStore`) | SQLite file for local agent ledgers, one ledger per sender |
| `LEDGERTALK_USE_LLM` | Unset (off) | `agent_tools.py` (`LedgerTalkTools.handle_message`, also used by local `agent.py`) | Set to `1`, `true`, or `yes` together with `NEBIUS_API_KEY` or `LLM_API_KEY` to let the tool layer try LLM parsing |
| `AGENT_PORT` | `8001` | `agent.py` (local agent server) | Local agent port |
| `NEBIUS_API_KEY` | Unset | `nebius_llm.py`; `agent_tools.py` (when `LEDGERTALK_USE_LLM` is on) | Enables Nebius Token Factory parsing; requires the `openai` package |
| `NEBIUS_MODEL` | `Qwen/Qwen3-30B-A3B-Instruct-2507` | `nebius_llm.py` | Nebius model name, read on each call. Optional override |
| `LLM_API_KEY` | Unset | `bookkeeping.py` (CLI); `agent_tools.py` (when `LEDGERTALK_USE_LLM` is on and no Nebius key is set) | Enables a generic OpenAI-compatible LLM for CLI parsing |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | `bookkeeping.py` (CLI and `agent_tools.py` generic LLM path) | Base URL for the generic LLM API |
| `LLM_MODEL` | `gpt-4o-mini` | `bookkeeping.py` (CLI and `agent_tools.py` generic LLM path) | Model for the generic LLM API |

The CLI and Nebius calls use a 15-second timeout. If an LLM request fails, it prints a warning and uses the local parser. Disable LLM parsing by unsetting the relevant API key. The "Used by" column lists the files that read each variable. Handling messages in the hosted agent uses only its inlined local parser and none of these variables.

### Hosted agent variables and secrets

The chat handler in [`agentverse_paste.py`](agentverse_paste.py) reads **no environment variables or secrets**, so a normal hosted deployment needs none. The file creates its agent with `Agent()`, and Agentverse manages the hosted agent's identity. Its ledgers and duplicate-message replies use Agentverse `ctx.storage`, which the platform provides through the message context.

The hosted file also contains two helper functions copied from `bookkeeping.py`: `parse_transactions()` and `llm_parse()`. The registered chat handler does not call either one, so setting these variables does not enable LLM parsing for hosted chat:

| Variable | Read by in `agentverse_paste.py` | Default |
| --- | --- | --- |
| `LLM_API_KEY` | `parse_transactions()`, `llm_parse()` | Unset |
| `LLM_BASE_URL` | `llm_parse()` | `https://api.openai.com/v1` |
| `LLM_MODEL` | `llm_parse()` | `gpt-4o-mini` |

These are the only environment-variable reads in the hosted file. The copied LLM helper also depends on `json`, `sys`, and `urllib`, which the hosted file does not import, so it would fail if called directly unless those imports were added.

Agentverse provides environment variables and credentials for hosted agents under **Build → Agent Settings** ([Hosted Code Editor](https://docs.agentverse.ai/documentation/create-agents/hosted-code-editor)). They can also be managed with the Agentverse CLI command `avctl hosting secret set` ([Agentverse CLI](https://docs.agentverse.ai/documentation/advanced-usages/agentverse-cli)). Hosted code reads them through `os.getenv()`, as the helpers above do. Do not put secret values directly into the hosted source file.

`AGENT_SEED_PHRASE`, `LEDGERTALK_DB`, `AGENT_PORT`, `LEDGERTALK_USE_LLM`, `NEBIUS_API_KEY`, and `NEBIUS_MODEL` are not read anywhere in `agentverse_paste.py` and have no effect on the hosted agent.


## Tests

```bash
python run_tests.py                  # 20 local parser cases
python test_agent_tools.py           # tool layer smoke tests
python -m unittest test_review_fixes # 151 regression tests for review fixes and LLM merge hardening
python -m unittest test_coverage     # 51 offline tests for storage, concurrency, LLM errors, and CLI
python -m unittest test_chat_agents  # 45 offline tests for local and hosted uAgents chat handlers
python agent_tools.py                # print the full demo conversation as JSON
```

All 247 unit tests (plus 20 parser cases in `run_tests.py` and the `test_agent_tools.py` smoke checks) run offline and do not need API keys. (`test_chat_agents.py` and the hosted-agent cases in `test_review_fixes.py` require `uagents` from `requirements.txt` and are skipped otherwise.)

With `coverage.py` (`branch = True`) across the six production modules (`agent.py`, `agent_tools.py`, `agentverse_paste.py`, `bookkeeping.py`, `ledger_store.py`, `nebius_llm.py`):

- **Combined (statement + branch) coverage:** 97.8% (3532/3613)
- **Statement coverage:** 98.8% (2456/2485)
- **Pure branch coverage:** 95.4% (1076/1128)

## Project structure

```text
ledgertalk/
├── agent.py              # Local mailbox uAgent and chat handlers
├── agent_tools.py        # Reusable Python tools and tool schemas
├── agentverse_paste.py   # Self-contained Agentverse hosted agent
├── bookkeeping.py        # Parser, summaries, Markdown storage, and CLI
├── ledger_store.py       # SQLite storage for the local agent
├── nebius_llm.py         # Optional Nebius Token Factory parser
├── demo.html             # Standalone browser demo embedding the hosted rule parser
├── run_tests.py          # Local parser tests (20 cases)
├── test_agent_tools.py   # Tool layer smoke tests
├── test_chat_agents.py   # Offline tests for local and hosted chat agents (45 tests)
├── test_coverage.py      # Offline tests for storage, concurrency, LLM errors, and CLI (51 tests)
├── test_review_fixes.py  # Regression tests for review fixes and LLM merge rules (151 tests)
├── requirements.txt      # Pinned uAgents dependency
├── .env.example          # Basic configuration reference
├── SUBMISSION.md         # Merry Shipmas 2026 submission notes
├── LICENSE               # MIT license
└── README.md
```

## Privacy and data

- **Default parsing is local.** Without LLM keys, LedgerTalk parses messages on the machine or platform running the agent or CLI.
- **Optional LLM parsing sends message text to a third party.** When enabled, the LLM receives the current message and today's date inside the parsing instructions. LedgerTalk does not attach the rest of the ledger to that request. The provider's own data-handling terms apply.
- **Storage differs by version.** The local agent writes each sender's ledger to a SQLite file (`LEDGERTALK_DB`, default `data/ledgertalk.sqlite3`) on the machine running it. The hosted agent writes entries and recent replies to Agentverse `ctx.storage`. The CLI writes a Markdown ledger file (default `ledger.md`, or the path given by `--ledger`). `LedgerTalkTools()` without a path or store keeps entries only in memory, and the browser demo keeps entries only in the current page.
- **The local agent does not log message text.** `agent.py` logs the message ID, the outcome, and the number of recorded entries, not the sender's financial text.
- **Ledgers are not encrypted by LedgerTalk.** Anyone with access to the host process, logs, or Markdown files can read the data. Keep ledger backups private and avoid sending sensitive personal information in chat.
- **Separation is per sender.** Each chat agent reads and writes the ledger associated with the sender's address. The different LedgerTalk versions do not synchronize with one another.
- **No deletion command.** The current chat interface has no command to edit or delete entries. CLI users can edit or remove their Markdown ledger file directly.

### Data and log retention

LedgerTalk does not automatically delete ledger entries or log files. Deduplication records are the only application data that it trims, as described below.

- **Local agent:** Ledger entries remain in the SQLite database and its accompanying `-wal` and `-shm` files until someone deletes those files from the host; the agent does not create a separate backup. Duplicate-message replies are also stored there. When the agent stores a reply for a message that did not add an entry, it deletes duplicate-message records older than 7 days; until such a cleanup runs, older records can remain. The local agent keeps recent rate-limit timestamps only in memory. Its application logs contain message IDs and outcomes; how long logs are kept depends on how the operator captures, rotates, and deletes the process output.
- **Hosted agent:** The hosted agent writes each sender's ledger under `ledger:<sender>` and keeps the latest 200 processed message IDs and replies for that sender under `processed:<sender>` in Agentverse `ctx.storage` ([Agentverse documentation](https://docs.agentverse.ai/documentation/create-agents/hosted-agents)). **Agentverse retention is unknown**: neither the platform documentation reviewed here nor this project specifies how long Agentverse keeps that storage, or whether it survives every restart or redeployment. The agent owner can inspect storage and logs in the **Agent Storage** and **Agent Logs** panels of the [Hosted Code Editor](https://docs.agentverse.ai/documentation/create-agents/hosted-code-editor).
- **Mailbox:** Agentverse temporarily stores messages until the connected agent collects them ([mailbox guide](https://uagents.fetch.ai/docs/agentverse/mailbox)).
- **CLI, tool layer, and browser demo:** CLI entries remain in the Markdown file until someone edits or deletes it. In-memory tool-layer entries are lost when the process exits. Browser demo entries are lost when the page is reloaded or closed.

The [Fetch.ai Privacy Policy](https://www.fetch.ai/privacy-policy) (updated September 28, 2026) covers Agentverse and ASI:One. Section 8 says personal data is kept only as long as necessary for the stated purposes, legal obligations, dispute resolution, and enforcement of agreements; usage data is generally kept for a shorter period unless security, functionality, or legal requirements call for longer retention. The privacy policy and the [Fetch.ai Terms of Service](https://www.fetch.ai/terms) were checked on December 29, 2026.

> **TODO: Confirm exact retention periods with Fetch.ai or the operator.** Neither the privacy policy nor the Agentverse documentation reviewed here specifies a fixed number of days for hosted ledger storage, mailbox messages, or platform logs. Local log retention depends on each host. Operators who need a definite period should ask Fetch.ai (the privacy policy lists legal@fetch.ai for data-protection requests) and define their own local log-rotation policy.

The privacy policy also describes how people in the EU and EEA can request access to or deletion of their personal data from Fetch.ai.

The repository's `.gitignore` excludes `.env`, `.env.*` (except `.env.example`), `ledger.md`, `data/`, `*.sqlite3`, `private_keys.json`, `*_data.json`, and `.venv/`. If you store a ledger under another filename, make sure you do not commit it.

## Roadmap

Items marked **Done** are implemented in this version, including changes after commit `99b3a03`. Items marked **Planned** are still open.

### 1. Agent identity and persistent storage

- [x] **Done:** Require a non-empty, private `AGENT_SEED_PHRASE` and refuse to start with the public development seed.
- [x] **Done:** Store local agent ledgers per sender in SQLite (`ledger_store.py`) so they survive restarts.
- [x] **Done:** Make local ledger writes transactional and deduplicate redelivered messages by sender and message ID.
- [ ] **Planned:** Prevent concurrent hosted updates from overwriting each other when Agentverse runs more than one instance.
- [ ] **Planned:** Tell the user if an entry was saved but the summary or reply failed.

### 2. Parsing and budget periods

- [x] **Done:** Validate complete amounts. Reject negative, zero, and over-precise amounts, and reject forms such as `1,000` instead of recording a partial number. Chinese-numeral amounts are rejected with a message instead of being dropped; `5毛`, `18块5`, and `18块半` are read as decimals.
- [x] **Done:** Parse each clause separately so a message such as `午饭20，工资500到了` records both the expense and the income, and warn about amounts that could not be interpreted.
- [x] **Done:** Distinguish accumulated allowance top-ups from the start of a new budget period, and roll periods forward after they expire.
- [x] **Done:** Detect non-CNY currencies, negated statements, and requests to delete or undo entries, and ask how much the user paid when a shared bill omits that amount.
- [x] **Done:** Support different dates within one message, reject invalid and future dates, and use `Asia/Shanghai` instead of the server's local date.
- [ ] **Planned:** Link refunds to original purchases.
- [x] **Done:** Show this month's spending when no allowance has been recorded.

### 3. Reliability and privacy

- [x] **Done:** Deduplicate messages by sender and message ID to prevent duplicate entries.
- [x] **Done:** Add per-sender rate limits and limits on message length, transactions per message, and ledger size.
- [x] **Done:** Stop logging full financial messages; log message IDs and results instead.
- [ ] **Planned:** Add chat commands for users to export their own ledger and delete it after confirmation.
- [x] **Done:** Fix Markdown ledger escaping, report unreadable rows, create ledger files with owner-only permissions, and expand `.gitignore` to cover key files and additional environment files.

### 4. LLM parsing and maintenance

- [x] **Done:** Replace the retired default Nebius model with `Qwen/Qwen3-30B-A3B-Instruct-2507` (override with `NEBIUS_MODEL`).
- [x] **Done:** Strictly validate LLM output and add timeouts, retry limits, and token limits. LLM parsing in the tool layer is opt-in with `LEDGERTALK_USE_LLM=1`, and empty LLM output never overwrites local parse results.
- [x] **Done:** Discard LLM results when the local rules recognize no entries, so LLM-only entries are never recorded.
- [x] **Done:** Discard extra or unmatched LLM entries and keep the types and amounts found by the local rules.
- [ ] **Planned:** Return summary amounts as decimal strings or integer cents instead of floats.
- [ ] **Planned:** Keep the browser demo in sync with the hosted parser (v6 embeds a generated copy) by regenerating it whenever the parser changes, and add a parity test for every parser change.
- [ ] **Planned:** Add a dependency lock file and an optional pinned dependency list for LLM parsing.

## About Merry Shipmas

LedgerTalk was built for **Merry Shipmas 2026**, targeting Fetch.ai "Get your agent hired", with Nebius Token Factory as an optional power-up. See [`SUBMISSION.md`](SUBMISSION.md).

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Yanhong Li.
