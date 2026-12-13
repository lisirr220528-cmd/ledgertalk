#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LedgerTalk agent tool layer.

Wraps bookkeeping.py's parser + summary into clean, JSON-serialisable
tools that an agent (Fetch.ai / ASI:One / any chat agent) can call:

- parse_transactions(text)  -> structured entries, no side effects
- record_message(text)      -> parse + store + return entries & summary
- get_summary()             -> current-period balance / daily allowance
- handle_message(text)      -> one entry point: query or record, with a
                               human-readable reply for chat surfaces

Deliberately uses the local fallback parser only: no API key, no paid
calls, deterministic behaviour for demos. An LLM parser can be swapped
in behind parse_transactions() later without changing tool signatures.
"""

import datetime as dt
import json
from decimal import Decimal

from bookkeeping import (
    append_entries,
    calculate_summary,
    fallback_parse,
    is_query,
    parse_date,
    read_entries,
)


def _summary_to_dict(summary):
    if summary is None:
        return None
    return {
        "period_start": summary["start"].isoformat(),
        "period_end_exclusive": summary["end"].isoformat(),
        "income": float(summary["income"]),
        "spent": float(summary["spent"]),
        "refunds": float(summary["refunds"]),
        "balance": float(summary["balance"]),
        "days_left": summary["days_left"],
        "daily_allowance": float(round(summary["daily"], 2)),
        "currency": "CNY",
    }


def _entry_for_summary(entry):
    return {
        "date": parse_date(entry["date"]),
        "type": entry["type"],
        "amount": Decimal(str(entry["amount"])),
        "category": entry["category"],
        "note": entry["note"],
    }


class LedgerTalkTools:
    """Stateful tool set for one user's ledger.

    ledger_path=None keeps entries in memory (demo / agent sandbox).
    With a path, entries persist to the Markdown ledger and existing
    entries are loaded on start.
    """

    def __init__(self, ledger_path=None, seed_entries=None):
        self.ledger_path = ledger_path
        self.entries = []
        if ledger_path:
            self.entries = [
                {
                    "date": e["date"].isoformat(),
                    "type": e["type"],
                    "amount": str(e["amount"]),
                    "category": e["category"],
                    "note": e["note"],
                }
                for e in read_entries(ledger_path)
            ]
        if seed_entries:
            self.entries.extend(seed_entries)

    # -- tools ---------------------------------------------------------

    def parse_transactions(self, text, today=None):
        """Parse one Chinese colloquial bookkeeping message. No storage."""
        today = parse_date(today or dt.date.today())
        entries = fallback_parse(text.strip(), today)
        return {"ok": True, "entries": entries, "count": len(entries)}

    def get_summary(self, today=None):
        """Current living-expense period: spent / balance / daily allowance."""
        today = parse_date(today or dt.date.today())
        summary = calculate_summary(
            [_entry_for_summary(e) for e in self.entries], today
        )
        return {"ok": summary is not None, "summary": _summary_to_dict(summary)}

    def record_message(self, text, today=None):
        """Parse and store one message; returns entries + fresh summary."""
        today = parse_date(today or dt.date.today())
        parsed = self.parse_transactions(text, today)
        entries = parsed["entries"]
        if entries:
            self.entries.extend(entries)
            if self.ledger_path:
                append_entries(self.ledger_path, entries)
        return {
            "ok": True,
            "recorded": entries,
            "count": len(entries),
            "summary": self.get_summary(today)["summary"],
        }

    def handle_message(self, text, today=None):
        """Chat entry point: '还剩多少' queries, anything else records."""
        today = parse_date(today or dt.date.today())
        text = (text or "").strip()
        if not text:
            return {"ok": False, "reply": "Say something like '午饭25，打车18' or ask '还剩多少'."}

        if is_query(text):
            result = self.get_summary(today)
            s = result["summary"]
            if s is None:
                reply = "还没有生活费收入记录，先记一笔，比如「生活费3000到了」。"
            else:
                reply = (
                    f"本期已花 ¥{s['spent']:.2f}，退款 ¥{s['refunds']:.2f}，"
                    f"剩余 ¥{s['balance']:.2f}，距下期 {s['days_left']} 天，"
                    f"日均可用 ¥{s['daily_allowance']:.2f}。"
                )
            return {"ok": True, "kind": "query", "reply": reply, "summary": s}

        result = self.record_message(text, today)
        if result["count"] == 0:
            return {
                "ok": True,
                "kind": "noop",
                "reply": "没识别到金额，未记账。试试「晚饭18」这样的说法。",
                "recorded": [],
                "summary": result["summary"],
            }
        lines = [
            f"已记录：{e['type']} ¥{e['amount']} {e['category']}｜{e['note']}"
            for e in result["recorded"]
        ]
        s = result["summary"]
        if s:
            lines.append(
                f"剩余 ¥{s['balance']:.2f}，日均可用 ¥{s['daily_allowance']:.2f}。"
            )
        return {
            "ok": True,
            "kind": "record",
            "reply": "\n".join(lines),
            "recorded": result["recorded"],
            "summary": s,
        }


def tool_specs():
    """Tool schemas an agent framework can register directly."""
    text_arg = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "Chinese colloquial bookkeeping message, e.g. '买零食12.53晚饭18'",
            }
        },
        "required": ["text"],
    }
    return [
        {
            "name": "parse_transactions",
            "description": "Parse a Chinese bookkeeping message into structured transactions (multi-entry split, refunds, AA split) without storing.",
            "parameters": text_arg,
        },
        {
            "name": "record_message",
            "description": "Parse and store a bookkeeping message, returning recorded entries and updated balance summary.",
            "parameters": text_arg,
        },
        {
            "name": "get_summary",
            "description": "Get current period income, spent, refunds, remaining balance, days left and daily allowance.",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "name": "handle_message",
            "description": "Chat entry point: records expenses or answers balance queries like '还剩多少', with a human-readable reply.",
            "parameters": text_arg,
        },
    ]


if __name__ == "__main__":
    tools = LedgerTalkTools()
    # Fixed dates so the demo is reproducible and the refund (dated
    # yesterday) still falls inside the living-expense period.
    demo = [
        ("2026-12-08", "生活费3000到了"),
        ("2026-12-12", "买零食12.53晚饭18"),
        ("2026-12-12", "退款20，昨天买的零食退了"),
        ("2026-12-12", "和室友AA晚饭60，我付了30"),
        ("2026-12-12", "还剩多少"),
    ]
    for today, msg in demo:
        print(f"> {msg}")
        print(json.dumps(tools.handle_message(msg, today), ensure_ascii=False, indent=2))
