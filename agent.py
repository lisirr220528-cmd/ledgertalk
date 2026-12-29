#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LedgerTalk — Fetch.ai uAgent speaking the Agent Chat Protocol.

Hire LedgerTalk to keep your books in plain Chinese: send
"买零食12.53晚饭18" and it splits, categorises and records both
entries, then reports your remaining monthly budget and daily
allowance. Ask "还剩多少" any time.

No LLM API key required: parsing runs locally (deterministic,
zero-cost), so the agent works the moment it is deployed.
Set AGENT_SEED_PHRASE in the environment before starting;
never commit a real seed. Each hirer's ledger is stored in SQLite
(LEDGERTALK_DB, default data/ledgertalk.sqlite3).
"""

import os
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    EndSessionContent,
    TextContent,
    chat_protocol_spec,
)

from agent_tools import LedgerTalkTools
from bookkeeping import MAX_MESSAGE_CHARS
from ledger_store import LedgerStore

DEV_SEED = "ledgertalk-dev-seed-change-me"
RATE_LIMIT_MESSAGES = 20
RATE_LIMIT_WINDOW_SECONDS = 60
STALE_AFTER = timedelta(days=7)


def load_seed():
    """Return the agent seed, or refuse to start with a missing/public one."""
    seed = os.getenv("AGENT_SEED_PHRASE", "").strip()
    if not seed or seed == DEV_SEED:
        raise SystemExit(
            "AGENT_SEED_PHRASE is required and must be your own random seed "
            "(the old public development seed is not accepted)."
        )
    return seed


agent = Agent(
    name="LedgerTalk",
    seed=load_seed(),
    port=int(os.getenv("AGENT_PORT", "8001")),
    mailbox=True,
    publish_agent_details=True,
)

store = LedgerStore(os.getenv("LEDGERTALK_DB", os.path.join("data", "ledgertalk.sqlite3")))

# One tools object per sender, so different hirers never see each other's books.
_ledgers = {}
_recent = defaultdict(deque)


def tools_for(sender: str) -> LedgerTalkTools:
    if sender not in _ledgers:
        _ledgers[sender] = LedgerTalkTools(store=store, owner=sender)
    return _ledgers[sender]


def rate_limited(sender: str, now=None) -> bool:
    now = time.monotonic() if now is None else now
    hits = _recent[sender]
    while hits and now - hits[0] > RATE_LIMIT_WINDOW_SECONDS:
        hits.popleft()
    if len(hits) >= RATE_LIMIT_MESSAGES:
        return True
    hits.append(now)
    return False


def is_stale(msg: ChatMessage) -> bool:
    stamp = getattr(msg, "timestamp", None)
    if not isinstance(stamp, datetime):
        return False
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - stamp > STALE_AFTER


def collect_text(msg: ChatMessage) -> str:
    parts = [item.text for item in msg.content if isinstance(item, TextContent)]
    # Stop early on oversized payloads instead of joining everything.
    if sum(len(p) for p in parts) > MAX_MESSAGE_CHARS * 2:
        return "x" * (MAX_MESSAGE_CHARS + 1)
    return "\n".join(parts).strip()


protocol = Protocol(spec=chat_protocol_spec)


@protocol.on_message(ChatMessage)
async def handle_message(ctx: Context, sender: str, msg: ChatMessage):
    started = time.monotonic()
    await ctx.send(
        sender,
        ChatAcknowledgement(
            timestamp=datetime.now(timezone.utc), acknowledged_msg_id=msg.msg_id
        ),
    )
    msg_id = str(msg.msg_id)
    text = collect_text(msg)
    count = 0

    if rate_limited(sender):
        reply = "消息太频繁了，请稍后再发。"
        outcome = "rate_limited"
    elif len(text) > MAX_MESSAGE_CHARS:
        reply = f"消息太长（超过 {MAX_MESSAGE_CHARS} 字），请分几条发送，未记账。"
        outcome = "too_long"
    elif is_stale(msg):
        reply = "这条消息已经超过 7 天，未记账。如果还需要记录，请重新发送一次。"
        outcome = "stale"
    elif not text:
        reply = (
            "Hi, I'm LedgerTalk, your bookkeeping agent. "
            "Try: 生活费3000到了 / 买零食12.53晚饭18 / 还剩多少"
        )
        outcome = "empty"
    else:
        try:
            result = tools_for(sender).handle_message(text, msg_id=msg_id)
            reply = result["reply"]
            count = len(result.get("recorded") or [])
            outcome = result.get("kind", "ok")
        except Exception as err:  # never leave a hirer without an answer
            ctx.logger.error("LedgerTalk error msg=%s: %s", msg_id, type(err).__name__)
            reply = "记账时出了点问题，请先问「还剩多少」确认是否已记录，再决定是否重发。"
            outcome = "error"

    # Never log the message text or the sender: they contain financial details.
    ctx.logger.info(
        "processed msg=%s outcome=%s count=%d %.0fms",
        msg_id,
        outcome,
        count,
        (time.monotonic() - started) * 1000,
    )

    await ctx.send(
        sender,
        ChatMessage(
            timestamp=datetime.now(timezone.utc),
            content=[
                TextContent(type="text", text=reply),
                EndSessionContent(type="end-session"),
            ]
        ),
    )


@protocol.on_message(ChatAcknowledgement)
async def handle_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


agent.include(protocol, publish_manifest=True)

if __name__ == "__main__":
    agent.run()
