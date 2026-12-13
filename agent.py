#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LedgerTalk — Fetch.ai uAgent speaking the Agent Chat Protocol.

Hire LedgerTalk to keep your books in plain Chinese: send
"买零食12.53晚饭18" and it splits, categorises and records both
entries, then reports your remaining monthly budget and daily
allowance. Ask "还剩多少" any time.

No LLM API key required: parsing runs locally (deterministic,
zero-cost), so the agent works the moment it is deployed.
Set AGENT_SEED_PHRASE in the environment before deploying;
never commit a real seed.
"""

import os

from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    EndSessionContent,
    TextContent,
    chat_protocol_spec,
)

from agent_tools import LedgerTalkTools

agent = Agent(
    name="LedgerTalk",
    seed=os.getenv("AGENT_SEED_PHRASE", "ledgertalk-dev-seed-change-me"),
    port=int(os.getenv("AGENT_PORT", "8001")),
    mailbox=True,
    publish_agent_details=True,
)

# One ledger per sender, so different hirers never see each other's books.
_ledgers = {}


def tools_for(sender: str) -> LedgerTalkTools:
    if sender not in _ledgers:
        _ledgers[sender] = LedgerTalkTools()
    return _ledgers[sender]


protocol = Protocol(spec=chat_protocol_spec)


@protocol.on_message(ChatMessage)
async def handle_message(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(
        sender,
        ChatAcknowledgement(acknowledged_msg_id=msg.msg_id),
    )
    text = "".join(
        item.text for item in msg.content if isinstance(item, TextContent)
    ).strip()
    ctx.logger.info("LedgerTalk received from %s: %s", sender, text)

    if not text:
        reply = (
            "Hi, I'm LedgerTalk, your bookkeeping agent. "
            "Try: 生活费3000到了 / 买零食12.53晚饭18 / 还剩多少"
        )
    else:
        try:
            reply = tools_for(sender).handle_message(text)["reply"]
        except Exception as err:  # never leave a hirer without an answer
            ctx.logger.exception("LedgerTalk error: %s", err)
            reply = "记账时出了点问题，再发一次试试，比如「晚饭18」。"

    await ctx.send(
        sender,
        ChatMessage(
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
