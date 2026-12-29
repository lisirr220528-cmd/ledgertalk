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

Uses the local fallback parser by default: no API key, no paid calls,
deterministic behaviour for demos. Set LEDGERTALK_USE_LLM=1 (plus
NEBIUS_API_KEY or LLM_API_KEY) to opt in to LLM parsing; its output is
strictly validated and any failure falls back to the local parser.
Dates default to today in Asia/Shanghai.
"""

import datetime as dt
import json
import logging
import os
from decimal import Decimal

from bookkeeping import (
    MAX_ENTRIES_PER_MESSAGE,
    MAX_MESSAGE_CHARS,
    append_entries,
    calculate_summary,
    is_query,
    local_today,
    month_spending,
    parse_date,
    merge_llm_with_rules,
    parse_message,
    read_entries,
    strip_llm_marks,
)

logger = logging.getLogger("ledgertalk")

MAX_ENTRIES_PER_LEDGER = 5000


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
        "carried_over": float(summary.get("carried", 0)),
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


def _llm_enabled():
    if os.getenv("LEDGERTALK_USE_LLM", "").strip().lower() not in {"1", "true", "yes"}:
        return False
    return bool(
        os.getenv("NEBIUS_API_KEY", "").strip() or os.getenv("LLM_API_KEY", "").strip()
    )


def _llm_parse(text, today):
    """Optional LLM path. Returns entries or None to use the local parser."""
    try:
        if os.getenv("NEBIUS_API_KEY", "").strip():
            from nebius_llm import nebius_parse

            return nebius_parse(text, today)
        from bookkeeping import llm_parse

        return llm_parse(text, today)
    except Exception as exc:  # never block bookkeeping on the LLM
        logger.warning("LLM parse failed, using local parser: %s", type(exc).__name__)
        return None


class LedgerTalkTools:
    """Stateful tool set for one user's ledger.

    ledger_path=None keeps entries in memory (demo / agent sandbox).
    With a path, entries persist to the Markdown ledger and existing
    entries are loaded on start.
    store/owner: persist to a LedgerStore (SQLite), one ledger per owner.
    """

    def __init__(self, ledger_path=None, seed_entries=None, store=None, owner=None):
        self.ledger_path = ledger_path
        self.store = store
        self.owner = owner
        self.entries = []
        if store is not None:
            self.entries = store.load_entries(owner)
        elif ledger_path:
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
        today = parse_date(today or local_today())
        parsed = parse_message(text.strip(), today)
        entries = [] if parsed["problems"] else parsed["entries"]
        return {
            "ok": not parsed["problems"],
            "entries": entries,
            "count": len(entries),
            "problems": parsed["problems"],
        }

    def get_summary(self, today=None):
        """Current living-expense period: spent / balance / daily allowance."""
        today = parse_date(today or local_today())
        summary = calculate_summary(
            [_entry_for_summary(e) for e in self.entries], today
        )
        return {"ok": summary is not None, "summary": _summary_to_dict(summary)}

    def _summary_line(self, today):
        s = self.get_summary(today)["summary"]
        if s is None:
            month = month_spending([_entry_for_summary(e) for e in self.entries], today)
            return (
                f"还没有生活费收入记录，本月已花 ¥{month['spent']:.2f}，"
                f"退款 ¥{month['refunds']:.2f}。记一笔生活费可开启本期，比如「生活费3000到了」。"
            )
        line = (
            f"本期已花 ¥{s['spent']:.2f}，退款 ¥{s['refunds']:.2f}，"
            f"剩余 ¥{s['balance']:.2f}，距下期 {s['days_left']} 天，"
            f"日均可用 ¥{s['daily_allowance']:.2f}。"
        )
        if s["carried_over"]:
            line += f"（含上期结转 ¥{s['carried_over']:.2f}）"
        return line

    def _persist(self, entries, msg_id=None, reply=None):
        """Save first; only update memory after the save succeeded."""
        if self.store is not None:
            self.store.append(self.owner, entries, msg_id=msg_id, reply=reply)
        elif self.ledger_path and entries:
            append_entries(self.ledger_path, entries)
        self.entries.extend(entries)

    def record_message(self, text, today=None):
        """Parse and store one message; returns entries + fresh summary."""
        today = parse_date(today or local_today())
        parsed = self.parse_transactions(text, today)
        entries = parsed["entries"]
        if entries:
            self._persist(entries)
        return {
            "ok": parsed["ok"],
            "recorded": entries,
            "count": len(entries),
            "problems": parsed["problems"],
            "summary": self.get_summary(today)["summary"],
        }

    def handle_message(self, text, today=None, msg_id=None):
        """Chat entry point: '还剩多少' queries, anything else records.

        msg_id (with a store) makes delivery idempotent: a repeated
        msg_id returns the stored reply without recording again.
        """
        today = parse_date(today or local_today())
        text = (text or "").strip()

        if msg_id is not None and self.store is not None:
            previous = self.store.previous_reply(self.owner, msg_id)
            if previous is not None:
                return {"ok": True, "kind": "duplicate", "reply": previous, "duplicate": True}

        result = self._handle(text, today, msg_id)
        if (
            msg_id is not None
            and self.store is not None
            and not result.pop("_saved", False)
            and result.get("kind") != "error"
        ):
            self.store.remember_reply(self.owner, msg_id, result["reply"])
        result.pop("_saved", None)
        return result

    def _handle(self, text, today, msg_id=None):
        if not text:
            return {"ok": False, "reply": "Say something like '午饭25，打车18' or ask '还剩多少'."}
        if len(text) > MAX_MESSAGE_CHARS:
            return {
                "ok": False,
                "kind": "rejected",
                "reply": f"消息太长（超过 {MAX_MESSAGE_CHARS} 字），请分几条发送，未记账。",
            }

        parsed = parse_message(text, today)
        query = parsed["query"] or (is_query(text) and not parsed["entries"])

        if parsed["problems"]:
            return {
                "ok": False,
                "kind": "rejected",
                "reply": "\n".join(parsed["problems"]),
                "recorded": [],
                "problems": parsed["problems"],
            }

        entries = parsed["entries"]
        if entries and _llm_enabled() and not query:
            llm_entries = _llm_parse(text, today)
            entries = merge_llm_with_rules(llm_entries, entries)
        entries = strip_llm_marks(entries)
        if len(entries) > MAX_ENTRIES_PER_MESSAGE:
            return {
                "ok": False,
                "kind": "rejected",
                "reply": f"一条消息最多记 {MAX_ENTRIES_PER_MESSAGE} 笔，请分几条发送，未记账。",
                "recorded": [],
            }

        if not entries:
            if query:
                return {
                    "ok": True,
                    "kind": "query",
                    "reply": self._summary_line(today),
                    "summary": self.get_summary(today)["summary"],
                }
            return {
                "ok": True,
                "kind": "noop",
                "reply": "没识别到金额，未记账。试试「晚饭18」这样的说法。",
                "recorded": [],
                "summary": self.get_summary(today)["summary"],
            }

        if len(self.entries) + len(entries) > MAX_ENTRIES_PER_LEDGER:
            return {
                "ok": False,
                "kind": "rejected",
                "reply": "账本记录数已达上限，未记账。",
                "recorded": [],
            }

        lines = [
            f"已记录：{e['type']} ¥{e['amount']} {e['category']}｜{e['note']}"
            for e in entries
        ]
        # Build the reply from the entries as they will be after saving.
        saved_view = self.entries + entries
        summary = calculate_summary([_entry_for_summary(e) for e in saved_view], today)
        s = _summary_to_dict(summary)
        if s:
            tail = f"剩余 ¥{s['balance']:.2f}，日均可用 ¥{s['daily_allowance']:.2f}。"
            if s["carried_over"]:
                tail += f"（含上期结转 ¥{s['carried_over']:.2f}）"
            lines.append(tail)
        elif query:
            lines.append(self._month_line(saved_view, today))
        reply = "\n".join(lines)

        try:
            self._persist(entries, msg_id=msg_id, reply=reply)
        except Exception:
            logger.exception("ledger save failed")
            return {
                "ok": False,
                "kind": "error",
                "reply": "保存账本失败，这笔没有记账，请稍后再试。",
                "recorded": [],
            }
        return {
            "ok": True,
            "kind": "record",
            "reply": reply,
            "_saved": msg_id is not None and self.store is not None,
            "recorded": entries,
            "summary": s,
        }

    def _month_line(self, entries, today):
        month = month_spending([_entry_for_summary(e) for e in entries], today)
        return (
            f"还没有生活费收入记录，本月已花 ¥{month['spent']:.2f}，"
            f"退款 ¥{month['refunds']:.2f}。"
        )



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
