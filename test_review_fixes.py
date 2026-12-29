#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Regression tests for the fixes from the LedgerTalk code review.

Run: python3 test_review_fixes.py
"""

import datetime as dt
import os
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bookkeeping as b  # noqa: E402
import agent_tools as agent_tools_module  # noqa: E402
from agent_tools import LedgerTalkTools  # noqa: E402
from ledger_store import LedgerStore  # noqa: E402

TODAY = dt.date(2026, 12, 29)


def parsed(text, today=TODAY):
    return b.parse_message(text, today)


def brief(entries):
    return [(e["date"], e["type"], e["amount"], e["category"]) for e in entries]


class AmountTests(unittest.TestCase):
    """L4 / L5: ambiguous or invalid amounts are rejected, not mis-recorded."""

    def reject(self, text):
        r = parsed(text)
        self.assertEqual(r["entries"], [], text)
        self.assertTrue(r["problems"], text)
        self.assertEqual(b.fallback_parse(text, TODAY), [], text)

    def test_negative(self):
        self.reject("晚饭-18")

    def test_zero(self):
        self.reject("晚饭0")

    def test_three_decimals(self):
        self.reject("晚饭1.999")

    def test_leading_dot(self):
        self.reject("晚饭.5元")

    def test_thousands_comma(self):
        self.reject("晚饭1,000元")

    def test_wan(self):
        self.reject("晚饭1万")
        self.reject("生活费3千到了")
        self.reject("晚饭二十元")

    def test_huge(self):
        self.reject("晚饭" + "9" * 30)

    def test_scientific(self):
        self.reject("晚饭1e3")

    def test_quantity_then_amount(self):
        self.assertEqual(brief(b.fallback_parse("晚饭2杯18元", TODAY)),
                         [("2026-12-29", "支出", "18", "餐饮")])

    def test_time_then_amount(self):
        self.assertEqual(brief(b.fallback_parse("晚饭18点吃了20元", TODAY)),
                         [("2026-12-29", "支出", "20", "餐饮")])

    def test_decimal_amount_rejects_negative_and_nonfinite(self):
        with self.assertRaises(ValueError):
            b.decimal_amount("-18")
        with self.assertRaises(Exception):
            b.decimal_amount("NaN")
        with self.assertRaises(Exception):
            b.decimal_amount("Infinity")

    def test_half_up_rounding(self):
        self.assertEqual(b.decimal_amount("1.005"), Decimal("1.01"))
        self.assertEqual(b.decimal_amount("1.015"), Decimal("1.02"))


class MultiClauseTests(unittest.TestCase):
    """L6: every clause is parsed; nothing is silently dropped."""

    def test_expense_plus_income(self):
        self.assertEqual(
            brief(b.fallback_parse("午饭20，工资500到了", TODAY)),
            [("2026-12-29", "支出", "20", "餐饮"), ("2026-12-29", "收入", "500", "工资")],
        )

    def test_refund_plus_expense(self):
        self.assertEqual(
            [(e["type"], e["amount"]) for e in b.fallback_parse("退款20，晚饭18", TODAY)],
            [("退款", "20"), ("支出", "18")],
        )

    def test_aa_plus_taxi(self):
        self.assertEqual(
            [(e["type"], e["amount"], e["category"]) for e in
             b.fallback_parse("和室友AA晚饭60，我付了30，打车10", TODAY)],
            [("支出", "30", "餐饮"), ("支出", "10", "交通")],
        )

    def test_no_spend_clause_does_not_drop_rest(self):
        self.assertEqual(
            [(e["amount"]) for e in b.fallback_parse("早饭没花钱，晚饭18", TODAY)], ["18"]
        )

    def test_unknown_item_is_recorded(self):
        self.assertEqual(
            [e["amount"] for e in b.fallback_parse("晚饭18，买伞30", TODAY)], ["18", "30"]
        )

    def test_newline_separated(self):
        self.assertEqual(
            [e["amount"] for e in b.fallback_parse("晚饭18\n午饭12", TODAY)], ["18", "12"]
        )

    def test_refund_note_kept(self):
        entries = b.fallback_parse("退款20，昨天买的零食退了", TODAY)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["category"], "餐饮")
        self.assertEqual(entries[0]["date"], "2026-12-29")


class SemanticTests(unittest.TestCase):
    """L7 / L8: direction, negation, deletion, AA share, foreign currency."""

    def test_allowance_spent_is_expense(self):
        for text in ("生活费买书50", "花了生活费50"):
            entries = b.fallback_parse(text, TODAY)
            self.assertEqual([e["type"] for e in entries], ["支出"], text)
        self.assertEqual(b.fallback_parse("生活费买书50", TODAY)[0]["category"], "学习")

    def test_negated_refund(self):
        entries = b.fallback_parse("不需要退款，晚饭18", TODAY)
        self.assertEqual([(e["type"], e["amount"]) for e in entries], [("支出", "18")])

    def test_negated_spend(self):
        r = parsed("晚饭没花18元")
        self.assertEqual(r["entries"], [])
        self.assertTrue(r["problems"])

    def test_delete_is_not_an_expense(self):
        tools = LedgerTalkTools()
        r = tools.handle_message("删除晚饭18", TODAY)
        self.assertEqual(r["recorded"], [])
        self.assertEqual(tools.entries, [])
        self.assertIn("删除", r["reply"])

    def test_aa_without_share_asks(self):
        r = parsed("AA晚饭60")
        self.assertEqual(r["entries"], [])
        self.assertIn("我付了", r["problems"][0])

    def test_foreign_currency(self):
        for text in ("晚饭20美元", "晚饭$20", "晚饭18美元和打车10"):
            r = parsed(text)
            self.assertEqual(r["entries"], [], text)
            self.assertIn("外币", r["problems"][0])


class DateTests(unittest.TestCase):
    """L9: per-clause dates, invalid dates, cross-year, 大前天."""

    def test_per_clause_dates(self):
        self.assertEqual(
            [(e["date"], e["amount"]) for e in b.fallback_parse("昨天晚饭18，今天午饭12", TODAY)],
            [("2026-12-28", "18"), ("2026-12-29", "12")],
        )

    def test_invalid_date(self):
        r = parsed("2026-02-30晚饭18")
        self.assertEqual(r["entries"], [])
        self.assertIn("不存在", r["problems"][0])

    def test_cross_year(self):
        entries = b.fallback_parse("12月31日晚饭18", dt.date(2027, 1, 1))
        self.assertEqual(entries[0]["date"], "2026-12-31")

    def test_da_qian_tian(self):
        self.assertEqual(b.fallback_parse("大前天晚饭18", TODAY)[0]["date"], "2026-12-26")

    def test_date_not_amount(self):
        self.assertEqual(b.fallback_parse("晚饭昨天12月10日", TODAY), [])

    def test_future_relative_rejected(self):
        self.assertEqual(b.fallback_parse("明天晚饭18", TODAY), [])


class TimezoneTests(unittest.TestCase):
    """L10: default 'today' is Asia/Shanghai."""

    def test_local_today_uses_shanghai(self):
        fixed = dt.datetime(2026, 12, 31, 17, 30, tzinfo=dt.timezone.utc)  # 01:30 Jan 1 in Shanghai

        class FakeDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

        with mock.patch.object(b.dt, "datetime", FakeDateTime):
            self.assertEqual(b.local_today(), dt.date(2027, 1, 1))


class CycleTests(unittest.TestCase):
    """L11 / L12: allowance cycle and mixed queries."""

    def test_top_up_within_cycle_accumulates(self):
        t = LedgerTalkTools()
        t.handle_message("生活费3000到了", "2026-12-01")
        t.handle_message("晚饭100", "2026-12-02")
        r = t.handle_message("生活费200到了", "2026-12-20")
        self.assertEqual(r["summary"]["period_start"], "2026-12-01")
        self.assertEqual(r["summary"]["balance"], 3100.0)

    def test_expired_cycle_rolls_and_carries(self):
        t = LedgerTalkTools()
        t.handle_message("生活费3000到了", "2026-12-01")
        t.handle_message("晚饭100", "2026-12-02")
        t.handle_message("生活费200到了", "2026-12-20")
        t.handle_message("晚饭50", "2027-02-01")
        r = t.handle_message("还剩多少", "2027-02-01")
        self.assertEqual(r["summary"]["period_start"], "2027-02-01")
        self.assertEqual(r["summary"]["balance"], 3050.0)
        self.assertIn("结转", r["reply"])

    def test_record_then_query(self):
        t = LedgerTalkTools()
        t.handle_message("生活费3000到了", "2026-12-01")
        r = t.handle_message("晚饭18，还剩多少", "2026-12-02")
        self.assertEqual(len(r["recorded"]), 1)
        self.assertEqual(r["summary"]["balance"], 2982.0)

    def test_query_without_allowance_shows_spending(self):
        t = LedgerTalkTools()
        t.handle_message("晚饭18", "2026-12-02")
        r = t.handle_message("还剩多少", "2026-12-02")
        self.assertIn("本月已花 ¥18.00", r["reply"])


class LLMValidationTests(unittest.TestCase):
    """S5: strict schema validation, whole batch rejected."""

    def norm(self, data):
        return b.normalize_llm_entries(data, TODAY)

    def test_valid(self):
        out = self.norm([{"date": "2026-12-28", "type": "支出", "amount": 18,
                          "category": "餐饮", "note": "晚饭"}])
        self.assertEqual(brief(out), [("2026-12-28", "支出", "18", "餐饮")])

    def test_negative_rejected(self):
        with self.assertRaises(ValueError):
            self.norm([{"type": "支出", "amount": -18}])
        with self.assertRaises(ValueError):
            self.norm([{"type": "支出", "amount": "-18"}])

    def test_bad_types_rejected(self):
        with self.assertRaises(ValueError):
            self.norm([{"type": "支出", "amount": 5, "category": ["x"]}])
        with self.assertRaises(ValueError):
            self.norm([{"type": "支出", "amount": True}])
        with self.assertRaises(ValueError):
            self.norm([{"type": "支出", "amount": "NaN"}])

    def test_future_and_invalid_dates(self):
        with self.assertRaises(ValueError):
            self.norm([{"type": "支出", "amount": 5, "date": "2099-01-01"}])
        with self.assertRaises(ValueError):
            self.norm([{"type": "支出", "amount": 5, "date": "2026-02-30"}])

    def test_foreign_currency(self):
        with self.assertRaises(ValueError):
            self.norm([{"type": "支出", "amount": 5, "currency": "USD"}])

    def test_partial_invalid_rejects_batch(self):
        with self.assertRaises(ValueError):
            self.norm([{"type": "支出", "amount": 5}, {"type": "支出", "amount": -1}])

    def test_control_characters(self):
        with self.assertRaises(ValueError):
            self.norm([{"type": "支出", "amount": 5, "category": "餐\u2028饮"}])

    def test_too_many(self):
        with self.assertRaises(ValueError):
            self.norm([{"type": "支出", "amount": 5}] * 21)

    def test_prompt_marks_input_as_data(self):
        self.assertIn("仅是待解析的数据", b.build_system_prompt(TODAY))

    def test_https_required(self):
        b._check_base_url("https://api.example.com/v1")
        b._check_base_url("http://localhost:11434/v1")
        with self.assertRaises(RuntimeError):
            b._check_base_url("http://api.example.com/v1")


class LedgerFileTests(unittest.TestCase):
    """L13 / L2 / S7: markdown ledger integrity."""

    def test_control_chars_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "l.md"
            for note in ("第一行\r第二行", "a\u2028b", "晚饭|米饭", "晚饭\\"):
                p.write_text(b.LEDGER_HEADER)
                b.append_entries(p, [b.make_entry(TODAY, "支出", 1, "餐饮", note)])
                rows = b.read_entries(p)
                self.assertEqual(len(rows), 1, note)

    def test_missing_file_not_created(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "none.md"
            self.assertEqual(b.read_entries(p), [])
            self.assertFalse(p.exists())

    def test_corrupt_line_reported(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "l.md"
            p.write_text(b.LEDGER_HEADER + "| 坏行 | 支出 |\n| 2026-12-29 | 支出 | 3 | 餐饮 | 晚饭 |\n")
            problems = []
            rows = b.read_entries(p, problems)
            self.assertEqual(len(rows), 1)
            self.assertEqual(problems, [3])

    def test_permissions(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "l.md"
            b.append_entries(p, [b.make_entry(TODAY, "支出", 1, "餐饮", "晚饭")])
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)

    def test_failed_write_leaves_memory_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            t = LedgerTalkTools(Path(td) / "l.md")
            with mock.patch("agent_tools.append_entries", side_effect=OSError("disk full")):
                r = t.handle_message("晚饭18", TODAY)
            self.assertFalse(r["ok"])
            self.assertEqual(t.entries, [])
            self.assertIn("保存账本失败", r["reply"])


class StoreTests(unittest.TestCase):
    """L1 / S4 / L2: SQLite persistence and msg_id idempotency."""

    def test_persists_across_restart(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "l.sqlite3"
            store = LedgerStore(db)
            t = LedgerTalkTools(store=store, owner="alice")
            t.handle_message("生活费3000到了", TODAY, msg_id="m1")
            t.handle_message("晚饭18", TODAY, msg_id="m2")
            store.close()
            store = LedgerStore(db)
            again = LedgerTalkTools(store=store, owner="alice")
            self.assertEqual(len(again.entries), 2)
            self.assertEqual(LedgerTalkTools(store=store, owner="bob").entries, [])
            self.assertEqual(db.stat().st_mode & 0o777, 0o600)

    def test_duplicate_msg_id_not_recorded_twice(self):
        store = LedgerStore(":memory:")
        t = LedgerTalkTools(store=store, owner="alice")
        first = t.handle_message("晚饭18", TODAY, msg_id="same")
        second = t.handle_message("晚饭18", TODAY, msg_id="same")
        self.assertEqual(len(t.entries), 1)
        self.assertEqual(first["reply"], second["reply"])
        self.assertTrue(second.get("duplicate"))
        # Same id from another sender is a different message.
        other = LedgerTalkTools(store=store, owner="bob")
        other.handle_message("晚饭18", TODAY, msg_id="same")
        self.assertEqual(len(other.entries), 1)

    def test_duplicate_query_reply_cached(self):
        store = LedgerStore(":memory:")
        t = LedgerTalkTools(store=store, owner="alice")
        a = t.handle_message("还剩多少", TODAY, msg_id="q1")
        b_ = t.handle_message("还剩多少", TODAY, msg_id="q1")
        self.assertEqual(a["reply"], b_["reply"])


class LimitTests(unittest.TestCase):
    """S3: length and count limits."""

    def test_long_message_rejected(self):
        t = LedgerTalkTools()
        r = t.handle_message("晚饭18 " * 500, TODAY)
        self.assertFalse(r["ok"])
        self.assertEqual(t.entries, [])

    def test_too_many_entries(self):
        text = "，".join(["晚饭1"] * 21)
        r = parsed(text)
        self.assertTrue(r["problems"])


class AgentEntryTests(unittest.TestCase):
    """S1 / S2: seed refusal and no raw message logging."""

    def run_import(self, seed):
        env = dict(os.environ)
        env.pop("AGENT_SEED_PHRASE", None)
        if seed is not None:
            env["AGENT_SEED_PHRASE"] = seed
        env["LEDGERTALK_DB"] = os.path.join(tempfile.gettempdir(), "lt-seed-test.sqlite3")
        return subprocess.run(
            [sys.executable, "-c", "import agent"], cwd=HERE, env=env,
            capture_output=True, text=True,
        )

    def test_seed_required(self):
        try:
            import uagents  # noqa: F401
        except ImportError:
            self.skipTest("uagents not installed")
        for seed in (None, "", "   ", "ledgertalk-dev-seed-change-me"):
            result = self.run_import(seed)
            self.assertNotEqual(result.returncode, 0, repr(seed))
            self.assertIn("AGENT_SEED_PHRASE", result.stderr)
        self.assertEqual(self.run_import("a-long-random-seed-of-my-own").returncode, 0)

    def test_no_raw_message_logging(self):
        for name in ("agent.py", "agentverse_paste.py"):
            src = (HERE / name).read_text(encoding="utf-8")
            self.assertNotIn("received from %s: %s", src)
            self.assertNotIn("logger.exception", src)


class HostedAgentTests(unittest.TestCase):
    """Hosted agentverse_paste.py uses the same fixed parser."""

    def test_hosted_parser(self):
        try:
            import uagents  # noqa: F401
        except ImportError:
            self.skipTest("uagents not installed")
        import agentverse_paste as av

        entries = []
        for msg in ("生活费3000到了", "午饭20，工资500到了"):
            _, entries, _ = av.handle_text(entries, msg, TODAY)
        self.assertEqual([e["type"] for e in entries], ["收入", "支出", "收入"])
        reply, entries2, changed = av.handle_text(entries, "晚饭-18", TODAY)
        self.assertFalse(changed)
        self.assertEqual(entries2, entries)
        reply, _, changed = av.handle_text([], "晚饭18，还剩多少", TODAY)
        self.assertTrue(changed)


class NebiusModelTests(unittest.TestCase):
    """Default Nebius model and NEBIUS_MODEL override (offline)."""

    def call_parser(self, override=None):
        import types
        import nebius_llm

        fake_openai = types.ModuleType("openai")
        client = mock.Mock()
        content = (
            '[{"date":"2026-12-29","type":"支出","amount":18,'
            '"category":"餐饮","note":"晚饭"}]'
        )
        client.chat.completions.create.return_value = types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=content))]
        )
        fake_openai.OpenAI = mock.Mock(return_value=client)
        with mock.patch.dict(os.environ, {"NEBIUS_API_KEY": "test-key"}), \
                mock.patch.dict(sys.modules, {"openai": fake_openai}):
            os.environ.pop("NEBIUS_MODEL", None)
            if override is not None:
                os.environ["NEBIUS_MODEL"] = override
            result = nebius_llm.nebius_parse("晚饭18", today=TODAY)
        self.assertEqual(len(result), 1)
        self.assertEqual(Decimal(str(result[0]["amount"])), Decimal("18"))
        create = client.chat.completions.create
        create.assert_called_once()
        return create.call_args.kwargs["model"]

    def test_default_model(self):
        self.assertEqual(self.call_parser(), "Qwen/Qwen3-30B-A3B-Instruct-2507")

    def test_model_override(self):
        self.assertEqual(self.call_parser("zai-org/GLM-5.3-Flash"), "zai-org/GLM-5.3-Flash")


class Round3FutureDateTests(unittest.TestCase):
    """Round 3: future dates are rejected, relative to today in Asia/Shanghai."""

    def rejected(self, text, today=TODAY):
        r = parsed(text, today)
        self.assertEqual(r["entries"], [], text)
        self.assertTrue(any("未来" in p for p in r["problems"]), (text, r["problems"]))
        self.assertEqual(b.fallback_parse(text, today), [], text)

    def test_relative_future_words(self):
        for text in ("明天午饭20", "后天打车15", "大后天午饭20", "明日午饭20", "明晚晚饭20",
                     "下周一午饭20", "下个月午饭20", "明年午饭20"):
            self.rejected(text)

    def test_explicit_future_dates(self):
        for text in ("2027年1月3日午饭20", "2027-01-03 午饭20", "2026/12/30午饭20", "12月31日晚饭20", "12月30号午饭20"):
            self.rejected(text)

    def test_future_clause_rejects_whole_message(self):
        t = LedgerTalkTools()
        r = t.handle_message("昨天午饭20，2027年1月2日打车10", TODAY)
        self.assertFalse(r["ok"])
        self.assertEqual(t.entries, [])

    def test_today_and_past_still_recorded(self):
        self.assertEqual(b.fallback_parse("今天午饭20", TODAY)[0]["date"], "2026-12-29")
        self.assertEqual(b.fallback_parse("今晚晚饭20", TODAY)[0]["date"], "2026-12-29")
        self.assertEqual(b.fallback_parse("昨天晚饭20", TODAY)[0]["date"], "2026-12-28")
        self.assertEqual(b.fallback_parse("12月29日午饭20", TODAY)[0]["date"], "2026-12-29")

    def test_cross_year_backfill_not_treated_as_future(self):
        entries = b.fallback_parse("12月31日晚饭18", dt.date(2027, 1, 1))
        self.assertEqual(entries[0]["date"], "2026-12-31")

    def test_future_check_uses_shanghai_today(self):
        # 2026-12-31 17:30 UTC is 2027-01-01 01:30 in Shanghai, so 1月1日 is today, not future.
        fixed = dt.datetime(2026, 12, 31, 17, 30, tzinfo=dt.timezone.utc)

        class FakeDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

        with mock.patch.object(b.dt, "datetime", FakeDateTime):
            entries = b.fallback_parse("2027年1月1日午饭20")
            self.assertEqual(entries[0]["date"], "2027-01-01")
            self.assertEqual(b.fallback_parse("2027年1月2日午饭20"), [])

    def test_hosted_rejects_future_dates(self):
        try:
            import uagents  # noqa: F401
        except ImportError:
            self.skipTest("uagents not installed")
        import agentverse_paste as av

        for text in ("明天午饭20", "2027年1月3日午饭20", "下周一午饭20"):
            reply, entries, changed = av.handle_text([], text, TODAY)
            self.assertFalse(changed, text)
            self.assertEqual(entries, [])
            self.assertIn("未来", reply)


class Round3LostAmountTests(unittest.TestCase):
    """Round 3: a stated amount is never silently dropped or misread."""

    def rejected(self, text):
        r = parsed(text)
        self.assertEqual(r["entries"], [], text)
        self.assertTrue(r["problems"], text)

    def amounts(self, text):
        r = parsed(text)
        self.assertEqual(r["problems"], [], text)
        return [e["amount"] for e in r["entries"]]

    def test_bare_chinese_numerals_rejected_not_dropped(self):
        for text in ("晚饭十八", "晚饭五", "买伞三十", "晚饭一百", "退款二十",
                     "兼职三百到账", "晚饭廿元", "晚饭壹拾捌", "买苹果一共十二"):
            self.rejected(text)

    def test_chinese_numeral_clause_does_not_drop_silently(self):
        for text in ("午饭20，晚饭十八", "午饭20晚饭十八", "买零食12.53晚饭十八",
                     "晚饭18 奶茶十五", "退款二十，晚饭18", "午饭20、晚饭十八"):
            r = parsed(text)
            self.assertTrue(r["problems"], text)
            self.assertEqual(b.fallback_parse(text, TODAY), [], text)
            t = LedgerTalkTools()
            self.assertEqual(t.handle_message(text, TODAY)["recorded"], [], text)
            self.assertEqual(t.entries, [], text)

    def test_chinese_numerals_in_words_are_not_amounts(self):
        for text, amount in (("买零食12.53晚饭18", "12.53"), ("零食6.5", "6.5"),
                             ("星期一午饭20", "20"), ("买三明治15", "15"),
                             ("第三食堂午饭15", "15"), ("买了一点零食10", "10"),
                             ("买了两个包子5", "5"), ("两杯奶茶30", "30"),
                             ("买了两斤苹果10", "10"), ("一块儿吃饭20", "20"),
                             ("十二月一号午饭20", "20")):
            self.assertEqual(self.amounts(text)[0], amount, text)

    def test_jiao_and_mao(self):
        self.assertEqual(self.amounts("晚饭5毛"), ["0.5"])
        self.assertEqual(self.amounts("晚饭8角"), ["0.8"])
        self.assertEqual(self.amounts("晚饭2毛"), ["0.2"])
        self.rejected("晚饭两毛")

    def test_yuan_plus_jiao(self):
        for text, amount in (("晚饭18块5", "18.5"), ("晚饭18块5毛", "18.5"),
                             ("晚饭18元5角", "18.5"), ("打车15元5角", "15.5"),
                             ("午饭12块3", "12.3"), ("买水2块5", "2.5"),
                             ("晚饭18块半", "18.5"), ("晚饭半块", "0.5"),
                             ("买菜3块2毛5", "3.25"), ("晚饭18块５", "18.5")):
            self.assertEqual(self.amounts(text), [amount], text)

    def test_unit_followed_by_quantity_is_not_jiao(self):
        for text in ("晚饭18块5个包子", "买了18块5个包子", "花了20块3个人", "午饭20块 3杯奶茶"):
            self.assertEqual(self.amounts(text), ["18" if "18" in text else "20"], text)

    def test_fullwidth_digits_and_dot(self):
        self.assertEqual(self.amounts("晚饭18．5"), ["18.5"])
        self.assertEqual(self.amounts("午饭１２"), ["12"])
        self.rejected("晚饭．5")

    def test_note_keeps_original_wording(self):
        self.assertEqual(b.fallback_parse("晚饭5毛", TODAY)[0]["note"], "晚饭5毛")
        self.assertEqual(b.fallback_parse("晚饭18块5", TODAY)[0]["note"], "晚饭18块5")

    def test_enumeration_comma_splits_clauses(self):
        self.assertEqual(self.amounts("午饭20、打车15"), ["20", "15"])


class Round3LLMMergeTests(unittest.TestCase):
    """Round 3: empty/null LLM output never overwrites rule results."""

    def run_with_llm(self, text, raw):
        def fake(message, today):
            if raw is None:
                return None
            return b.normalize_llm_entries(raw, today)

        t = LedgerTalkTools()
        with mock.patch.object(agent_tools_module, "_llm_enabled", return_value=True), \
                mock.patch.object(agent_tools_module, "_llm_parse", side_effect=fake):
            return t.handle_message(text, TODAY), t

    def test_empty_llm_list_keeps_rule_entries(self):
        r, t = self.run_with_llm("昨天晚饭18", [])
        self.assertEqual(r["kind"], "record")
        self.assertEqual(brief(t.entries), [("2026-12-28", "支出", "18", "餐饮")])

    def test_failed_llm_keeps_rule_entries(self):
        r, t = self.run_with_llm("昨天晚饭18", None)
        self.assertEqual(brief(t.entries), [("2026-12-28", "支出", "18", "餐饮")])

    def test_null_fields_filled_from_rules(self):
        r, t = self.run_with_llm("昨天晚饭18", [
            {"type": "支出", "amount": 18, "category": None, "note": None, "date": None}])
        self.assertEqual(brief(t.entries), [("2026-12-28", "支出", "18", "餐饮")])
        self.assertEqual(t.entries[0]["note"], "昨天晚饭18")
        self.assertNotIn("_llm_missing", t.entries[0])

    def test_blank_strings_filled_from_rules(self):
        r, t = self.run_with_llm("昨天晚饭18", [
            {"type": "支出", "amount": 18, "category": "", "note": "  "}])
        self.assertEqual(brief(t.entries), [("2026-12-28", "支出", "18", "餐饮")])
        self.assertEqual(t.entries[0]["note"], "昨天晚饭18")

    def test_llm_values_kept_when_present(self):
        r, t = self.run_with_llm("昨天晚饭18", [
            {"type": "支出", "amount": 18, "category": "餐饮", "note": "晚饭", "date": "2026-12-28"}])
        self.assertEqual(t.entries[0]["note"], "晚饭")

    def test_llm_dropping_an_entry_keeps_rules(self):
        r, t = self.run_with_llm("午饭20，打车15", [
            {"type": "支出", "amount": 20, "category": "餐饮", "note": "午饭"}])
        self.assertEqual([e["amount"] for e in t.entries], ["20", "15"])

    def test_missing_category_matched_by_amount(self):
        r, t = self.run_with_llm("午饭20，打车15", [
            {"type": "支出", "amount": 15, "category": None},
            {"type": "支出", "amount": 20, "note": "午饭"}])
        by_amount = {e["amount"]: e for e in t.entries}
        self.assertEqual(by_amount["15"]["category"], "交通")
        self.assertEqual(by_amount["20"]["category"], "餐饮")
        self.assertEqual(by_amount["15"]["note"], "打车15")

    def test_llm_discarded_when_rules_find_nothing(self):
        merged = b.merge_llm_with_rules(
            b.normalize_llm_entries([{"type": "支出", "amount": 7, "category": "其他", "note": "x"}], TODAY), [])
        self.assertEqual(merged, [])

    def test_cli_empty_llm_keeps_rules(self):
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "l.md"
            with mock.patch.dict(os.environ, {"LLM_API_KEY": "k"}), \
                    mock.patch.object(b, "parse_transactions", return_value=[]):
                b.process_input("昨天晚饭18", ledger, TODAY)
            rows = b.read_entries(ledger)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["date"], dt.date(2026, 12, 28))




class Round4Tests(unittest.TestCase):
    def amount(self, text):
        r = parsed(text)
        self.assertEqual(r['problems'], [], text)
        self.assertEqual(len(r['entries']), 1, (text, r))
        return r['entries'][0]['amount']

    def test_jiao_and_fen_any_magnitude(self):
        cases = {
            '晚饭15毛': '1.5', '晚饭15角': '1.5', '晚饭100毛': '10',
            '晚饭5分': '0.05', '晚饭25分': '0.25', '晚饭150分': '1.5',
            '晚饭1.5毛': '0.15', '晚饭5毛5分': '0.55', '晚饭15毛5分': '1.55',
        }
        for text, expected in cases.items():
            self.assertEqual(self.amount(text), expected, text)

    def test_combined_units(self):
        cases = {
            '买菜3块2毛5分': '3.25', '买菜3元2角5分': '3.25',
            '买菜3块5分': '3.05', '买菜3元零5分': '3.05',
            '买菜3块钱2毛': '3.2', '买菜3块15毛': '4.5',
            '买菜3块2毛55分': '3.75', '买菜3块2毛5': '3.25',
        }
        for text, expected in cases.items():
            self.assertEqual(self.amount(text), expected, text)

    def test_units_in_income_refund_and_aa(self):
        self.assertEqual(self.amount('退款15毛'), '1.5')
        self.assertEqual(self.amount('收入5分'), '0.05')
        self.assertEqual(self.amount('和室友AA晚饭60，我付了15毛'), '1.5')
        self.assertEqual(self.amount('和室友AA晚饭60，我付了5分'), '0.05')
        self.assertEqual(self.amount('AA晚饭60，我付了3块2毛5分'), '3.25')

    def test_time_and_duration_are_not_money(self):
        self.assertEqual(self.amount('晚饭12点30分20元'), '20')
        self.assertEqual(self.amount('晚饭18点吃了20元'), '20')
        self.assertEqual(self.amount('打车30分钟20元'), '20')
        self.assertEqual(self.amount('晚饭19点20元'), '20')
        self.assertEqual(self.amount('晚饭19点5毛'), '0.5')

    def test_units_zero_negative_and_precision(self):
        for text in ('买菜0毛', '买菜0分', '打车-5分', '打车-15毛', '买菜5.5分'):
            self.assertTrue(parsed(text)['problems'], text)
            self.assertEqual(b.fallback_parse(text, TODAY), [], text)

    def test_future_chinese_dates_rejected(self):
        for text in ('十二月三十一日晚饭20', '十二月三十一号晚饭20',
                     '二〇二七年一月三日晚饭20', '2027年一月三日晚饭20',
                     '十二月31日晚饭20', '12月三十一号晚饭20'):
            r = parsed(text)
            self.assertEqual(r['entries'], [], text)
            self.assertTrue(any('未来' in p for p in r['problems']), (text, r))
            t = LedgerTalkTools()
            self.assertFalse(t.handle_message(text, TODAY)['ok'], text)
            self.assertEqual(t.entries, [], text)

    def test_past_and_today_chinese_dates(self):
        cases = {
            '一月三日晚饭20': '2026-01-03',
            '十二月一日晚饭20': '2026-12-01',
            '十二月二十九日晚饭20': '2026-12-29',
            '十二月廿一日晚饭20': '2026-12-21',
            '二〇二六年十二月一日晚饭20': '2026-12-01',
        }
        for text, expected in cases.items():
            r = parsed(text)
            self.assertEqual(r['problems'], [], text)
            self.assertEqual([(e['date'], e['amount']) for e in r['entries']], [(expected, '20')], text)
            self.assertEqual(r['entries'][0]['note'], text)

    def test_chinese_date_inheritance_and_cross_year(self):
        r = parsed('十二月一日，午饭20，打车5')
        self.assertEqual([e['date'] for e in r['entries']], ['2026-12-01', '2026-12-01'])
        entries = b.fallback_parse('十二月三十一日晚饭18', dt.date(2027, 1, 1))
        self.assertEqual(entries[0]['date'], '2026-12-31')

    def test_invalid_chinese_date(self):
        for text in ('二月三十日晚饭20', '十三月一日晚饭20', '十二月三三号晚饭20'):
            r = parsed(text)
            self.assertTrue(r['problems'], text)
            self.assertEqual(r['entries'], [], text)

    def test_chinese_date_uses_shanghai(self):
        fixed = dt.datetime(2026, 12, 31, 17, 30, tzinfo=dt.timezone.utc)

        class FakeDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

        with mock.patch.object(b.dt, 'datetime', FakeDateTime):
            self.assertEqual(b.fallback_parse('二〇二七年一月一日午饭20')[0]['date'], '2027-01-01')
            self.assertTrue(b.parse_message('一月二日午饭20')['problems'])

    def test_chinese_amount_followed_by_other_words(self):
        for text in ('奶茶十五一杯', '奶茶十五两杯', '十五奶茶', '打车二十去学校',
                     '花了二十买伞', '奶茶十五左右', '奶茶一'):
            t = LedgerTalkTools()
            r = t.handle_message(text, TODAY)
            self.assertFalse(r['ok'], (text, r))
            self.assertIn('阿拉伯数字', r['reply'], text)
            self.assertEqual(t.entries, [], text)

    def test_mixed_message_records_nothing(self):
        for text in ('午饭20，奶茶十五一杯', '退款20，买了零食十五',
                     '收入500和奖金2', '退款20和退款10', '工资3000晚饭20',
                     '收入500 支出20', '早饭没花钱但也买了奶茶15',
                     '晚饭十八还剩多少', '晚饭19点20'):
            t = LedgerTalkTools()
            r = t.handle_message(text, TODAY)
            self.assertFalse(r['ok'], (text, r))
            self.assertEqual(t.entries, [], text)

    def test_compound_words_do_not_hide_amounts(self):
        for text, expected in (('午饭20 支付', '20'), ('打车20 人民币', '20'),
                               ('买伞30 支付宝', '30'), ('买2支笔10', '10')):
            self.assertEqual([e['amount'] for e in b.fallback_parse(text, TODAY)], [expected], text)

    def test_non_amount_chinese_numerals_still_work(self):
        for text in ('星期一午饭20', '买三明治15', '买了二十三个苹果30',
                     '晚上十二点吃饭20', '第三食堂午饭15', '买了一点零食10'):
            r = parsed(text)
            self.assertEqual(r['problems'], [], text)
            self.assertEqual(len(r['entries']), 1, text)
        for text in ('还剩多少', '星期一花了多少', '今天没花钱', '昨天'):
            self.assertEqual(parsed(text)['problems'], [], text)

    def test_hosted_parser_matches(self):
        try:
            import uagents
        except ImportError:
            self.skipTest('uagents not installed')
        import agentverse_paste as av

        for text, expected in (('晚饭15毛', '1.5'), ('晚饭5分', '0.05'),
                               ('买菜3块2毛5分', '3.25'), ('一月三日晚饭20', '20')):
            _, entries, changed = av.handle_text([], text, TODAY)
            self.assertTrue(changed, text)
            self.assertEqual(entries[0]['amount'], expected, text)
        for text in ('十二月三十一日晚饭20', '奶茶十五一杯', '午饭20，奶茶十五一杯'):
            reply, entries, changed = av.handle_text([], text, TODAY)
            self.assertFalse(changed, text)
            self.assertEqual(entries, [], text)
            self.assertTrue(reply, text)

        def region(path):
            text = (HERE / path).read_text(encoding='utf-8')
            return text[text.index('LEDGER_HEADER = ('):text.index('def parse_transactions')]
        self.assertEqual(region('bookkeeping.py'), region('agentverse_paste.py'))

    def test_periods_anchor_to_first_allowance_and_carry_over(self):
        t = LedgerTalkTools()
        t.handle_message('生活费1000到了', '2026-01-31')
        t.handle_message('生活费200到了', '2026-02-10')
        t.handle_message('晚饭100', '2026-02-27')
        s = t.get_summary('2026-02-27')['summary']
        self.assertEqual(s['period_start'], '2026-01-31')
        self.assertEqual(s['period_end_exclusive'], '2026-02-28')
        self.assertEqual(s['balance'], 1100.0)
        s = t.get_summary('2026-02-28')['summary']
        self.assertEqual(s['period_start'], '2026-02-28')
        self.assertEqual(s['period_end_exclusive'], '2026-03-31')
        self.assertEqual(s['carried_over'], 1100.0)

    def test_retention_of_processed_ids(self):
        store = LedgerStore(':memory:')
        t = LedgerTalkTools(store=store, owner='alice')
        t.handle_message('晚饭18', TODAY, msg_id='old')
        store._conn.execute('UPDATE processed SET created = created - ?', (8 * 24 * 3600,))
        store._conn.commit()
        t.handle_message('午饭10', TODAY, msg_id='new')
        self.assertIsNotNone(store.previous_reply('alice', 'old'))
        t.handle_message('还剩多少', TODAY, msg_id='query')
        self.assertIsNone(store.previous_reply('alice', 'old'))
        self.assertEqual(len(store.load_entries('alice')), 2)
        store.close()

    def test_additional_silent_drop_audit(self):
        for text in ("奶茶十五支出", "奶茶十五支付", "奶茶十五人民币",
                     "今天没花钱午饭20", "早饭没花钱奶茶15",
                     "午饭20，奶茶十五支出"):
            t = LedgerTalkTools()
            r = t.handle_message(text, TODAY)
            self.assertFalse(r["ok"], (text, r))
            self.assertEqual(t.entries, [], text)
        self.assertEqual(self.amount("零花钱200"), "200")
        self.assertEqual(self.amount("买一送一奶茶10"), "10")


class Round5Tests(unittest.TestCase):
    TIMES = (
        "19点5分", "晚上7点半", "8点", "19:30", "19：30", "19:30:15",
        "3小时", "20分钟", "半小时", "两点十分", "1小时20分",
        "一个半小时", "30秒", "9点一刻", "8 点 5 分",
    )

    def test_next_week_dates_with_whitespace(self):
        for prefix in ("下", "次", "下下", "下次"):
            for week in ("周", "星期", "礼拜", "週"):
                for space in ("", " ", "\u3000", "\u00a0", "\t"):
                    text = space.join(prefix + week + "一") + "晚饭20"
                    t = LedgerTalkTools()
                    r = t.handle_message(text, TODAY)
                    self.assertFalse(r["ok"], (text, r))
                    self.assertIn("未来", r["reply"], text)
                    self.assertEqual(t.entries, [], text)

    def test_current_week_future_days_rejected(self):
        for prefix in ("本", "这", "这个"):
            for week in ("周", "星期", "礼拜"):
                for day in ("三", "四", "五", "六", "日", "天"):
                    for text in (prefix + week + day + "晚饭20",
                                 "\u3000".join(prefix + week + day) + "晚饭20"):
                        r = parsed(text)
                        self.assertEqual(r["entries"], [], text)
                        self.assertIn(b.FUTURE_DATE_MESSAGE, r["problems"], text)

    def test_past_and_current_weekdays_resolve(self):
        cases = {
            "本周一晚饭20": "2026-12-28",
            "这 星 期 一晚饭20": "2026-12-28",
            "本周二晚饭20": "2026-12-29",
            "上周一晚饭20": "2026-12-21",
            "上周日晚饭20": "2026-12-27",
        }
        for text, expected in cases.items():
            r = parsed(text)
            self.assertEqual(r["problems"], [], text)
            self.assertEqual([(e["date"], e["amount"]) for e in r["entries"]],
                             [(expected, "20")], text)
            self.assertEqual(r["entries"][0]["note"], text)
        r = parsed("本周一，午饭20，打车5")
        self.assertEqual([e["date"] for e in r["entries"]], ["2026-12-28"] * 2)

    def test_weekday_uses_shanghai_and_crosses_year(self):
        fixed = dt.datetime(2027, 1, 2, 17, 30, tzinfo=dt.timezone.utc)
        # January 3, 2027 in Shanghai is a Sunday.

        class FakeDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

        with mock.patch.object(b.dt, "datetime", FakeDateTime):
            self.assertEqual(b.fallback_parse("本周日午饭20")[0]["date"], "2027-01-03")
            self.assertEqual(b.fallback_parse("本周一午饭20")[0]["date"], "2026-12-28")
            self.assertTrue(b.parse_message("次周一午饭20")["problems"])

    def test_future_weekday_in_other_clause_records_nothing(self):
        for text in ("午饭20，次周一晚饭30", "午饭20，下　周一还剩多少",
                     "和室友AA晚饭60，次周一我付了30",
                     "昨天晚饭20，本周三", "2026-12-28，这周五晚饭20"):
            t = LedgerTalkTools()
            r = t.handle_message(text, TODAY)
            self.assertFalse(r["ok"], (text, r))
            self.assertEqual(t.entries, [], text)

    def test_times_are_not_amounts(self):
        for time_text in self.TIMES:
            for text in ("晚饭" + time_text + " 25元", time_text + "晚饭25",
                         "晚饭25元 " + time_text):
                r = parsed(text)
                self.assertEqual(r["problems"], [], text)
                self.assertEqual([e["amount"] for e in r["entries"]], ["25"], text)

    def test_ambiguous_number_after_hour_prompts(self):
        t = LedgerTalkTools()
        r = t.handle_message("晚饭8点 25", TODAY)
        self.assertFalse(r["ok"], r)
        self.assertEqual(t.entries, [])
        self.assertIn("金额", r["reply"])
        # The reviewer's example is unambiguous and records the amount.
        r = parsed("晚饭19点5分 25")
        self.assertEqual([e["amount"] for e in r["entries"]], ["25"])

    def test_time_without_amount_prompts(self):
        for time_text in self.TIMES:
            for text in ("晚饭" + time_text, "午饭20，晚饭" + time_text):
                t = LedgerTalkTools()
                r = t.handle_message(text, TODAY)
                self.assertFalse(r["ok"], (text, r))
                self.assertIn("金额", r["reply"], text)
                self.assertEqual(t.entries, [], text)
        t = LedgerTalkTools()
        r = t.handle_message("和室友AA晚饭60，我付了8点", TODAY)
        self.assertFalse(r["ok"], r)
        self.assertEqual(t.entries, [])

    def test_money_units_with_and_without_time(self):
        cases = {
            "晚饭15毛": "1.5",
            "晚饭5分": "0.05",
            "买菜3块2毛5分": "3.25",
            "晚饭19点5分 15毛": "1.5",
            "晚饭19点5分 5分": "0.05",
            "晚饭8点5毛": "0.5",
            "晚饭19点20元": "20",
            "打车20分钟 3块2毛5分": "3.25",
            "打车20分钟 5分": "0.05",
            "和室友AA晚饭60，我付了15毛": "1.5",
        }
        for text, expected in cases.items():
            r = parsed(text)
            self.assertEqual(r["problems"], [], text)
            self.assertEqual([e["amount"] for e in r["entries"]], [expected], text)

    def test_standalone_time_and_queries(self):
        r = parsed("午饭20，晚上7点半")
        self.assertEqual(r["problems"], [])
        self.assertEqual([e["amount"] for e in r["entries"]], ["20"])
        t = LedgerTalkTools()
        self.assertTrue(t.handle_message("本周还剩多少", TODAY)["ok"])
        t = LedgerTalkTools()
        r = t.handle_message("19点5分", TODAY)
        self.assertEqual(t.entries, [])
        self.assertTrue(r["reply"])

    def test_hosted_environment_reads(self):
        import ast
        tree = ast.parse((HERE / "agentverse_paste.py").read_text(encoding="utf-8"))
        reads = {}
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for node in ast.walk(fn):
                    if isinstance(node, ast.Call):
                        name = ast.unparse(node.func)
                        if name in ("os.getenv", "os.environ.get"):
                            reads.setdefault(fn.name, set()).add(ast.literal_eval(node.args[0]))
        self.assertEqual(reads, {
            "llm_parse": {"LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"},
            "parse_transactions": {"LLM_API_KEY"},
        })
        handlers = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and n.name in ("handle_text", "handle_message")]
        self.assertEqual(len(handlers), 2)
        for fn in handlers:
            called = {ast.unparse(n.func) for n in ast.walk(fn) if isinstance(n, ast.Call)}
            self.assertFalse(called & {"llm_parse", "parse_transactions"})

    def test_hosted_parser_round5(self):
        try:
            import uagents  # noqa: F401
        except ImportError:
            self.skipTest("uagents not installed")
        import agentverse_paste as av

        for text in ("次 周 一晚饭20", "下\u3000周一晚饭20", "本星期三晚饭20",
                     "晚饭19点5分", "午饭20，晚饭20分钟"):
            reply, entries, changed = av.handle_text([], text, TODAY)
            self.assertFalse(changed, text)
            self.assertEqual(entries, [], text)
            self.assertTrue(reply, text)
        for time_text in self.TIMES:
            text = "晚饭" + time_text + " 25元"
            _, entries, changed = av.handle_text([], text, TODAY)
            self.assertTrue(changed, text)
            self.assertEqual(entries[0]["amount"], "25", text)


class Round6Tests(unittest.TestCase):
    def test_invisible_characters_removed_before_parsing(self):
        for invisible in ("\u200b", "\u200c", "\u200d", "\u2060", "\ufeff", "\u00ad"):
            for text in (
                "下" + invisible + "周一晚饭20",
                "十二月" + invisible + "三十一日晚饭20",
                "明" + invisible + "天晚饭20",
                "周" + invisible + "三晚饭20",
                "2026-12-" + invisible + "31晚饭20",
            ):
                r = parsed(text)
                self.assertEqual(r["entries"], [], repr(text))
                self.assertIn(b.FUTURE_DATE_MESSAGE, r["problems"], repr(text))
            r = parsed("晚饭1" + invisible + "5" + invisible + "毛")
            self.assertEqual(r["problems"], [])
            self.assertEqual([e["amount"] for e in r["entries"]], ["1.5"])

    def test_date_split_across_lines(self):
        for newline in ("\n", "\r", "\r\n", "\u2028", "\u2029", "\u0085"):
            for text in (
                "下" + newline + "周一晚饭20",
                "次周" + newline + "一晚饭20",
                "十二月" + newline + "三十一日晚饭20",
                "12月" + newline + "31日晚饭20",
                "2026-12-" + newline + "31晚饭20",
                "明" + newline + "天晚饭20",
                "星" + newline + "期五晚饭20",
            ):
                t = LedgerTalkTools()
                r = t.handle_message(text, TODAY)
                self.assertFalse(r["ok"], (repr(text), r))
                self.assertIn("未来", r["reply"], repr(text))
                self.assertEqual(t.entries, [], repr(text))
            r = parsed("一月" + newline + "三日晚饭20")
            self.assertEqual(r["problems"], [])
            self.assertEqual([(e["date"], e["amount"]) for e in r["entries"]],
                             [("2026-01-03", "20")])

    def test_horizontal_whitespace_normalized(self):
        for space in (" ", "\t", "\u3000", "\u00a0", "\u2003", "\u202f"):
            text = "十二月" + space + "三十一日晚饭20"
            self.assertIn(b.FUTURE_DATE_MESSAGE, parsed(text)["problems"], repr(text))
            r = parsed("午饭20" + space + "晚饭30")
            self.assertEqual(r["problems"], [])
            self.assertEqual([e["amount"] for e in r["entries"]], ["20", "30"])

    def test_newlines_between_entries_remain_separators(self):
        for newline in ("\n", "\r", "\r\n", "\u2028"):
            text = "周一午饭20" + newline + "周二晚饭30" + newline + "3月1日奶茶15"
            r = parsed(text)
            self.assertEqual(r["problems"], [], repr(text))
            self.assertEqual(
                [(e["date"], e["amount"]) for e in r["entries"]],
                [("2026-12-28", "20"), ("2026-12-29", "30"), ("2026-03-01", "15")],
            )
            r = parsed("午饭12" + newline + "月1日晚饭20")
            self.assertTrue(r["problems"])
            self.assertEqual(b.fallback_parse("午饭12" + newline + "月1日晚饭20", TODAY), [])

    def test_bare_weekdays_use_current_week(self):
        # 2026-12-29 is a Tuesday; weeks start on Monday.
        for week in ("周", "週", "星期", "礼拜", "禮拜"):
            for index, day in enumerate("一二三四五六日天"):
                text = week + day + "晚饭20"
                r = parsed(text)
                day_index = 6 if day == "天" else index
                if day_index <= 1:
                    self.assertEqual(r["problems"], [], text)
                    expected = (dt.date(2026, 12, 28) + dt.timedelta(days=day_index)).isoformat()
                    self.assertEqual([(e["date"], e["amount"]) for e in r["entries"]],
                                     [(expected, "20")], text)
                else:
                    self.assertEqual(r["entries"], [], text)
                    self.assertIn(b.FUTURE_DATE_MESSAGE, r["problems"], text)

    def test_bare_weekday_inheritance_and_shanghai(self):
        r = parsed("周一，午饭20，打车5")
        self.assertEqual([e["date"] for e in r["entries"]], ["2026-12-28"] * 2)

        fixed = dt.datetime(2027, 1, 3, 17, 30, tzinfo=dt.timezone.utc)
        # January 4, 2027, 01:30 in Shanghai, a Monday.

        class FakeDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

        with mock.patch.object(b.dt, "datetime", FakeDateTime):
            self.assertEqual(b.fallback_parse("周一午饭20")[0]["date"], "2027-01-04")
            self.assertTrue(b.parse_message("周日午饭20")["problems"])

    def test_weekday_like_words_are_not_dates(self):
        for text in ("每周三午饭20", "每逢星期五午饭20", "一周三天晚饭20",
                     "打印周报晚饭20", "买了两个星期的会员30"):
            r = parsed(text)
            self.assertEqual(r["problems"], [], text)
            self.assertEqual([(e["date"], e["amount"]) for e in r["entries"]],
                             [("2026-12-29", "20" if "30" not in text else "30")], text)

    def test_hosted_round6(self):
        try:
            import uagents  # noqa: F401
        except ImportError:
            self.skipTest("uagents not installed")
        import agentverse_paste as av

        for text in ("下\n周一晚饭20", "下\u200b周一晚饭20",
                     "十二月\u200d三十一日晚饭20", "星期三晚饭20"):
            reply, entries, changed = av.handle_text([], text, TODAY)
            self.assertFalse(changed, repr(text))
            self.assertEqual(entries, [], repr(text))
            self.assertIn("未来", reply, repr(text))
        _, entries, changed = av.handle_text([], "周一午饭20\n周二晚饭30", TODAY)
        self.assertTrue(changed)
        self.assertEqual([(e["date"], e["amount"]) for e in entries],
                         [("2026-12-28", "20"), ("2026-12-29", "30")])



class Round7Tests(unittest.TestCase):
    def test_weekend_before_saturday_rejected(self):
        # 2026-12-28 through 2027-01-03 is one Monday-start week.
        for offset in range(5):
            today = dt.date(2026, 12, 28) + dt.timedelta(days=offset)
            for word in ("周末", "週末", "星期末", "礼拜末", "禮拜末", "本周末",
                         "这个周末", "这周末", "这 个 周 末", "下周末", "次周末", "周\n末"):
                text = word + "晚饭20"
                t = LedgerTalkTools()
                r = t.handle_message(text, today)
                self.assertFalse(r["ok"], (text, today, r))
                self.assertIn("未来", r["reply"], (text, today, r))
                self.assertEqual(t.entries, [], text)

    def test_weekend_on_saturday_and_sunday(self):
        for today in (dt.date(2027, 1, 2), dt.date(2027, 1, 3)):
            for word in ("周末", "星期末", "礼拜末", "本周末", "这周末", "这个周末"):
                r = parsed(word + "晚饭20", today)
                self.assertEqual(r["problems"], [], word)
                self.assertEqual([(e["date"], e["amount"]) for e in r["entries"]],
                                 [("2027-01-02", "20")], word)
            for word in ("下周末", "次周末"):
                self.assertIn(b.FUTURE_DATE_MESSAGE, parsed(word + "晚饭20", today)["problems"])
        r = parsed("周末，午饭20，打车5", dt.date(2027, 1, 3))
        self.assertEqual([e["date"] for e in r["entries"]], ["2027-01-02"] * 2)

    def test_weekend_non_date_uses(self):
        for text in ("每周末晚饭20", "每个周末晚饭20", "每逢周末晚饭20"):
            r = parsed(text)
            self.assertEqual(r["problems"], [], text)
            self.assertEqual([e["date"] for e in r["entries"]], ["2026-12-29"], text)
        for text in ("周末愉快", "周末快乐"):
            r = parsed(text)
            self.assertEqual(r["entries"], [])
            self.assertEqual(r["problems"], [])
            r = parsed("午饭20，" + text)
            self.assertEqual(r["problems"], [])
            self.assertEqual([(e["date"], e["amount"]) for e in r["entries"]],
                             [("2026-12-29", "20")])
        r = parsed("买周末版报纸5")
        self.assertEqual(r["problems"], [])
        self.assertEqual([(e["date"], e["amount"]) for e in r["entries"]],
                         [("2026-12-29", "5")])

    def test_all_unicode_format_characters_removed(self):
        import unicodedata
        chars = [chr(c) for c in range(sys.maxunicode + 1)
                 if unicodedata.category(chr(c)) == "Cf"]
        self.assertIn("\u202e", chars)
        for ch in chars:
            self.assertEqual(b._normalize_input("下" + ch + "周一"), "下周一", hex(ord(ch)))
        for ch in ("\u200e", "\u200f", "\u202a", "\u202e", "\u2066", "\u2069", "\u061c", "\U000e0020"):
            r = parsed("下" + ch + "周末晚饭20")
            self.assertIn(b.FUTURE_DATE_MESSAGE, r["problems"], hex(ord(ch)))
            r = parsed("午饭1" + ch + "5毛\r\n晚饭30")
            self.assertEqual(r["problems"], [])
            self.assertEqual([e["amount"] for e in r["entries"]], ["1.5", "30"])

    def test_hosted_round7(self):
        try:
            import uagents  # noqa: F401
        except ImportError:
            self.skipTest("uagents not installed")
        import agentverse_paste as av

        for text in ("周末晚饭20", "次周末晚饭20", "下\u200f周一晚饭20"):
            reply, entries, changed = av.handle_text([], text, TODAY)
            self.assertFalse(changed, repr(text))
            self.assertEqual(entries, [])
            self.assertIn("未来", reply)
        _, entries, changed = av.handle_text([], "周末晚饭20", dt.date(2027, 1, 3))
        self.assertTrue(changed)
        self.assertEqual(entries[0]["date"], "2027-01-02")



class Round8Tests(unittest.TestCase):
    INVENTED = [{"date": "2026-12-29", "type": "支出", "amount": 30,
                 "category": "餐饮", "note": "晚饭"}]

    def test_no_rule_entries_discards_llm_result(self):
        for text in ("今天没花钱", "你好", "晚饭", "晚饭十九点"):
            t = LedgerTalkTools(store=LedgerStore(":memory:"), owner="alice")
            llm = b.normalize_llm_entries(self.INVENTED, TODAY)
            with mock.patch.object(agent_tools_module, "_llm_enabled", return_value=True), \
                    mock.patch.object(agent_tools_module, "_llm_parse", return_value=llm):
                r = t.handle_message(text, TODAY)
            self.assertEqual(t.entries, [], text)
            self.assertEqual(t.store.load_entries("alice"), [], text)
            self.assertEqual(r.get("recorded", []), [], text)
            self.assertTrue(r["reply"], text)
            t.store.close()
        self.assertEqual(
            b.merge_llm_with_rules(b.normalize_llm_entries(self.INVENTED, TODAY), []), [])

    def test_no_rule_entries_gives_usual_prompt(self):
        for text in ("今天没花钱", "你好", "晚饭"):
            t = LedgerTalkTools()
            llm = b.normalize_llm_entries(self.INVENTED, TODAY)
            with mock.patch.object(agent_tools_module, "_llm_enabled", return_value=True), \
                    mock.patch.object(agent_tools_module, "_llm_parse", return_value=llm) as call:
                r = t.handle_message(text, TODAY)
            self.assertEqual(r["kind"], "noop", text)
            self.assertEqual(r["reply"], "没识别到金额，未记账。试试「晚饭18」这样的说法。", text)
            call.assert_not_called()
            self.assertEqual(t.entries, [])

    def test_rule_entries_still_use_llm(self):
        t = LedgerTalkTools()
        llm = b.normalize_llm_entries(
            [{"date": "2026-12-29", "type": "支出", "amount": 18,
              "category": "餐饮", "note": "晚饭"}], TODAY)
        with mock.patch.object(agent_tools_module, "_llm_enabled", return_value=True), \
                mock.patch.object(agent_tools_module, "_llm_parse", return_value=llm) as call:
            r = t.handle_message("晚饭18", TODAY)
        call.assert_called_once()
        self.assertEqual(r["kind"], "record")
        self.assertEqual([(e["amount"], e["note"]) for e in t.entries], [("18", "晚饭")])

    def test_standalone_llm_helpers_discard_when_rules_empty(self):
        import nebius_llm
        llm = b.normalize_llm_entries(self.INVENTED, TODAY)
        with mock.patch.dict(os.environ, {"LLM_API_KEY": "test", "NEBIUS_API_KEY": "test"}), \
                mock.patch.object(b, "llm_parse", return_value=llm) as generic, \
                mock.patch.object(nebius_llm, "nebius_parse", return_value=llm) as nebius:
            self.assertEqual(b.parse_transactions("今天没花钱", TODAY), [])
            self.assertEqual(nebius_llm.parse_with_fallback("今天没花钱", TODAY), [])
            generic.assert_not_called()
            nebius.assert_not_called()
            self.assertEqual(len(b.parse_transactions("晚饭30", TODAY)), 1)
            self.assertEqual(len(nebius_llm.parse_with_fallback("晚饭30", TODAY)), 1)
            with tempfile.TemporaryDirectory() as td:
                ledger = Path(td) / "ledger.md"
                import contextlib, io
                with contextlib.redirect_stdout(io.StringIO()):
                    b.process_input("今天没花钱", ledger, TODAY)
                self.assertFalse(ledger.exists() and b.read_entries(ledger))

    def test_variation_selectors_and_grapheme_joiner_removed(self):
        chars = ([chr(c) for c in range(0xFE00, 0xFE10)]
                 + [chr(c) for c in range(0xE0100, 0xE01F0)]
                 + ["\u034f"])
        for ch in chars:
            self.assertEqual(b._normalize_input("下" + ch + "周一"), "下周一", hex(ord(ch)))
        for ch in ("\ufe00", "\ufe0f", "\U000e0100", "\U000e01ef", "\u034f", "\u200b"):
            text = "十二月" + ch + "三十一日晚饭20"
            self.assertIn(b.FUTURE_DATE_MESSAGE, parsed(text)["problems"], hex(ord(ch)))
            r = parsed("晚饭1" + ch + "5" + ch + "毛\n午饭20")
            self.assertEqual(r["problems"], [])
            self.assertEqual([e["amount"] for e in r["entries"]], ["1.5", "20"])
        # Ordinary combining marks and other code points are preserved.
        self.assertEqual(b._normalize_input("cafe\u0301"), "cafe\u0301")
        self.assertEqual(b._normalize_input("a\ufe10b"), "a\ufe10b")

    def test_hosted_round8(self):
        try:
            import uagents  # noqa: F401
        except ImportError:
            self.skipTest("uagents not installed")
        import agentverse_paste as av

        llm = av.normalize_llm_entries(self.INVENTED, TODAY)
        self.assertEqual(av.merge_llm_with_rules(llm, []), [])
        with mock.patch.dict(os.environ, {"LLM_API_KEY": "test"}), \
                mock.patch.object(av, "llm_parse", return_value=llm) as call:
            self.assertEqual(av.parse_transactions("今天没花钱", TODAY), [])
            call.assert_not_called()
        reply, entries, changed = av.handle_text([], "下\ufe0f周\u034f一晚饭20", TODAY)
        self.assertFalse(changed)
        self.assertIn("未来", reply)
        _, entries, changed = av.handle_text([], "晚饭15\U000e0100毛", TODAY)
        self.assertTrue(changed)
        self.assertEqual(entries[0]["amount"], "1.5")



class Round9Tests(unittest.TestCase):
    def llm(self, items):
        data = []
        for item in items:
            base = {"date": "2026-12-29", "type": "支出", "amount": 20,
                    "category": "餐饮", "note": "LLM"}
            base.update(item)
            data.append(base)
        return b.normalize_llm_entries(data, TODAY)

    def test_extra_llm_entries_are_not_recorded(self):
        llm = self.llm([
            {"amount": 99, "note": "invented"},
            {"amount": 20, "category": "生活", "note": "食堂午饭"},
            {"amount": 20, "note": "duplicate"},
        ])
        t = LedgerTalkTools(store=LedgerStore(":memory:"), owner="alice")
        with mock.patch.object(agent_tools_module, "_llm_enabled", return_value=True), \
                mock.patch.object(agent_tools_module, "_llm_parse", return_value=llm):
            r = t.handle_message("午饭20", TODAY)
        self.assertTrue(r["ok"], r)
        stored = t.store.load_entries("alice")
        self.assertEqual([(e["type"], e["amount"], e["category"], e["note"]) for e in stored],
                         [("支出", "20", "餐饮", "食堂午饭")])
        t.store.close()

    def test_llm_cannot_change_amount_or_type(self):
        rules = b.fallback_parse("午饭20，打车15", TODAY)
        llm = self.llm([
            {"amount": 15, "type": "收入", "category": "交通", "note": "地铁"},
            {"amount": 21, "category": "其他", "note": "changed amount"},
        ])
        merged = b.merge_llm_with_rules(llm, rules)
        self.assertEqual([(e["type"], e["amount"]) for e in merged],
                         [("支出", "20"), ("支出", "15")])
        self.assertEqual(merged[0], rules[0])
        self.assertEqual(merged[1]["note"], "地铁")

    def test_matching_by_amount_preserves_rule_order(self):
        rules = b.fallback_parse("午饭20，打车15", TODAY)
        llm = self.llm([
            {"amount": 15, "category": "交通", "note": "打车", "date": "2026-12-28"},
            {"amount": 50},
            {"amount": "20.00", "category": "餐饮", "note": "午饭"},
        ])
        merged = b.merge_llm_with_rules(llm, rules)
        self.assertEqual([(e["amount"], e["note"], e["date"]) for e in merged],
                         [("20", "午饭", "2026-12-29"), ("15", "打车", "2026-12-29")])

    def test_duplicate_amounts_prefer_same_type(self):
        rules = b.fallback_parse("午饭20，退款20", TODAY)
        self.assertEqual([e["type"] for e in rules], ["支出", "退款"])
        llm = self.llm([
            {"type": "退款", "amount": 20, "note": "退款说明"},
            {"type": "支出", "amount": 20, "note": "午饭说明"},
        ])
        merged = b.merge_llm_with_rules(llm, rules)
        self.assertEqual([e["note"] for e in merged], ["午饭说明", "退款说明"])

    def test_cli_and_helpers_discard_extra_entries(self):
        import contextlib
        import io
        import nebius_llm

        llm = self.llm([{"amount": 20, "note": "午饭"}, {"amount": 88}])
        with mock.patch.dict(os.environ, {"LLM_API_KEY": "test", "NEBIUS_API_KEY": "test"}), \
                mock.patch.object(b, "llm_parse", return_value=llm), \
                mock.patch.object(nebius_llm, "nebius_parse", return_value=llm):
            self.assertEqual([e["amount"] for e in b.parse_transactions("午饭20", TODAY)], ["20"])
            self.assertEqual([e["amount"] for e in nebius_llm.parse_with_fallback("午饭20", TODAY)], ["20"])
            with tempfile.TemporaryDirectory() as td:
                ledger = Path(td) / "ledger.md"
                with contextlib.redirect_stdout(io.StringIO()):
                    b.process_input("午饭20", ledger, TODAY)
                rows = b.read_entries(ledger)
                self.assertEqual([e["amount"] for e in rows], [Decimal("20")])

    def test_hosted_discards_extra_llm_entries(self):
        try:
            import uagents  # noqa: F401
        except ImportError:
            self.skipTest("uagents not installed")
        import agentverse_paste as av

        llm = self.llm([{"amount": 20, "note": "午饭"}, {"amount": 88}])
        merged = av.merge_llm_with_rules(llm, av.fallback_parse("午饭20", TODAY))
        self.assertEqual([(e["amount"], e["note"]) for e in merged], [("20", "午饭")])
        with mock.patch.dict(os.environ, {"LLM_API_KEY": "test"}), \
                mock.patch.object(av, "llm_parse", return_value=llm):
            self.assertEqual(av.parse_transactions("午饭20", TODAY), merged)



class Round10LLMMergeHardeningTests(unittest.TestCase):
    """Round 10: lock rule date/category and fix same-amount alignment/preemption."""

    def llm(self, items):
        data = []
        for item in items:
            base = {"date": "2026-12-29", "type": "支出", "amount": 20,
                    "category": "餐饮", "note": "LLM"}
            base.update(item)
            data.append(base)
        return b.normalize_llm_entries(data, TODAY)

    def test_llm_cannot_alter_rule_date_or_specific_category(self):
        rules = b.fallback_parse("昨天晚饭18", TODAY)
        self.assertEqual([(e["date"], e["category"]) for e in rules], [("2026-12-28", "餐饮")])
        llm = self.llm([
            {"amount": 18, "date": "2026-12-29", "category": "生活", "note": "食堂晚饭"},
        ])
        merged = b.merge_llm_with_rules(llm, rules)
        self.assertEqual(merged[0]["date"], "2026-12-28")
        self.assertEqual(merged[0]["category"], "餐饮")
        self.assertEqual(merged[0]["note"], "食堂晚饭")

    def test_llm_can_refine_fallback_other_category_without_changing_date(self):
        rules = b.fallback_parse("昨天买东西20", TODAY)
        self.assertEqual([(e["date"], e["category"]) for e in rules], [("2026-12-28", "其他")])
        llm = self.llm([
            {"amount": 20, "date": "2026-12-29", "category": "生活", "note": "日用品"},
        ])
        merged = b.merge_llm_with_rules(llm, rules)
        self.assertEqual(merged[0]["date"], "2026-12-28")
        self.assertEqual(merged[0]["category"], "生活")
        self.assertEqual(merged[0]["note"], "日用品")

    def test_same_amount_entries_align_even_when_llm_reorders(self):
        rules = b.fallback_parse("午饭20，打车20", TODAY)
        llm = self.llm([
            {"amount": 20, "category": "交通", "note": "校门口打车"},
            {"amount": 20, "category": "餐饮", "note": "食堂午饭"},
        ])
        merged = b.merge_llm_with_rules(llm, rules)
        self.assertEqual([(e["category"], e["note"]) for e in merged], [
            ("餐饮", "食堂午饭"),
            ("交通", "校门口打车"),
        ])

    def test_same_amount_same_category_entries_align_by_note(self):
        rules = b.fallback_parse("午饭20，晚饭20", TODAY)
        llm = self.llm([
            {"amount": 20, "category": "餐饮", "note": "校外晚饭"},
            {"amount": 20, "category": "餐饮", "note": "食堂午饭"},
        ])
        merged = b.merge_llm_with_rules(llm, rules)
        self.assertEqual([e["note"] for e in merged], ["食堂午饭", "校外晚饭"])

    def test_extra_same_amount_llm_entry_before_real_does_not_preempt(self):
        rules = b.fallback_parse("午饭20", TODAY)
        llm = self.llm([
            {"amount": 20, "category": "交通", "note": "打车"},
            {"amount": 20, "category": "餐饮", "note": "食堂午饭"},
        ])
        merged = b.merge_llm_with_rules(llm, rules)
        self.assertEqual([(e["category"], e["note"]) for e in merged], [("餐饮", "食堂午饭")])

    def test_extra_unanchored_same_amount_llm_entries_do_not_overwrite_rule(self):
        rules = b.fallback_parse("午饭20", TODAY)
        llm = self.llm([
            {"amount": 20, "category": "餐饮", "note": "奶茶"},
            {"amount": 20, "category": "餐饮", "note": "咖啡"},
        ])
        merged = b.merge_llm_with_rules(llm, rules)
        self.assertEqual(merged, rules)

    def test_extra_same_amount_between_real_entries_preserves_both(self):
        rules = b.fallback_parse("午饭20，打车20", TODAY)
        llm = self.llm([
            {"amount": 20, "category": "餐饮", "note": "食堂午饭"},
            {"amount": 20, "category": "生活", "note": "凭空多出"},
            {"amount": 20, "category": "交通", "note": "地铁打车"},
        ])
        merged = b.merge_llm_with_rules(llm, rules)
        self.assertEqual([(e["category"], e["note"]) for e in merged], [
            ("餐饮", "食堂午饭"),
            ("交通", "地铁打车"),
        ])

    def test_large_same_amount_bucket_fallback_matcher(self):
        items = ["汉堡", "披萨", "拉面", "寿司", "饺子", "包子", "炒饭"]
        rules = [b.make_entry(TODAY, "支出", 10, "餐饮", item) for item in items]
        llm = self.llm([{"amount": 10, "category": "餐饮", "note": f"食堂{item}"} for item in reversed(items)])
        merged = b.merge_llm_with_rules(llm, rules)
        self.assertEqual([e["note"] for e in merged], [f"食堂{item}" for item in items])

    def test_same_amount_same_type_generic_ties_preserve_deterministic_order(self):
        import copy
        try:
            import uagents  # noqa: F401
        except ImportError:
            self.skipTest("uagents not installed")
        import agentverse_paste as av

        cases = [
            # Equal counts: generic notes without any lexical anchor.
            (["消费", "消费"], ["百货", "购物"], ["百货", "购物"]),
            (["消费", "消费"], ["购物", "百货"], ["购物", "百货"]),
            # Equal counts and equal note overlap preserve positional order.
            (["消费", "消费", "消费"], ["消费甲", "消费乙", "消费丙"],
             ["消费甲", "消费乙", "消费丙"]),
            # Extra entries that tie are not semantically disambiguated;
            # the first entries in input order win and the extra is discarded.
            (["消费", "消费"], ["消费甲", "消费乙", "消费丙"], ["消费甲", "消费乙"]),
            (["消费"], ["消费乙", "消费甲"], ["消费乙"]),
            # The large-bucket greedy fallback uses the same deterministic tie-break.
            (["消费"] * 7, [f"消费{c}" for c in "甲乙丙丁戊己庚"],
             [f"消费{c}" for c in "甲乙丙丁戊己庚"]),
            (["消费"] * 7, [f"消费{c}" for c in "甲乙丙丁戊己庚辛"],
             [f"消费{c}" for c in "甲乙丙丁戊己庚"]),
        ]
        for rule_notes, llm_notes, expected_notes in cases:
            with self.subTest(rules=len(rule_notes), llm=llm_notes):
                outputs = []
                for module in (b, av):
                    rules = [module.make_entry("2026-12-28", "支出", 20, "餐饮", note)
                             for note in rule_notes]
                    llm = module.normalize_llm_entries([
                        {"date": "2026-12-29", "type": "支出", "amount": 20,
                         "category": "餐饮", "note": note}
                        for note in llm_notes
                    ], TODAY)
                    original_rules, original_llm = copy.deepcopy(rules), copy.deepcopy(llm)
                    scores = [{module._note_overlap(rule["note"], entry["note"]) for entry in llm}
                              for rule in rules]
                    self.assertTrue(all(len(row) == 1 for row in scores))
                    merged = module.merge_llm_with_rules(llm, rules)
                    self.assertEqual(merged, module.merge_llm_with_rules(llm, rules))
                    self.assertEqual([entry["note"] for entry in merged], expected_notes)
                    self.assertEqual(
                        [(e["date"], e["type"], e["amount"], e["category"]) for e in merged],
                        [("2026-12-28", "支出", "20", "餐饮")] * len(rule_notes),
                    )
                    self.assertEqual(rules, original_rules)
                    self.assertEqual(llm, original_llm)
                    outputs.append(merged)
                self.assertEqual(outputs[0], outputs[1])

    def test_hosted_merge_matches_local_hardening(self):
        try:
            import uagents  # noqa: F401
        except ImportError:
            self.skipTest("uagents not installed")
        import agentverse_paste as av

        rules = av.fallback_parse("昨天午饭20，打车20", TODAY)
        llm = self.llm([
            {"amount": 20, "date": "2026-12-29", "category": "生活", "note": "凭空多出"},
            {"amount": 20, "date": "2026-12-29", "category": "交通", "note": "校门口打车"},
            {"amount": 20, "date": "2026-12-29", "category": "生活", "note": "食堂午饭"},
        ])
        merged = av.merge_llm_with_rules(llm, rules)
        self.assertEqual([(e["date"], e["category"], e["note"]) for e in merged], [
            ("2026-12-28", "餐饮", "食堂午饭"),
            ("2026-12-28", "交通", "校门口打车"),
        ])
        # Unanchored extra same-amount entries do not overwrite rule entry
        single_rule = av.fallback_parse("午饭20", TODAY)
        unanchored = self.llm([
            {"amount": 20, "category": "餐饮", "note": "奶茶"},
            {"amount": 20, "category": "餐饮", "note": "咖啡"},
        ])
        self.assertEqual(av.merge_llm_with_rules(unanchored, single_rule), single_rule)
        # Fallback "其他" category can be refined without changing date
        other_rule = av.fallback_parse("昨天买东西20", TODAY)
        other_llm = self.llm([{"amount": 20, "date": "2026-12-29", "category": "生活", "note": "日用品"}])
        other_merged = av.merge_llm_with_rules(other_llm, other_rule)
        self.assertEqual((other_merged[0]["date"], other_merged[0]["category"], other_merged[0]["note"]),
                         ("2026-12-28", "生活", "日用品"))
        # Large bucket fallback matcher in hosted module
        items = ["汉堡", "披萨", "拉面", "寿司", "饺子", "包子", "炒饭"]
        big_rules = [av.make_entry(TODAY, "支出", 10, "餐饮", item) for item in items]
        big_llm = self.llm([{"amount": 10, "category": "餐饮", "note": f"食堂{item}"} for item in reversed(items)])
        self.assertEqual([e["note"] for e in av.merge_llm_with_rules(big_llm, big_rules)],
                         [f"食堂{item}" for item in items])


if __name__ == "__main__":
    unittest.main(verbosity=2)
