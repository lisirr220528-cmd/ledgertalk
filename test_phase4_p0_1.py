#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0-1: a clause that names a transaction but has no amount must not be dropped silently."""

import datetime as dt
import tempfile
import unittest
from pathlib import Path

import bookkeeping as bk
from agent_tools import LedgerTalkTools

TODAY = dt.date(2026, 12, 30)


def load_hosted():
    try:
        import agentverse_paste
    except ImportError:
        return None
    return agentverse_paste


class MissingAmountClauseTests(unittest.TestCase):
    def parse(self, text):
        return bk.parse_message(text, TODAY)

    def assertFlagged(self, text, label):
        result = self.parse(text)
        self.assertTrue(result["problems"], text)
        self.assertTrue(any("还没写金额" in p and label in p for p in result["problems"]),
                        (text, result["problems"]))
        self.assertEqual(bk.fallback_parse(text, TODAY), [], text)

    def assertRecorded(self, text, expected):
        result = self.parse(text)
        self.assertEqual(result["problems"], [], text)
        got = [(e["date"], e["type"], e["amount"]) for e in result["entries"]]
        self.assertEqual(got, expected, text)

    def test_amount_less_item_next_to_recorded_entry_is_reported(self):
        cases = {
            "午饭20，奶茶": "奶茶",
            "午饭20，奶茶，打车": "奶茶、打车",
            "午饭20，然后买了奶茶": "奶茶",
            "午饭20，奶茶忘了多少钱": "奶茶",
            "咖啡15，奶茶": "奶茶",
            "打车15，公交": "公交",
            "午饭20，打车": "打车",
            "打车，午饭20": "打车",
            "早饭，午饭20": "早饭",
            "午饭20，晚饭": "晚饭",
            "午饭20，买了本书": "买了本书",
            "买菜，午饭20": "买菜",
            "午饭20，买水果": "买水果",
            "充话费，午饭20": "话费",
            "午饭20，交了房租": "房租",
            "午饭20，坐地铁": "地铁",
            "交电费50，水费": "水费",
            "工资，午饭20": "工资",
            "午饭20，退了": "退了",
            "昨天奶茶，午饭20": "奶茶",
            "12月28日奶茶，午饭20": "奶茶",
            "昨天晚饭，今天午饭20": "晚饭",
        }
        for text, label in cases.items():
            self.assertFlagged(text, label)

    def test_chat_reply_says_nothing_was_recorded(self):
        tools = LedgerTalkTools()
        reply = tools.handle_message("午饭20，奶茶", TODAY)
        self.assertEqual(reply["kind"], "rejected")
        self.assertIn("奶茶", reply["reply"])
        self.assertIn("没有记账", reply["reply"])
        self.assertEqual(tools.entries, [])
        hosted = load_hosted()
        if hosted is not None:
            text, entries, changed = hosted.handle_text([], "午饭20，奶茶", TODAY)
            self.assertFalse(changed)
            self.assertEqual(entries, [])
            self.assertIn("还没写金额", text)

    def test_cli_does_not_write_partial_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger.md"
            bk.process_input("午饭20，奶茶", ledger, TODAY)
            self.assertEqual(bk.read_entries(ledger), [])

    def test_preserved_amount_less_clauses(self):
        # Refund descriptions, no-spend clauses, pure dates, queries, polite words.
        self.assertRecorded("退款20，昨天买的零食退了", [("2026-12-30", "退款", "20")])
        self.assertRecorded("退款20，奶茶退了", [("2026-12-30", "退款", "20")])
        self.assertRecorded("不需要退款，晚饭18", [("2026-12-30", "支出", "18")])
        self.assertRecorded("午饭20，今天没花钱", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20，早饭没买", [("2026-12-30", "支出", "20")])
        self.assertRecorded("早饭没花钱，奶茶15", [("2026-12-30", "支出", "15")])
        self.assertRecorded("昨天，午饭20", [("2026-12-29", "支出", "20")])
        self.assertRecorded("前天，晚饭30", [("2026-12-28", "支出", "30")])
        self.assertRecorded("12月28日，午饭20", [("2026-12-28", "支出", "20")])
        self.assertRecorded("午饭20，谢谢", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20，帮我记一下", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20，还剩多少", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20，晚上", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20，和同学一起", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20，花呗", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20，好吃", [("2026-12-30", "支出", "20")])
        self.assertRecorded("AA，我付了30", [("2026-12-30", "支出", "30")])
        self.assertRecorded("和室友AA晚饭60，我付了30", [("2026-12-30", "支出", "30")])
        self.assertRecorded("午饭20，奶茶10", [("2026-12-30", "支出", "20"), ("2026-12-30", "支出", "10")])

    def test_standalone_amount_less_item_keeps_noop_reply(self):
        for text in ("奶茶", "晚饭", "买了奶茶", "今天没花钱"):
            result = self.parse(text)
            self.assertEqual(result["entries"], [], text)
            self.assertEqual(result["problems"], [], text)
        tools = LedgerTalkTools()
        self.assertEqual(tools.handle_message("晚饭", TODAY)["kind"], "noop")

    def test_ambiguous_time_message_gives_two_examples(self):
        for text in ("晚饭8点 25", "晚饭8点25"):
            result = self.parse(text)
            self.assertEqual(result["entries"], [], text)
            joined = "".join(result["problems"])
            self.assertIn("晚上8点晚饭25元", joined, text)
            self.assertIn("晚饭8元", joined, text)

    def test_hosted_parser_matches_local(self):
        hosted = load_hosted()
        if hosted is None:
            self.skipTest("uagents not installed")
        for text in ("午饭20，奶茶", "午饭20，奶茶，打车", "退款20，昨天买的零食退了",
                     "不需要退款，晚饭18", "晚饭", "晚饭8点 25", "昨天，午饭20",
                     "午饭20，谢谢", "看电影，午饭20"):
            self.assertEqual(hosted.parse_message(text, TODAY), bk.parse_message(text, TODAY), text)


if __name__ == "__main__":
    unittest.main()
