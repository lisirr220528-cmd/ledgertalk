# LedgerTalk — submission draft (Merry Shipmas, Fetch.ai "Get your agent hired")

## One-liner
Hire LedgerTalk, a bookkeeping agent that turns plain-Chinese chat
("买零食12.53晚饭18") into structured entries and always knows how
much of your monthly budget is left.

## Problem
Students living on a monthly allowance don't open budgeting apps.
They do chat. Existing tools demand forms, categories and taps;
expenses go unrecorded and the month-end surprise arrives anyway.

## Solution
LedgerTalk is a Fetch.ai uAgent speaking the Agent Chat Protocol, so
it can be hired and messaged directly from ASI:One Chat. It:
- splits one message into multiple transactions,
- handles refunds as offsets (not income) and AA splits (only your share),
- categorises automatically (food, transport, subscriptions, ...),
- tracks the living-expense period and answers "还剩多少"
  (how much is left?) with balance + daily allowance.

Parsing runs locally with a deterministic engine — no LLM key, no
per-message cost, works offline. An LLM parser can plug in behind the
same tool interface later.

## Demo script (2–3 min)
1. `生活费3000到了` — budget period starts.
2. `买零食12.53晚饭18` — one message, two entries.
3. `退款20，昨天买的零食退了` — refund offsets spending.
4. `和室友AA晚饭60，我付了30` — only your share is recorded.
5. `还剩多少` — balance, days left, daily allowance.

## Tech
Python, uAgents (Agent Chat Protocol), local rule parser with a
20-case test suite (20/20 passing), Markdown ledger persistence.

## Links (fill in at deploy time)
- Live agent / ASI:One chat: TBD
- GitHub: TBD
- Demo video: TBD
