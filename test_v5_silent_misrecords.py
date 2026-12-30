#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v5: remaining silent mis-records found by the phase 4 audit (today = 2026-12-30).

Covers: amount-less items outside the keyword list ("看电影，午饭20") and inside
one clause ("午饭20 奶茶"); income words followed by a spending verb
("生活费用了20"); dates written after the entry ("午饭20，昨天"); vague periods
("上周午饭20"); shared costs ("两人一共花了60，我付了30"); "20刀".
Every case runs against bookkeeping.py and the hosted copy agentverse_paste.py.
"""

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


class V5Base(unittest.TestCase):
    def parsers(self):
        mods = [bk]
        hosted = load_hosted()
        if hosted is not None:
            mods.append(hosted)
        return mods

    def assertRecorded(self, text, expected):
        for mod in self.parsers():
            result = mod.parse_message(text, TODAY)
            self.assertEqual(result["problems"], [], (mod.__name__, text, result["problems"]))
            got = [(e["date"], e["type"], e["amount"]) for e in result["entries"]]
            self.assertEqual(got, expected, (mod.__name__, text))

    def assertRejected(self, text, fragment):
        for mod in self.parsers():
            result = mod.parse_message(text, TODAY)
            self.assertTrue(result["problems"], (mod.__name__, text))
            self.assertTrue(any(fragment in p for p in result["problems"]),
                            (mod.__name__, text, result["problems"]))
            self.assertEqual(mod.fallback_parse(text, TODAY), [], (mod.__name__, text))


class MissingItemTests(V5Base):
    def test_activity_clause_without_amount_is_reported(self):
        for text in ("看电影，午饭20", "午饭20，看电影", "唱歌，午饭20", "午饭20，逛街",
                     "看病，午饭20", "旅游，午饭20", "午饭20，健身"):
            self.assertRejected(text, "还没写金额")

    def test_second_item_inside_clause_is_reported(self):
        for text in ("午饭20 奶茶", "午饭20和奶茶", "午饭20奶茶", "晚饭18 奶茶",
                     "午饭20元 奶茶", "午饭20 看电影", "午饭20 打车", "打车15 午饭",
                     "20元午饭 奶茶", "午饭20 奶茶 打车15", "午饭20 打车15 奶茶",
                     "昨天午饭20 奶茶", "午饭20以及奶茶", "午饭20还有奶茶"):
            self.assertRejected(text, "还没写金额")

    def test_single_item_descriptions_still_recorded(self):
        self.assertRecorded("午饭20 外卖", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20外卖", [("2026-12-30", "支出", "20")])
        self.assertRecorded("外卖午饭20", [("2026-12-30", "支出", "20")])
        self.assertRecorded("咖啡奶茶20", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20 加咖啡", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20 套餐", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20块 3杯奶茶", [("2026-12-30", "支出", "20")])
        self.assertRecorded("花了35买书，打车10",
                            [("2026-12-30", "支出", "35"), ("2026-12-30", "支出", "10")])
        self.assertRecorded("午饭20 打车15",
                            [("2026-12-30", "支出", "20"), ("2026-12-30", "支出", "15")])
        self.assertRecorded("午饭20 奶茶15",
                            [("2026-12-30", "支出", "20"), ("2026-12-30", "支出", "15")])
        self.assertRecorded("午饭20 好吃", [("2026-12-30", "支出", "20")])
        self.assertRecorded("打车20 去学校", [("2026-12-30", "支出", "20")])
        self.assertRecorded("12月29日午饭20", [("2026-12-29", "支出", "20")])
        self.assertRecorded("午饭20，谢谢", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20，和同学一起", [("2026-12-30", "支出", "20")])

    def test_rejected_item_is_not_written_by_any_entry_point(self):
        tools = LedgerTalkTools()
        reply = tools.handle_message("看电影，午饭20", TODAY)
        self.assertNotIn("已记录", reply["reply"])
        hosted = load_hosted()
        if hosted is not None:
            _, entries, changed = hosted.handle_text([], "午饭20 奶茶", TODAY)
            self.assertEqual(entries, [])
            self.assertFalse(changed)
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger.md"
            bk.process_input("午饭20 奶茶", ledger, TODAY)
            self.assertEqual(bk.read_entries(ledger), [])


class SpentIncomeWordTests(V5Base):
    def test_spending_verb_makes_income_word_an_expense(self):
        for text in ("生活费用了20", "生活费用掉20", "生活费用掉了20", "生活费用出去20"):
            self.assertRecorded(text, [("2026-12-30", "支出", "20")])
        self.assertRecorded("工资用了300", [("2026-12-30", "支出", "300")])
        self.assertRecorded("奖学金用了100", [("2026-12-30", "支出", "100")])
        for mod in self.parsers():
            entry = mod.parse_message("生活费用了20", TODAY)["entries"][0]
            self.assertEqual(entry["category"], "生活费")

    def test_income_without_spending_verb_stays_income(self):
        self.assertRecorded("生活费到了3000", [("2026-12-30", "收入", "3000")])
        self.assertRecorded("生活费3000", [("2026-12-30", "收入", "3000")])
        self.assertRecorded("生活费3000到账", [("2026-12-30", "收入", "3000")])
        self.assertRecorded("生活费花了20", [("2026-12-30", "支出", "20")])
        self.assertRecorded("用生活费买书20", [("2026-12-30", "支出", "20")])


class TrailingDateTests(V5Base):
    def test_trailing_date_applies_to_single_entry(self):
        cases = {
            "午饭20，昨天": "2026-12-29",
            "午饭20，前天": "2026-12-28",
            "午饭20，大前天": "2026-12-27",
            "午饭20，上周五": "2026-12-25",
            "午饭20，上周末": "2026-12-26",
            "午饭20，周一": "2026-12-28",
            "午饭20，12月28日": "2026-12-28",
            "午饭20，12月28号": "2026-12-28",
            "午饭20，2026-12-28": "2026-12-28",
            "午饭20，2026年12月28日": "2026-12-28",
            "午饭20，昨天的": "2026-12-29",
            "午饭20，前天晚上": "2026-12-28",
            "午饭20，昨晚": "2026-12-29",
            "午饭20，昨天吃的": "2026-12-29",
            "午饭20，昨天买的": "2026-12-29",
            "午饭20，三天前": "2026-12-27",
            "午饭20，昨天，谢谢": "2026-12-29",
            "午饭20，昨天，昨天": "2026-12-29",
        }
        for text, date in cases.items():
            self.assertRecorded(text, [(date, "支出", "20")])
        self.assertRecorded("生活费3000，昨天", [("2026-12-29", "收入", "3000")])
        self.assertRecorded("退款20，昨天", [("2026-12-29", "退款", "20")])
        self.assertRecorded("午饭20，今天", [("2026-12-30", "支出", "20")])

    def test_trailing_date_with_several_entries_is_rejected(self):
        self.assertRejected("午饭20，打车15，昨天", "多笔")
        self.assertRejected("午饭20，昨天，打车15", "日期")

    def test_conflicting_dates_are_rejected(self):
        self.assertRejected("昨天午饭20，前天", "不一致")
        self.assertRejected("午饭20，昨天，前天", "不一致")
        self.assertRejected("前天午饭20，三天前", "不一致")

    def test_future_trailing_date_still_rejected(self):
        self.assertRejected("午饭20，明天", "未来")
        self.assertRejected("午饭20，12月31日", "未来")

    def test_leading_dates_unchanged(self):
        self.assertRecorded("昨天，午饭20", [("2026-12-29", "支出", "20")])
        self.assertRecorded("昨天，午饭20，打车15",
                            [("2026-12-29", "支出", "20"), ("2026-12-29", "支出", "15")])
        self.assertRecorded("昨天午饭20，打车15",
                            [("2026-12-29", "支出", "20"), ("2026-12-29", "支出", "15")])
        self.assertRecorded("退款20，昨天买的零食退了", [("2026-12-30", "退款", "20")])

    def test_days_ago_is_parsed(self):
        self.assertRecorded("三天前午饭20", [("2026-12-27", "支出", "20")])
        self.assertRecorded("3天前午饭20", [("2026-12-27", "支出", "20")])
        self.assertRecorded("5天前午饭20", [("2026-12-25", "支出", "20")])
        self.assertRecorded("二十天前午饭20", [("2026-12-10", "支出", "20")])
        self.assertRecorded("三天前，午饭20，打车15",
                            [("2026-12-27", "支出", "20"), ("2026-12-27", "支出", "15")])

    def test_vague_period_is_rejected_not_booked_today(self):
        for text in ("上周午饭20", "上个月午饭20", "去年午饭20", "午饭20，上周",
                     "午饭20，上个月", "午饭20，去年", "上周，午饭20", "几天前午饭20",
                     "一周前午饭20", "上上周，午饭20", "上个月生活费3000"):
            self.assertRejected(text, "没有指明具体哪一天")

    def test_specific_weekdays_and_non_date_uses_unchanged(self):
        self.assertRecorded("上周三午饭20", [("2026-12-23", "支出", "20")])
        self.assertRecorded("上周末午饭20", [("2026-12-26", "支出", "20")])
        self.assertRecorded("买上周刊20", [("2026-12-30", "支出", "20")])
        self.assertRecorded("买上周的报纸5", [("2026-12-30", "支出", "5")])


class SharedCostTests(V5Base):
    def test_group_total_plus_own_share_records_only_share(self):
        for text in ("两人一共花了60，我付了30", "我付了30，两人一共花了60",
                     "两人一共花了60，我付了30，谢谢", "我们一起花了60，我付了30",
                     "大家一共花了60，我付了30", "和同学一共花了60，我付了30",
                     "两人共花了60，我付了30", "两人一共花了60元，我付了30元"):
            self.assertRecorded(text, [("2026-12-30", "支出", "30")])
        self.assertRecorded("四人一共花了60，我付了15", [("2026-12-30", "支出", "15")])

    def test_group_total_with_other_entries_is_rejected(self):
        self.assertRejected("两人一共花了60，打车30", "重复计算")
        self.assertRejected("两人一共花了60，我付了30，打车10", "重复计算")
        self.assertRejected("两人一共花了30，我付了60", "重复计算")

    def test_generic_shopping_with_other_entries_is_rejected(self):
        for text in ("买东西花了80，买书30", "买书30，买东西花了80", "购物花了80，买书30",
                     "花了80买东西，买书30", "买东西花了80，打车10"):
            self.assertRejected(text, "重复计算")

    def test_single_totals_and_aa_unchanged(self):
        # v6: a shared total on its own no longer silently records the full amount.
        self.assertRejected("两人一共花了60", "多人合计")
        self.assertRecorded("买东西花了80", [("2026-12-30", "支出", "80")])
        self.assertRecorded("买东西花了80，谢谢", [("2026-12-30", "支出", "80")])
        self.assertRecorded("AA晚饭60，我付了30", [("2026-12-30", "支出", "30")])
        self.assertRecorded("一共花了35", [("2026-12-30", "支出", "35")])


class DaoCurrencyTests(V5Base):
    def test_dao_after_number_is_foreign_currency(self):
        for text in ("午饭20刀", "20刀午饭", "午饭20 刀", "午饭20刀，奶茶10"):
            self.assertRejected(text, "外币")

    def test_knife_purchases_unchanged(self):
        self.assertRecorded("买刀20", [("2026-12-30", "支出", "20")])
        self.assertRecorded("买菜刀20", [("2026-12-30", "支出", "20")])
        self.assertRecorded("买刀片10", [("2026-12-30", "支出", "10")])


class ParityTests(unittest.TestCase):
    def test_hosted_parser_matches_local(self):
        hosted = load_hosted()
        if hosted is None:
            self.skipTest("uagents not installed")
        for text in ("看电影，午饭20", "午饭20 奶茶", "生活费用了20", "午饭20，昨天",
                     "午饭20，打车15，昨天", "上周午饭20", "三天前午饭20",
                     "两人一共花了60，我付了30", "买东西花了80，买书30", "午饭20刀"):
            self.assertEqual(hosted.parse_message(text, TODAY), bk.parse_message(text, TODAY), text)


if __name__ == "__main__":
    unittest.main()
