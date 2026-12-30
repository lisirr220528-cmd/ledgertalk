#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Phase 4 audit: silent mis-recording counterexamples on main c7f7a6c.

Each rejected case must produce a problem (callers then record nothing).
"""

import datetime as dt
import importlib.util
import unittest
from pathlib import Path

import bookkeeping as bk

TODAY = dt.date(2026, 12, 30)


def load_hosted():
    try:
        import agentverse_paste
    except ImportError:
        return None
    return agentverse_paste


class AuditFixTests(unittest.TestCase):
    def parse(self, text):
        return bk.parse_message(text, TODAY)

    def assertRecorded(self, text, expected):
        result = self.parse(text)
        self.assertEqual(result["problems"], [], text)
        got = [(e["date"], e["type"], e["amount"]) for e in result["entries"]]
        self.assertEqual(got, expected, text)

    def assertRejected(self, text, fragment):
        result = self.parse(text)
        self.assertTrue(result["problems"], text)
        self.assertTrue(any(fragment in p for p in result["problems"]), (text, result["problems"]))

    # --- foreign currency written after the amount, or full-width ---
    def test_trailing_and_fullwidth_currency_symbols_are_rejected(self):
        for text in ("午饭20$", "午饭20 $", "买书20$", "午饭20€", "晚饭18€，打车",
                     "午饭20£", "午饭＄20", "午饭20＄", "午饭20$，奶茶10"):
            self.assertRejected(text, "外币")

    def test_existing_currency_behaviour_kept(self):
        for text in ("晚饭$20", "晚饭20美元", "午饭20港币"):
            self.assertRejected(text, "外币")
        self.assertRecorded("午饭¥20", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20元", [("2026-12-30", "支出", "20")])

    # --- 昨晚 / 昨夜 / 前晚 ---
    def test_last_night_and_night_before_resolve_to_past_days(self):
        for text in ("昨晚晚饭20", "昨夜打车30", "昨晚上晚饭20", "昨晚的晚饭20", "晚饭20昨晚"):
            result = self.parse(text)
            self.assertEqual(result["problems"], [], text)
            self.assertEqual(result["entries"][0]["date"], "2026-12-29", text)
        self.assertRecorded("前晚晚饭20", [("2026-12-28", "支出", "20")])
        self.assertRecorded("前晚，晚饭20", [("2026-12-28", "支出", "20")])
        self.assertRecorded("昨天晚上晚饭20", [("2026-12-29", "支出", "20")])
        self.assertRejected("明晚晚饭20", "未来")

    # --- income / refund that did not happen ---
    def test_negated_income_is_rejected(self):
        for text in ("生活费没到账3000", "生活费没到2000", "生活费还没到3000", "生活费未到账2000",
                     "工资没到账3000", "工资没发3000", "工资还没发3000", "没收到工资3000",
                     "未收到生活费2000", "奖学金没到账1000", "兼职没收到200", "收入没到账500"):
            self.assertRejected(text, "没有到账")

    def test_following_clause_denying_receipt_is_rejected(self):
        for text in ("生活费3000，还没到账", "生活费3000，还没到", "工资3000，还没发",
                     "生活费3000，但是还没到账", "生活费3000，没到账，午饭20",
                     "工资3000，还没发，午饭20", "退款20，还没退", "退款20，没有退成",
                     "退款20，还没到账"):
            self.assertRejected(text, "没有到账")

    def test_negated_refund_in_same_clause_is_rejected(self):
        self.assertRejected("退款还没到20", "没有到账")
        self.assertRejected("退款没到账20", "没有到账")

    def test_real_income_and_refunds_still_recorded(self):
        self.assertRecorded("生活费到了3000", [("2026-12-30", "收入", "3000")])
        self.assertRecorded("工资发了3000", [("2026-12-30", "收入", "3000")])
        self.assertRecorded("兼职200到账，午饭20",
                            [("2026-12-30", "收入", "200"), ("2026-12-30", "支出", "20")])
        self.assertRecorded("收到退款20", [("2026-12-30", "退款", "20")])
        self.assertRecorded("退款20，昨天买的零食退了", [("2026-12-30", "退款", "20")])
        self.assertRecorded("退款20，又退了", [("2026-12-30", "退款", "20")])
        self.assertRecorded("生活费花了20", [("2026-12-30", "支出", "20")])
        self.assertEqual(self.parse("今天没花钱")["problems"], [])

    # --- totals / breakdowns recorded together with their details ---
    def test_total_plus_details_is_rejected_instead_of_double_counted(self):
        for text in ("一共花了35，午饭20奶茶15", "总共花了35，午饭20", "今天一共花了35，打车15",
                     "花了35，午饭20", "今天花了55，午饭20，打车15", "共花了35，午饭20",
                     "一共花35，打车15", "合计花了35，打车15", "一共消费35，打车15",
                     "总共支付35，打车15", "一共付了35，打车15", "消费了50，打车10",
                     "支出50，午饭20", "花了100，交房租100", "今天总共花了80，买书30"):
            self.assertRejected(text, "重复计算")

    def test_breakdown_clause_with_other_entries_is_rejected(self):
        for text in ("花了35，其中午饭20", "午饭20，其中奶茶5", "花了35，包括午饭20",
                     "包括午饭20，花了35"):
            self.assertRejected(text, "重复计算")

    def test_single_total_and_itemised_purchases_still_recorded(self):
        self.assertRecorded("一共花了35", [("2026-12-30", "支出", "35")])
        self.assertRecorded("今天花了35", [("2026-12-30", "支出", "35")])
        self.assertRecorded("一共花了35，谢谢", [("2026-12-30", "支出", "35")])
        self.assertRecorded("一共买了两杯奶茶30，打车15",
                            [("2026-12-30", "支出", "30"), ("2026-12-30", "支出", "15")])
        self.assertRecorded("花了35买书，打车10",
                            [("2026-12-30", "支出", "35"), ("2026-12-30", "支出", "10")])
        self.assertRecorded("午饭花了20，奶茶10",
                            [("2026-12-30", "支出", "20"), ("2026-12-30", "支出", "10")])
        self.assertRecorded("午饭一共20，奶茶10",
                            [("2026-12-30", "支出", "20"), ("2026-12-30", "支出", "10")])
        self.assertRecorded("花了35，花了20",
                            [("2026-12-30", "支出", "35"), ("2026-12-30", "支出", "20")])
        self.assertRecorded("生活费一共3000，午饭20",
                            [("2026-12-30", "收入", "3000"), ("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20，奶茶15",
                            [("2026-12-30", "支出", "20"), ("2026-12-30", "支出", "15")])

    def test_hosted_parser_matches_local(self):
        hosted = load_hosted()
        if hosted is None:
            self.skipTest("uagents not installed")
        for text in ("午饭20$", "午饭＄20", "昨晚晚饭20", "前晚晚饭20", "生活费没到账3000",
                     "生活费3000，还没到账", "退款20，还没退", "一共花了35，午饭20奶茶15",
                     "花了35，午饭20", "午饭20，其中奶茶5", "一共花了35", "午饭20，奶茶15",
                     "退款20，昨天买的零食退了", "生活费到了3000"):
            self.assertEqual(hosted.parse_message(text, TODAY), bk.parse_message(text, TODAY), text)


if __name__ == "__main__":
    unittest.main()
