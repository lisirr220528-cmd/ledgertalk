#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v6: remaining counterexamples and over-rejection fixes on top of v5 (today = 2026-12-30).

Covers: amount-less stationery/fruit items; "生活费没用20"; 分/毛 inside 分期/毛豆;
去年/前年 + month/day; 上周一共 / 上周天气; shared totals without the user's share;
Chinese-numeral quantities ("两杯") vs Arabic ("3杯"); the "午饭20 咖啡" boundary.
Every case runs against bookkeeping.py and the hosted copy agentverse_paste.py.
"""

import datetime as dt
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import bookkeeping as bk

TODAY = dt.date(2026, 12, 30)
HERE = Path(__file__).resolve().parent


def load_hosted():
    try:
        import agentverse_paste
    except ImportError:
        return None
    return agentverse_paste


class V6Base(unittest.TestCase):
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


class PlainItemTests(V6Base):
    def test_amount_less_plain_item_clause_is_reported(self):
        for text in ("文具，奶茶12", "午饭20，水果", "午饭20，文具", "水果，午饭20",
                     "买药20，水果", "充电器，午饭20", "苹果，午饭20", "药，午饭20",
                     "午饭20，买了药", "笔，午饭20"):
            self.assertRejected(text, "还没写金额")

    def test_amount_less_plain_item_in_same_clause_is_reported(self):
        for text in ("午饭20 文具", "午饭20和水果", "午饭20 买文具"):
            self.assertRejected(text, "还没写金额")

    def test_items_with_amounts_and_non_items_unchanged(self):
        self.assertRecorded("买文具5，午饭20", [("2026-12-30", "支出", "5"), ("2026-12-30", "支出", "20")])
        self.assertRecorded("买文具20", [("2026-12-30", "支出", "20")])
        for text in ("午饭20，水果店", "水果店，午饭20", "午饭20，送水果", "午饭20 加水果",
                     "午饭20，谢谢", "午饭20，好吃"):
            self.assertRecorded(text, [("2026-12-30", "支出", "20")])
        # A plain item on its own still records nothing and asks nothing new.
        for mod in self.parsers():
            result = mod.parse_message("文具", TODAY)
            self.assertEqual((result["entries"], result["problems"]), ([], []), mod.__name__)

    def test_verb_items_from_v5_still_reported(self):
        for text in ("买文具，午饭20", "买水果，打车15", "买水果，午饭20，打车15"):
            self.assertRejected(text, "还没写金额")


class UnusedAllowanceTests(V6Base):
    def test_negated_use_is_not_income(self):
        for text in ("生活费没用20", "生活费没有用20", "生活费还没用20", "工资没用300",
                     "生活费没用到20", "生活费没用完"):
            self.assertRejected(text, "没有用掉")

    def test_spending_and_arrival_unchanged(self):
        self.assertRecorded("生活费用了20", [("2026-12-30", "支出", "20")])
        self.assertRecorded("生活费花了20", [("2026-12-30", "支出", "20")])
        self.assertRecorded("生活费到了3000", [("2026-12-30", "收入", "3000")])
        self.assertRejected("生活费没花20", "没有花这笔钱")


class FenMaoWordTests(V6Base):
    def test_fen_mao_starting_a_word_is_not_a_unit(self):
        for text in ("午饭20 分期", "午饭20分期", "午饭20 分期付款", "打车15 分期还了",
                     "午饭20 分期还了"):
            with self.subTest(text=text):
                self.assertRecorded(text, [("2026-12-30", "支出", "15" if "打车" in text else "20")])
        self.assertRecorded("午饭20 毛豆", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20毛豆", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20 毛线", [("2026-12-30", "支出", "20")])

    def test_real_fen_mao_units_unchanged(self):
        self.assertRecorded("午饭20分", [("2026-12-30", "支出", "0.2")])
        self.assertRecorded("午饭20 分", [("2026-12-30", "支出", "0.2")])
        self.assertRecorded("午饭20分钱", [("2026-12-30", "支出", "0.2")])
        self.assertRecorded("晚饭5毛", [("2026-12-30", "支出", "0.5")])
        self.assertRecorded("晚饭5毛钱", [("2026-12-30", "支出", "0.5")])
        self.assertRecorded("午饭20毛", [("2026-12-30", "支出", "2")])
        self.assertRecorded("午饭2毛5", [("2026-12-30", "支出", "0.25")])
        self.assertRecorded("买毛豆15", [("2026-12-30", "支出", "15")])


class LastYearDateTests(V6Base):
    def test_year_word_before_month_day_sets_the_year(self):
        self.assertRecorded("去年12月28日午饭20", [("2025-12-28", "支出", "20")])
        self.assertRecorded("去年12月28号午饭20", [("2025-12-28", "支出", "20")])
        self.assertRecorded("去年的12月28日午饭20", [("2025-12-28", "支出", "20")])
        self.assertRecorded("去年十二月二十八日午饭20", [("2025-12-28", "支出", "20")])
        self.assertRecorded("前年12月28日午饭20", [("2024-12-28", "支出", "20")])
        self.assertRecorded("去年1月5日午饭20", [("2025-01-05", "支出", "20")])
        self.assertRecorded("去年12月31日午饭20", [("2025-12-31", "支出", "20")])
        self.assertRecorded("去年12月28日，午饭20", [("2025-12-28", "支出", "20")])
        self.assertRecorded("午饭20，去年12月28日", [("2025-12-28", "支出", "20")])

    def test_dates_without_year_word_unchanged(self):
        self.assertRecorded("12月28日午饭20", [("2026-12-28", "支出", "20")])
        self.assertRecorded("午饭20，12月28日", [("2026-12-28", "支出", "20")])
        self.assertRejected("去年午饭20", "没有指明具体哪一天")
        self.assertRejected("午饭20，去年", "没有指明具体哪一天")


class WeekWordTests(V6Base):
    def test_yi_gong_and_tian_qi_are_not_weekdays(self):
        for text in ("上周一共花了200", "上周一共花了35", "上周一起吃饭60", "上周天气不好，午饭20"):
            self.assertRejected(text, "没有指明具体哪一天")

    def test_last_sunday_and_real_weekdays_unchanged(self):
        self.assertRecorded("上周天午饭20", [("2026-12-27", "支出", "20")])
        self.assertRecorded("上周天打车15", [("2026-12-27", "支出", "15")])
        self.assertRecorded("上周天，午饭20", [("2026-12-27", "支出", "20")])
        self.assertRecorded("上周日午饭20", [("2026-12-27", "支出", "20")])
        self.assertRecorded("上周三午饭20", [("2026-12-23", "支出", "20")])
        self.assertRecorded("上周末午饭20", [("2026-12-26", "支出", "20")])
        self.assertRecorded("这周一午饭20", [("2026-12-28", "支出", "20")])
        self.assertRecorded("上周一一共花了20", [("2026-12-21", "支出", "20")])
        self.assertRejected("上周午饭20", "没有指明具体哪一天")


class SharedTotalTests(V6Base):
    def test_shared_total_alone_asks_for_own_share(self):
        for text in ("两人一共花了60", "两人一共60", "我们一共花了60", "大家一起吃饭60",
                     "和同学一共花了60", "两人一共60，谢谢"):
            self.assertRejected(text, "多人合计")

    def test_own_share_in_same_clause_records_share(self):
        self.assertRecorded("两人一共60我付了30", [("2026-12-30", "支出", "30")])
        self.assertRecorded("两人一共花了60我付了30", [("2026-12-30", "支出", "30")])
        self.assertRejected("两人一共60我付了80", "多人合计")

    def test_own_share_in_next_clause_still_records_share(self):
        for text in ("两人一共花了60，我付了30", "两人一共60，我付了30", "我付了30，两人一共60",
                     "两人一共花了60，我付了30，谢谢"):
            self.assertRecorded(text, [("2026-12-30", "支出", "30")])
        self.assertRejected("两人一共花了60，打车15", "重复计算")
        self.assertRejected("两人一共花了60，我付了80", "重复计算")

    def test_personal_total_unchanged(self):
        self.assertRecorded("一共花了60", [("2026-12-30", "支出", "60")])
        self.assertRecorded("一共花了35", [("2026-12-30", "支出", "35")])


class CoffeeBoundaryTests(V6Base):
    def test_extra_drink_without_price_is_rejected_consistently(self):
        for text in ("午饭20 咖啡", "午饭20 奶茶", "午饭20 饮料", "午饭20和咖啡", "午饭20，咖啡",
                     "午饭20块咖啡", "午饭20 咖啡和奶茶"):
            self.assertRejected(text, "还没写金额")

    def test_included_or_priced_drink_is_recorded(self):
        self.assertRecorded("午饭20 加咖啡", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20含咖啡", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭咖啡20", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20 咖啡15", [("2026-12-30", "支出", "20"), ("2026-12-30", "支出", "15")])
        self.assertRecorded("午饭20 外卖", [("2026-12-30", "支出", "20")])


class QuantityTests(V6Base):
    def test_chinese_and_arabic_quantities_behave_the_same(self):
        pairs = [
            ("奶茶两杯20", "奶茶3杯20"),
            ("两杯咖啡30", "3杯咖啡30"),
            ("午饭20 两杯奶茶", "午饭20 3杯奶茶"),
            ("两杯奶茶20", "3杯奶茶20"),
            ("午饭20 两杯", "午饭20 3杯"),
            ("午饭20 两个包子", "午饭20 2个包子"),
            ("买了两杯奶茶20", "买了3杯奶茶20"),
            ("午饭20 两杯奶茶10", "午饭20 3杯奶茶10"),
        ]
        for cn, ar in pairs:
            with self.subTest(cn=cn, ar=ar):
                for mod in self.parsers():
                    a = mod.parse_message(cn, TODAY)
                    b = mod.parse_message(ar, TODAY)
                    self.assertEqual(a["problems"], b["problems"], (mod.__name__, cn, ar))
                    self.assertEqual(
                        [(e["date"], e["type"], e["amount"]) for e in a["entries"]],
                        [(e["date"], e["type"], e["amount"]) for e in b["entries"]],
                        (mod.__name__, cn, ar),
                    )
        self.assertRecorded("午饭20 两杯奶茶", [("2026-12-30", "支出", "20")])
        self.assertRecorded("午饭20 3杯奶茶", [("2026-12-30", "支出", "20")])


class ParityTests(unittest.TestCase):
    def test_hosted_parser_matches_local(self):
        hosted = load_hosted()
        if hosted is None:
            self.skipTest("uagents not installed")
        for text in ("文具，奶茶12", "生活费没用20", "午饭20 分期", "午饭20 毛豆",
                     "去年12月28日午饭20", "上周一共花了200", "上周天午饭20",
                     "两人一共花了60", "两人一共60我付了30", "午饭20 咖啡", "午饭20 两杯奶茶"):
            self.assertEqual(hosted.parse_message(text, TODAY), bk.parse_message(text, TODAY), text)


class DemoSyncTests(unittest.TestCase):
    """demo.html embeds the hosted rule parser transpiled to JavaScript."""

    CASES = [
        "生活费3000到了", "买零食12.53晚饭18", "退款20，昨天买的零食退了", "和室友AA晚饭60，我付了30",
        "还剩多少", "生活费用了20", "生活费没用20", "看电影，午饭20", "午饭20 奶茶", "文具，奶茶12",
        "午饭20，水果", "午饭20，昨天", "上周午饭20", "上周一共花了200", "上周天午饭20",
        "两人一共花了60", "两人一共60我付了30", "两人一共花了60，我付了30", "午饭20刀",
        "午饭20 分期", "午饭20 毛豆", "去年12月28日午饭20", "午饭20 咖啡", "午饭20 两杯奶茶",
        "午饭20 3杯奶茶", "晚饭5毛", "买书30", "午饭20，打车15", "删除", "午饭没花钱",
    ]

    def test_demo_uses_embedded_parser(self):
        html = (HERE / "demo.html").read_text(encoding="utf-8")
        self.assertIn("const LT = (() => {", html)
        self.assertIn("LT.handle_text(entries, text, null)", html)
        self.assertNotIn("const KEYWORDS=", html)

    def test_demo_replies_match_hosted_agent(self):
        node = shutil.which("node")
        hosted = load_hosted()
        if node is None or hosted is None:
            self.skipTest("node or uagents not available")
        html = (HERE / "demo.html").read_text(encoding="utf-8")
        scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
        harness = r'''
function mkEl(){ return {children:[], textContent:'', className:'', appendChild(c){this.children.push(c)}, scrollTop:0, scrollHeight:0, value:'', onclick:null, onsubmit:null}; }
const els = {};
global.document = { getElementById(id){ return els[id] ||= mkEl(); }, createElement(){ return mkEl(); } };
'''
        runner = r'''
const cases = JSON.parse(process.env.LT_CASES);
const out = [];
for (const t of cases) {
  entries = [];
  handle('生活费3000到了');
  handle(t);
  out.push({reply: els.chat.children[els.chat.children.length - 1].textContent, n: entries.length});
}
console.log(JSON.stringify(out));
'''
        import json
        proc = subprocess.run(
            [node, "-e", harness + chr(10).join(scripts) + runner],
            env={**__import__('os').environ, "LT_CASES": json.dumps(self.CASES, ensure_ascii=False)},
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = json.loads(proc.stdout)
        for text, g in zip(self.CASES, got):
            led = hosted.handle_text([], "生活费3000到了", TODAY)[1]
            reply, led2, _ = hosted.handle_text(led, text, TODAY)
            self.assertEqual(g["reply"], reply, text)
            self.assertEqual(g["n"], len(led2), text)


if __name__ == "__main__":
    unittest.main()
