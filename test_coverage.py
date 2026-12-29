#!/usr/bin/env python3
"""Offline unit tests for parsers, budgets, persistence, LLM and CLI."""

import contextlib
import datetime as dt
import io
import json
import os
import runpy
import sqlite3
import stat
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bookkeeping as b
import agent_tools
import nebius_llm
from agent_tools import LedgerTalkTools
from ledger_store import LedgerStore, PROCESSED_TTL_SECONDS

TODAY = dt.date(2026, 12, 29)
NL = chr(10)


def entry(date="2026-12-29", kind="支出", amount="18", category="餐饮", note="晚饭"):
    return {"date": date, "type": kind, "amount": str(amount), "category": category, "note": note}


def summary_entry(date, kind, amount, category=None):
    e = entry(date, kind, amount, category or ("生活费" if kind == "收入" else "餐饮"))
    return dict(e, date=b.parse_date(date), amount=Decimal(str(amount)))


def completion(content):
    if not isinstance(content, str):
        content = json.dumps(content, ensure_ascii=False)
    return {"choices": [{"message": {"content": content}}]}


def http_response(payload):
    body = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return io.BytesIO(body)


class OfflineTest(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for key in ("NEBIUS_API_KEY", "LLM_API_KEY", "LEDGERTALK_USE_LLM",
                    "LLM_BASE_URL", "LLM_MODEL", "NEBIUS_MODEL"):
            os.environ.pop(key, None)
        network = mock.patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network call"))
        self.urlopen = network.start()
        self.addCleanup(network.stop)


class ParserEdgeTests(OfflineTest):
    module = b

    def parse(self, text):
        return self.module.parse_message(text, TODAY)

    def test_empty_invisible_and_oversized_messages(self):
        m = self.module
        invisible = "".join(chr(c) for c in (0x200b, 0xfe0f, 0x034f))
        for text in (None, "", "   ", invisible):
            with self.subTest(text=text):
                self.assertEqual(self.parse(text), {"entries": [], "problems": [], "query": False})
        result = self.parse("饭" * (m.MAX_MESSAGE_CHARS + 1))
        self.assertEqual(result["entries"], [])
        self.assertIn("消息太长", result["problems"][0])

    def test_legacy_date_resolver(self):
        cases = {
            "前天晚饭": dt.date(2026, 12, 27),
            "昨天晚饭": dt.date(2026, 12, 28),
            "明天晚饭": dt.date(2026, 12, 30),
            "2026-11-03晚饭": dt.date(2026, 11, 3),
            "2026/11/04": dt.date(2026, 11, 4),
            "2026年12月5日": dt.date(2026, 12, 5),
            "11月6日": dt.date(2026, 11, 6),
            "2026-02-30": TODAY,
            "2月30日": TODAY,
            "晚饭": TODAY,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.module.resolve_entry_date(text, "2026-12-29"), expected)

    def test_weekday_compounds_and_future_weeks(self):
        m = self.module
        for text in ("周周一", "周一刊", "周日用品", "周一圈", "3周一 次"):
            with self.subTest(text=text):
                self.assertEqual(m._bare_weekdays(text, TODAY), [])
        self.assertEqual(m._relative_weekdays("上次周一", TODAY), [])
        future = m._relative_weekdays("下周", TODAY)
        self.assertEqual([(value, flag) for _, value, flag in future], [(None, True)])
        self.assertTrue(self.parse("下周晚饭18")["problems"])
        text = "午饭20，12月27日 周一晚饭20"
        self.assertIn("不同的日期", self.parse(text)["problems"][0])
        self.assertEqual(m.fallback_parse(text, TODAY), [])

    def test_chinese_date_normalization(self):
        m = self.module
        cases = {
            "2026年12月份1日": "2026年12月1日",
            "12月份1日": "12月1日",
            "2026年十二月三": "2026年12月3",
            "十二月三": "十二月三",
            "1十二月三日": "1十二月三日",
            "十二月廿一日": "12月21日",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(m._normalize_chinese_dates(text), expected)
        for text in ("", "廿十", "十十", "三三"):
            with self.subTest(part=text), self.assertRaises(m.ParseProblem):
                m._date_part_value(text, text or "空日期")

    def test_split_date_lines(self):
        m = self.module
        self.assertEqual(m._normalize_input("2026-12-" + NL + "01晚饭20"), "2026-12-01晚饭20")
        ambiguous = "午饭12" + NL + "月1日晚饭20"
        self.assertEqual(m._normalize_input(ambiguous), ambiguous)
        self.assertEqual(m._normalize_input("12月1" + NL + "2日晚饭20"), "12月1" + NL + "2日晚饭20")
        entries = self.parse("前天晚饭18，奶茶5")["entries"]
        self.assertEqual([e["date"] for e in entries], ["2026-12-27", "2026-12-27"])

    def test_money_units_and_non_amount_numerals(self):
        m = self.module
        cases = {
            "5分": "0.05",
            "5毛2": "0.52",
            "1元2毛3分": "1.23",
            "1.5元": "1.5元",
            "5分20": "0.05 20",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(m._convert_money_segment(text), expected)
        self.assertTrue(m._well_formed_cn_quantity("壹拾"))
        self.assertFalse(m._well_formed_cn_quantity(""))
        for text in ("等待五分钟", "午饭十二点", "二三星期"):
            with self.subTest(text=text):
                self.assertEqual(m._cn_numeral_amounts(text), [])
        self.assertEqual(m._cn_numeral_amounts("午饭一"), ["一"])

    def test_invalid_amount_tokens(self):
        m = self.module
        for text, reason in (
            ("1,000", "千分位"),
            ("1.2.3", "无法识别"),
            ("1000001", "超过上限"),
            ("0", "为 0"),
            ("-5", "正负号"),
        ):
            with self.subTest(text=text):
                with self.assertRaisesRegex(m.ParseProblem, reason):
                    m._amounts(text, text)
        self.assertIsNone(m._pick_amount([], "晚饭"))
        amounts = m._amounts("晚饭18", "晚饭18")
        self.assertEqual(m._pick_amount(amounts, "晚饭18"), amounts)
        with self.assertRaises(InvalidOperation):
            m.decimal_amount(True)

    def test_ambiguous_clauses_and_income_categories(self):
        for text in ("20元30元晚饭", "买伞30 40", "999"):
            with self.subTest(text=text):
                self.assertTrue(self.parse(text)["problems"])
                self.assertEqual(self.module.fallback_parse(text, TODAY), [])
        income = self.parse("工资500到了，奖学金100到了")["entries"]
        self.assertEqual([(e["type"], e["category"], e["amount"]) for e in income],
                         [("收入", "工资", "500"), ("收入", "其他", "100")])
        self.assertEqual(self.parse("昨天晚饭")["entries"], [])

    def test_shared_bills_and_refunds(self):
        m = self.module
        inherited = self.parse("AA晚饭60，昨天我付了30，奶茶5")
        self.assertEqual(inherited["problems"], [])
        self.assertEqual([(e["date"], e["amount"]) for e in inherited["entries"]],
                         [("2026-12-28", "30"), ("2026-12-28", "5")])
        self.assertTrue(self.parse("今天AA晚饭60，昨天我付了30")["problems"])
        for share in ("1.234", "0", "1000001"):
            with self.subTest(share=share), self.assertRaises(m.ParseProblem):
                m._check_share(share, "AA")
        with self.assertRaisesRegex(m.ParseProblem, "没有金额"):
            m._parse_clause("退款", TODAY, "退款", [])
        refund = self.parse("前天退款20，昨天买的零食退了")["entries"]
        self.assertEqual(len(refund), 1)
        self.assertEqual(refund[0]["date"], "2026-12-29")
        self.assertEqual(refund[0]["category"], "餐饮")
        kept = self.parse("打车退款10，昨天买的奶茶退了")["entries"]
        self.assertEqual(kept[0]["category"], "交通")

    def test_llm_json_and_validation(self):
        m = self.module
        valid = {"type": "支出", "amount": 18}
        self.assertEqual(m.extract_json_array('结果如下：[ {"amount": 18} ] 以上'), [{"amount": 18}])
        fence = chr(96) * 3
        self.assertEqual(m.extract_json_array(fence + "JSON" + NL + "[]" + NL + fence), [])
        for content in ("没有结果", '{"amount": 18}'):
            with self.subTest(content=content), self.assertRaises(ValueError):
                m.extract_json_array(content)
        with self.assertRaises(ValueError):
            m.normalize_llm_entries({}, TODAY)
        invalid = [
            "晚饭", [], {**valid, "owner": "someone"},
            {**valid, "type": "转账"}, {**valid, "type": None},
            {**valid, "amount": True}, {**valid, "amount": []},
            {**valid, "amount": "-1"}, {**valid, "amount": 0},
            {**valid, "amount": float("nan")}, {**valid, "amount": 1.234},
            {**valid, "currency": "USD"},
            {**valid, "date": "昨天"}, {**valid, "date": 20261229},
            {**valid, "date": "2026-02-30"}, {**valid, "date": "2026-12-30"},
            {**valid, "date": (TODAY - dt.timedelta(days=367)).isoformat()},
            {**valid, "category": ["餐饮"]}, {**valid, "note": 3},
            {**valid, "category": "类" * 21}, {**valid, "note": "注" * 201},
            {**valid, "note": "晚饭" + NL + "隐藏"},
        ]
        for item in invalid:
            with self.subTest(item=item), self.assertRaises(ValueError):
                m.normalize_llm_entries([item], TODAY)
        with self.assertRaisesRegex(ValueError, "过多"):
            m.normalize_llm_entries([valid] * (m.LLM_MAX_ENTRIES + 1), TODAY)
        ok = m.normalize_llm_entries([
            {**valid, "currency": None, "date": (TODAY - dt.timedelta(days=366)).isoformat(),
             "category": None, "note": None}
        ], TODAY)[0]
        self.assertEqual(ok["category"], "其他")
        self.assertEqual(ok["amount"], "18")
        self.assertEqual(m.strip_llm_marks([ok])[0].keys(), entry().keys())

    def test_merge_ignores_invalid_amounts(self):
        rule = entry()
        invalid = dict(rule, amount="bad", note="覆盖")
        self.assertEqual(self.module.merge_llm_with_rules([invalid], [rule]), [rule])
        bad_rule = dict(rule, amount="bad")
        self.assertEqual(self.module.merge_llm_with_rules([rule], [bad_rule]), [bad_rule])

    def test_budget_rollover_and_overspending(self):
        m = self.module
        self.assertEqual(m.add_one_month(dt.date(2024, 1, 31)), dt.date(2024, 2, 29))
        self.assertEqual(m.add_one_month(dt.date(2026, 1, 31)), dt.date(2026, 2, 28))
        self.assertEqual(m.add_one_month(dt.date(2026, 12, 31)), dt.date(2027, 1, 31))
        self.assertEqual(m.local_today(), dt.datetime.now(m.LOCAL_TZ).date())
        entries = [
            summary_entry("2026-12-30", "收入", "1000"),
            summary_entry("2026-12-31", "支出", "200"),
            summary_entry("2027-01-02", "退款", "50"),
            summary_entry("2027-01-30", "收入", "500"),
            summary_entry("2027-01-30", "支出", "1500"),
        ]
        self.assertIsNone(m.calculate_summary(entries, dt.date(2026, 12, 29)))
        first = m.calculate_summary(entries[:3], dt.date(2027, 1, 29))
        self.assertEqual(first["balance"], Decimal("850"))
        self.assertEqual(first["days_left"], 1)
        second = m.calculate_summary(entries, dt.date(2027, 1, 30))
        self.assertTrue(second["rolled"])
        self.assertEqual(second["start"], dt.date(2027, 1, 30))
        self.assertEqual(second["end"], dt.date(2027, 2, 28))
        self.assertEqual(second["carried"], Decimal("850"))
        self.assertEqual(second["balance"], Decimal("-150"))
        self.assertLess(second["daily"], 0)
        third = m.calculate_summary(entries[:3], dt.date(2027, 2, 28))
        self.assertEqual(third["carried"], Decimal("850"))

    def test_month_spending_boundaries(self):
        entries = [
            summary_entry("2025-12-29", "支出", "100"),
            summary_entry("2026-11-30", "支出", "100"),
            summary_entry("2026-12-01", "支出", "20"),
            summary_entry("2026-12-02", "退款", "5"),
            summary_entry("2026-12-03", "收入", "300"),
            summary_entry("2026-12-30", "支出", "100"),
        ]
        self.assertEqual(self.module.month_spending(entries, "2026-12-29"),
                         {"spent": Decimal("20"), "refunds": Decimal("5")})


    def test_more_date_and_money_cases(self):
        m = self.module
        for text, expected in (
            ("晚饭1元半", "晚饭1.5"),
            ("晚饭1元零5分", "晚饭1.05"),
            ("晚饭1元5", "晚饭1.5"),
        ):
            with self.subTest(text=text):
                self.assertEqual(m._convert_money_segment(text), expected)
        for value, error in (("NaN", InvalidOperation), ("Infinity", InvalidOperation), ("-2", ValueError)):
            with self.subTest(value=value), self.assertRaises(error):
                m.decimal_amount(value)
        self.assertEqual(m.classify("生活费"), "生活费")
        cases = [
            ("上周二晚饭10", "2026-12-22"),
            ("大前天晚饭10", "2026-12-26"),
            ("昨天，晚饭10", "2026-12-28"),
            ("12月10日，晚饭10", "2026-12-10"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                result = self.parse(text)
                self.assertEqual(result["problems"], [])
                self.assertEqual(result["entries"][0]["date"], expected)
        january = m.parse_message("12月30日晚饭10", dt.date(2027, 1, 3))
        self.assertEqual(january["entries"][0]["date"], "2026-12-30")
        for text in ("每周一", "周末愉快", "一周三天"):
            with self.subTest(text=text):
                self.assertEqual(m._bare_weekdays(text, TODAY), [])
        self.assertEqual(m._parse_clause("你好", TODAY, "你好", []), [])

    def test_more_rejected_messages(self):
        texts = [
            "2026-02-30晚饭10", "2月30日晚饭10", "下个月晚饭10",
            "1,000元晚饭", "删除晚饭18", "晚饭10美元", "AA晚饭60",
            "退款10 20", "工资500 600到了", "早饭没花钱但是买了奶茶15",
            "晚饭没花钱3", "晚上19点晚饭", "明天还剩多少",
            "晚饭1.234", "晚饭1e3", "晚饭1234567890123",
            "退款20，买了十五",
            "，".join(["晚饭1"] * (self.module.MAX_ENTRIES_PER_MESSAGE + 1)),
        ]
        for text in texts:
            with self.subTest(text=text):
                self.assertTrue(self.parse(text)["problems"], text)
                self.assertEqual(self.module.fallback_parse(text, TODAY), [])

class HttpLLMTests(OfflineTest):
    def setUp(self):
        super().setUp()
        os.environ["LLM_API_KEY"] = "test-key"

    def test_success_request_and_custom_configuration(self):
        self.urlopen.side_effect = None
        with http_response(completion([{"type": "支出", "amount": 18, "category": "餐饮"}])) as stream:
            self.urlopen.return_value = stream
            result = b.llm_parse("晚饭18", TODAY)
        self.assertEqual(result[0]["amount"], "18")
        request = self.urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.openai.com/v1/chat/completions")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        self.assertEqual(self.urlopen.call_args.kwargs["timeout"], 15)

        os.environ.update(LLM_BASE_URL="http://127.0.0.1:9000/v1/", LLM_MODEL="local-model")
        with http_response(completion([])) as stream:
            self.urlopen.return_value = stream
            self.assertEqual(b.llm_parse("饭" * (b.MAX_MESSAGE_CHARS + 10), TODAY), [])
        request = self.urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request.full_url, "http://127.0.0.1:9000/v1/chat/completions")
        self.assertEqual(payload["model"], "local-model")
        self.assertEqual(payload["temperature"], 0)
        self.assertEqual(len(payload["messages"][1]["content"]), b.MAX_MESSAGE_CHARS)

    def test_missing_key_and_insecure_urls_do_not_send(self):
        os.environ["LLM_API_KEY"] = " "
        with self.assertRaisesRegex(RuntimeError, "LLM_API_KEY"):
            b.llm_parse("晚饭18", TODAY)
        os.environ["LLM_API_KEY"] = "test-key"
        for url in ("http://example.com/v1", "ftp://localhost/v1", "file:///tmp/x"):
            os.environ["LLM_BASE_URL"] = url
            with self.subTest(url=url), self.assertRaisesRegex(RuntimeError, "HTTPS"):
                b.llm_parse("晚饭18", TODAY)
        self.urlopen.assert_not_called()
        for url in ("http://localhost:8000", "http://[::1]:8000"):
            b._check_base_url(url)

    def test_http_network_and_decode_errors(self):
        failures = [
            (urllib.error.HTTPError("https://example.invalid", code, "private detail", {}, None),
             "LLM HTTP " + str(code))
            for code in (401, 429, 500, 503)
        ]
        failures += [
            (TimeoutError("timed out"), "TimeoutError"),
            (urllib.error.URLError("offline"), "URLError"),
        ]
        for failure, message in failures:
            with self.subTest(message=message):
                self.urlopen.side_effect = failure
                with self.assertRaisesRegex(RuntimeError, message) as caught:
                    b.llm_parse("晚饭18", TODAY)
                self.assertNotIn("private detail", str(caught.exception))
        self.urlopen.side_effect = None
        for body in (b"not json", bytes([255, 254])):
            with self.subTest(body=body):
                stream = io.BytesIO(body)
                self.urlopen.return_value = stream
                with self.assertRaisesRegex(RuntimeError, "LLM 请求失败"):
                    b.llm_parse("晚饭18", TODAY)
                self.assertTrue(stream.closed)

    def test_malformed_completion_shapes(self):
        self.urlopen.side_effect = None
        for payload in ({}, {"choices": []}, [], {"choices": None},
                        {"choices": [{"message": {"content": None}}]},
                        {"choices": [{"message": {"content": []}}]}):
            with self.subTest(payload=payload), http_response(payload) as stream:
                self.urlopen.return_value = stream
                with self.assertRaisesRegex(RuntimeError, "响应格式无效"):
                    b.llm_parse("晚饭18", TODAY)

    def test_parse_transactions_enrichment_and_fallback(self):
        rules = b.fallback_parse("晚饭18", TODAY)
        with mock.patch.object(b, "llm_parse", return_value=[dict(rules[0], note="面食")]) as llm:
            self.assertEqual(b.parse_transactions("晚饭18", TODAY)[0]["note"], "面食")
            llm.assert_called_once_with("晚饭18", TODAY)
            llm.reset_mock()
            self.assertEqual(b.parse_transactions("你好", TODAY), [])
            llm.assert_not_called()
        self.urlopen.side_effect = TimeoutError()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(b.parse_transactions("晚饭18", TODAY), rules)
        self.assertIn("RuntimeError", err.getvalue())
        self.assertNotIn("test-key", err.getvalue())


class NebiusTests(OfflineTest):
    def setUp(self):
        super().setUp()
        self.openai = mock.Mock()
        self.client = self.openai.return_value
        module = types.ModuleType("openai")
        module.OpenAI = self.openai
        patcher = mock.patch.dict(sys.modules, {"openai": module})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.reply([{"type": "支出", "amount": "18", "category": "餐饮", "note": "面食"}])

    def reply(self, content):
        if isinstance(content, list):
            content = json.dumps(content, ensure_ascii=False)
        self.client.chat.completions.create.return_value = types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=content))])

    def test_missing_key(self):
        os.environ["NEBIUS_API_KEY"] = "  "
        with self.assertRaisesRegex(RuntimeError, "NEBIUS_API_KEY"):
            nebius_llm.nebius_parse("晚饭18", TODAY)
        self.assertEqual(nebius_llm.parse_with_fallback("晚饭18", TODAY), b.fallback_parse("晚饭18", TODAY))
        self.openai.assert_not_called()

    def test_default_date_and_success(self):
        os.environ["NEBIUS_API_KEY"] = " nebius-test "
        with mock.patch.object(nebius_llm, "local_today", return_value=TODAY):
            result = nebius_llm.nebius_parse("晚饭18")
            merged = nebius_llm.parse_with_fallback("晚饭18")
        self.assertEqual(result[0]["date"], TODAY.isoformat())
        self.assertEqual(merged[0]["note"], "面食")
        kwargs = self.openai.call_args.kwargs
        self.assertEqual(kwargs["api_key"], "nebius-test")
        self.assertEqual(kwargs["base_url"], nebius_llm.NEBIUS_BASE_URL)
        self.assertEqual(kwargs["timeout"], nebius_llm.NEBIUS_TIMEOUT_SECONDS)
        self.assertEqual(kwargs["max_retries"], nebius_llm.NEBIUS_MAX_RETRIES)

    def test_failures_fall_back_without_logging_private_data(self):
        os.environ["NEBIUS_API_KEY"] = "nebius-test"
        rules = b.fallback_parse("晚饭18", TODAY)
        for failure in (TimeoutError("secret"), ConnectionError("secret"), RuntimeError("secret")):
            with self.subTest(failure=type(failure).__name__):
                self.client.chat.completions.create.side_effect = failure
                with self.assertLogs("ledgertalk", level="WARNING") as logs:
                    self.assertEqual(nebius_llm.parse_with_fallback("晚饭18", TODAY), rules)
                self.assertNotIn("secret", NL.join(logs.output))
        self.client.chat.completions.create.side_effect = None
        for content in (None, "invalid", [{"type": "支出", "amount": -1}]):
            with self.subTest(content=content):
                self.reply(content)
                with self.assertLogs("ledgertalk", level="WARNING"):
                    self.assertEqual(nebius_llm.parse_with_fallback("晚饭18", TODAY), rules)
        self.client.chat.completions.create.return_value = types.SimpleNamespace(choices=[])
        with self.assertLogs("ledgertalk", level="WARNING"):
            self.assertEqual(nebius_llm.parse_with_fallback("晚饭18", TODAY), rules)

    def test_missing_optional_dependency(self):
        os.environ["NEBIUS_API_KEY"] = "nebius-test"
        with mock.patch.dict(sys.modules, {"openai": None}):
            with self.assertLogs("ledgertalk", level="WARNING"):
                result = nebius_llm.parse_with_fallback("晚饭18", TODAY)
        self.assertEqual(result, b.fallback_parse("晚饭18", TODAY))
        with mock.patch.object(nebius_llm, "nebius_parse") as parse:
            self.assertEqual(nebius_llm.parse_with_fallback("你好", TODAY), [])
            parse.assert_not_called()


class SQLiteStoreTests(OfflineTest):
    def open_store(self, path):
        store = LedgerStore(path)
        self.addCleanup(store.close)
        return store

    def test_creation_permissions_and_persistence(self):
        path = self.dir / "nested" / "ledger.sqlite3"
        store = LedgerStore(path)
        try:
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            store.append("alice", [entry(amount=Decimal("18.50"))], msg_id=123, reply="saved")
        finally:
            store.close()
        reopened = self.open_store(path)
        self.assertEqual(reopened.load_entries("alice"), [entry(amount="18.50")])
        self.assertEqual(reopened.previous_reply("alice", "123"), "saved")
        self.assertEqual(reopened.load_entries("bob"), [])
        self.assertIsNone(reopened.previous_reply("bob", "123"))
        memory = self.open_store(":memory:")
        memory.append("alice", [entry()])
        self.assertEqual(len(memory.load_entries("alice")), 1)

    def test_existing_database_gets_missing_tables(self):
        path = self.dir / "legacy.sqlite3"
        conn = sqlite3.connect(path)
        try:
            conn.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                         "owner TEXT NOT NULL, date TEXT NOT NULL, type TEXT NOT NULL, "
                         "amount TEXT NOT NULL, category TEXT NOT NULL, note TEXT NOT NULL)")
            conn.execute("INSERT INTO entries(owner,date,type,amount,category,note) "
                         "VALUES ('alice','2026-12-29','支出','18','餐饮','晚饭')")
            conn.commit()
        finally:
            conn.close()
        store = self.open_store(path)
        self.assertEqual(store.load_entries("alice"), [entry()])
        store.remember_reply("alice", "m1", "hello")
        self.assertEqual(store.previous_reply("alice", "m1"), "hello")

    def test_failed_batch_rolls_back_entries_and_reply(self):
        store = self.open_store(self.dir / "db.sqlite3")
        store.append("alice", [entry()], msg_id="old", reply="original")
        malformed = entry()
        del malformed["note"]
        with self.assertRaises(KeyError):
            store.append("alice", [entry(amount="20"), malformed], msg_id="old", reply="changed")
        self.assertEqual(store.load_entries("alice"), [entry()])
        self.assertEqual(store.previous_reply("alice", "old"), "original")

        store._conn.execute(
            "CREATE TRIGGER fail_reply BEFORE INSERT ON processed "
            "BEGIN SELECT RAISE(ABORT, 'disk write failed'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "disk write failed"):
            store.append("alice", [entry(amount="30")], msg_id="new", reply="new")
        self.assertEqual(store.load_entries("alice"), [entry()])
        self.assertIsNone(store.previous_reply("alice", "new"))
        store._conn.execute("DROP TRIGGER fail_reply")
        store.append("alice", [entry(amount="30")], msg_id="new")
        self.assertEqual(len(store.load_entries("alice")), 2)
        self.assertEqual(store.previous_reply("alice", "new"), "")

    def test_interrupted_transaction_rolls_back(self):
        store = self.open_store(":memory:")
        with self.assertRaises(KeyboardInterrupt):
            with store._tx() as conn:
                conn.execute("INSERT INTO processed VALUES ('a','1','r',0)")
                raise KeyboardInterrupt()
        self.assertIsNone(store.previous_reply("a", "1"))
        store.remember_reply("a", "2", None)
        self.assertEqual(store.previous_reply("a", "2"), "")

    def test_reply_retention_and_replacement(self):
        store = self.open_store(":memory:")
        now = 2_000_000.0
        with mock.patch("ledger_store.time.time", return_value=now - PROCESSED_TTL_SECONDS - 1):
            store.remember_reply("alice", "expired", "old")
        with mock.patch("ledger_store.time.time", return_value=now - PROCESSED_TTL_SECONDS):
            store.remember_reply("alice", "boundary", "boundary")
        with mock.patch("ledger_store.time.time", return_value=now):
            store.remember_reply("alice", "new", "first")
            store.remember_reply("alice", "new", "second")
        self.assertIsNone(store.previous_reply("alice", "expired"))
        self.assertEqual(store.previous_reply("alice", "boundary"), "boundary")
        self.assertEqual(store.previous_reply("alice", "new"), "second")

    def test_concurrent_writers_across_connections(self):
        path = self.dir / "shared.sqlite3"
        stores = [self.open_store(path), self.open_store(path)]
        barrier = threading.Barrier(4)

        def write(worker):
            barrier.wait(timeout=10)
            store = stores[worker % 2]
            owner = "alice" if worker < 3 else "bob"
            for i in range(10):
                store.append(owner, [entry(note=str(worker) + "-" + str(i))],
                             msg_id=str(worker) + "-" + str(i), reply="ok")

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(write, range(4)))
        alice = [e["note"] for e in stores[0].load_entries("alice")]
        self.assertEqual(len(alice), 30)
        self.assertEqual(set(alice), {str(w) + "-" + str(i) for w in range(3) for i in range(10)})
        self.assertEqual(len(stores[1].load_entries("bob")), 10)

    def test_locked_database_reports_error_and_recovers(self):
        path = self.dir / "locked.sqlite3"
        store = self.open_store(path)
        store._conn.execute("PRAGMA busy_timeout=20")
        tools = LedgerTalkTools(store=store, owner="alice")
        locker = sqlite3.connect(path)
        try:
            locker.execute("BEGIN IMMEDIATE")
            with self.assertLogs("ledgertalk", level="ERROR"):
                failed = tools.handle_message("晚饭18", TODAY, msg_id="retry")
            self.assertEqual(failed["kind"], "error")
            self.assertEqual(tools.entries, [])
            self.assertEqual(store.load_entries("alice"), [])
            self.assertIsNone(store.previous_reply("alice", "retry"))
        finally:
            locker.rollback()
            locker.close()
        retried = tools.handle_message("晚饭18", TODAY, msg_id="retry")
        self.assertEqual(retried["kind"], "record")
        self.assertEqual(len(store.load_entries("alice")), 1)

    def test_corrupt_database_is_not_silently_replaced(self):
        path = self.dir / "corrupt.sqlite3"
        path.write_bytes(b"this is not a sqlite database" * 10)
        real_connect = sqlite3.connect
        connections = []

        def connect(*args, **kwargs):
            conn = real_connect(*args, **kwargs)
            connections.append(conn)
            self.addCleanup(conn.close)
            return conn

        with mock.patch("ledger_store.sqlite3.connect", side_effect=connect):
            with self.assertRaises(sqlite3.DatabaseError):
                LedgerStore(path)
        self.assertEqual(path.read_bytes(), b"this is not a sqlite database" * 10)

    def test_owner_and_message_ids_are_sql_parameters(self):
        store = self.open_store(":memory:")
        owner = "alice' OR '1'='1"
        store.append(owner, [entry()], msg_id=owner, reply="special")
        store.append("bob", [entry(amount="9")])
        self.assertEqual(store.load_entries(owner), [entry()])
        self.assertEqual(store.previous_reply(owner, owner), "special")
        self.assertEqual(store.load_entries("alice"), [])


class ToolWrapperTests(OfflineTest):
    def test_parse_has_no_side_effects_and_rejects_whole_message(self):
        tools = LedgerTalkTools()
        parsed = tools.parse_transactions("  晚饭18，奶茶5  ", TODAY)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["count"], 2)
        self.assertEqual(tools.entries, [])
        bad = tools.record_message("晚饭18，奶茶-5", TODAY)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["recorded"], [])
        self.assertEqual(tools.entries, [])

    def test_record_and_markdown_reload(self):
        path = self.dir / "ledger.md"
        tools = LedgerTalkTools(ledger_path=path, seed_entries=None)
        self.assertEqual(tools.record_message("今天没花钱", TODAY)["count"], 0)
        self.assertFalse(path.exists())
        result = tools.record_message("生活费3000到了", TODAY)
        self.assertEqual(result["summary"]["balance"], 3000)
        tools.record_message("晚饭20", TODAY)
        seeded = LedgerTalkTools(ledger_path=path, seed_entries=[entry(amount="3")])
        self.assertEqual([e["amount"] for e in seeded.entries], ["3000.00", "20.00", "3"])
        self.assertEqual(len(b.read_entries(path)), 2)
        json.dumps(result, ensure_ascii=False)

    def test_default_dates(self):
        tools = LedgerTalkTools()
        with mock.patch.object(agent_tools, "local_today", return_value=TODAY):
            self.assertEqual(tools.parse_transactions("晚饭18")["entries"][0]["date"], "2026-12-29")
            self.assertEqual(tools.record_message("生活费100到了")["count"], 1)
            self.assertEqual(tools.get_summary()["summary"]["period_start"], "2026-12-29")
            self.assertEqual(tools.handle_message("还剩多少")["kind"], "query")

    def test_budget_queries_and_carry(self):
        tools = LedgerTalkTools()
        initial = tools.handle_message("晚饭20，还剩多少", "2026-11-02")
        self.assertEqual(initial["kind"], "record")
        self.assertIn("本月已花 ¥20.00", initial["reply"])
        self.assertEqual(tools.get_summary("2026-11-02"), {"ok": False, "summary": None})
        tools.handle_message("生活费100到了", "2026-11-03")
        second = tools.handle_message("生活费200到了", "2026-12-03")
        self.assertIn("含上期结转 ¥100.00", second["reply"])
        query = tools.handle_message("还剩多少", "2026-12-04")
        self.assertEqual(query["summary"]["balance"], 300)
        self.assertIn("日均可用", query["reply"])
        self.assertIn("含上期结转", query["reply"])

    def test_limits_and_empty_messages(self):
        tools = LedgerTalkTools()
        for text in (None, "", "  "):
            self.assertFalse(tools.handle_message(text, TODAY)["ok"])
        self.assertEqual(tools.handle_message("饭" * (b.MAX_MESSAGE_CHARS + 1), TODAY)["kind"], "rejected")
        with mock.patch.object(agent_tools, "MAX_ENTRIES_PER_MESSAGE", 1):
            result = tools.handle_message("晚饭18，奶茶5", TODAY)
        self.assertEqual(result["kind"], "rejected")
        self.assertEqual(tools.entries, [])
        with mock.patch.object(agent_tools, "MAX_ENTRIES_PER_LEDGER", 1):
            self.assertEqual(tools.handle_message("晚饭18", TODAY)["kind"], "record")
            self.assertEqual(tools.handle_message("奶茶5", TODAY)["kind"], "rejected")
            self.assertEqual(tools.handle_message("还剩多少", TODAY)["kind"], "query")
        self.assertEqual(len(tools.entries), 1)

    def test_deduplication_survives_restart_and_isolates_users(self):
        store = LedgerStore(self.dir / "tools.sqlite3")
        self.addCleanup(store.close)
        alice = LedgerTalkTools(store=store, owner="alice")
        first = alice.handle_message("晚饭18", TODAY, msg_id="same")
        restored = LedgerTalkTools(store=store, owner="alice")
        duplicate = restored.handle_message("奶茶5", TODAY, msg_id="same")
        self.assertEqual(duplicate["kind"], "duplicate")
        self.assertEqual(duplicate["reply"], first["reply"])
        self.assertEqual(len(restored.entries), 1)
        bob = LedgerTalkTools(store=store, owner="bob")
        self.assertEqual(bob.handle_message("奶茶5", TODAY, msg_id="same")["kind"], "record")
        query = restored.handle_message("还剩多少", TODAY, msg_id="query")
        restored.handle_message("午饭30", TODAY, msg_id="later")
        self.assertEqual(restored.handle_message("还剩多少", TODAY, msg_id="query")["reply"], query["reply"])

    def test_optional_llm_selection_and_fallback(self):
        for flag in ("", "0", "false", "on"):
            os.environ.update(LEDGERTALK_USE_LLM=flag, NEBIUS_API_KEY="n")
            self.assertFalse(agent_tools._llm_enabled())
        os.environ.update(LEDGERTALK_USE_LLM=" TRUE ", NEBIUS_API_KEY="", LLM_API_KEY="")
        self.assertFalse(agent_tools._llm_enabled())
        rule = b.fallback_parse("晚饭18", TODAY)[0]
        extra = dict(rule, amount="99")
        enriched = dict(rule, note="模型备注")
        os.environ.update(LEDGERTALK_USE_LLM="yes", NEBIUS_API_KEY="n", LLM_API_KEY="l")
        with mock.patch.object(nebius_llm, "nebius_parse", return_value=[enriched, extra]) as neb,              mock.patch.object(b, "llm_parse", return_value=[dict(rule, note="通用模型")]) as generic:
            tools = LedgerTalkTools()
            result = tools.handle_message("晚饭18", TODAY)
            self.assertEqual([(e["amount"], e["note"]) for e in result["recorded"]], [("18", "模型备注")])
            neb.assert_called_once()
            generic.assert_not_called()
            tools.handle_message("还剩多少", TODAY)
            tools.handle_message("你好", TODAY)
            neb.assert_called_once()
            os.environ["NEBIUS_API_KEY"] = ""
            self.assertEqual(tools.handle_message("晚饭18", TODAY)["recorded"][0]["note"], "通用模型")
            generic.side_effect = TimeoutError("private")
            with self.assertLogs("ledgertalk", level="WARNING") as logs:
                fallback = tools.handle_message("晚饭18", TODAY)
            self.assertEqual(fallback["recorded"], [rule])
            self.assertNotIn("private", NL.join(logs.output))

    def test_tool_schemas_match_callable_methods(self):
        specs = agent_tools.tool_specs()
        self.assertEqual(len(specs), 4)
        for spec in specs:
            self.assertTrue(callable(getattr(LedgerTalkTools, spec["name"])))
            self.assertEqual(spec["parameters"]["type"], "object")
            if spec["name"] == "get_summary":
                self.assertEqual(spec["parameters"]["properties"], {})
            else:
                self.assertEqual(spec["parameters"]["required"], ["text"])


class MarkdownAndCLITests(OfflineTest):
    def setUp(self):
        super().setUp()
        self.path = self.dir / "nested" / "ledger.md"

    def run_main(self, *args, inputs=None):
        out, err = io.StringIO(), io.StringIO()
        argv = ["bookkeeping.py", "--ledger", str(self.path)] + list(args)
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(sys, "argv", argv))
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            if inputs is not None:
                stack.enter_context(mock.patch("builtins.input", side_effect=inputs))
            b.main()
        return out.getvalue(), err.getvalue()

    def test_ensure_ledger_initializes_and_preserves(self):
        self.assertEqual(b.ensure_ledger(self.path), self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), b.LEDGER_HEADER)
        self.path.write_text("", encoding="utf-8")
        b.ensure_ledger(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), b.LEDGER_HEADER)
        self.path.write_text("existing content", encoding="utf-8")
        b.ensure_ledger(self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "existing content")

    def test_append_roundtrip_and_failed_atomic_replace(self):
        b.append_entries(self.path, [])
        self.assertFalse(self.path.exists())
        special = entry(note="晚饭|面" + chr(92) + "汤")
        b.append_entries(self.path, [special])
        original = self.path.read_text(encoding="utf-8")
        self.path.write_text(original.rstrip(NL), encoding="utf-8")
        b.append_entries(self.path, [entry(amount="20")])
        rows = b.read_entries(self.path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["note"], special["note"])
        before = self.path.read_bytes()
        with mock.patch.object(b.os, "replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                b.append_entries(self.path, [entry(amount="30")])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])
        b.append_entries(self.path, [entry(amount="40")])
        self.assertEqual(len(b.read_entries(self.path)), 3)
        self.path.write_text("   ", encoding="utf-8")
        b.append_entries(self.path, [entry()])
        self.assertTrue(self.path.read_text(encoding="utf-8").startswith(b.LEDGER_HEADER))

    def test_read_skips_corrupt_rows_and_reports_lines(self):
        self.assertEqual(b.read_entries(self.path), [])
        self.path.parent.mkdir()
        lines = [
            "# ledger",
            "| 日期 | 类型 | 金额(¥) | 分类 | 说明 |",
            "|---|---|---:|---|---|",
            "| 2026-12-29 | 支出 | 18 | 餐饮 | 晚饭 |",
            "| broken |",
            "| 2026-02-30 | 支出 | 18 | 餐饮 | 晚饭 |",
            "| 2026-12-29 | 转账 | 18 | 餐饮 | 晚饭 |",
            "| 2026-12-29 | 支出 | abc | 餐饮 | 晚饭 |",
        ]
        self.path.write_text(NL.join(lines), encoding="utf-8")
        problems = []
        self.assertEqual(len(b.read_entries(self.path, problems)), 1)
        self.assertEqual(problems, [5, 6, 7, 8])

    def test_one_shot_cli(self):
        out, err = self.run_main("--date", "2026-12-01", "生活费100到了")
        self.assertIn("已记录：2026-12-01 收入", out)
        self.assertEqual(err, "")
        out, _ = self.run_main("--date", "2027-01-01", "还剩多少")
        self.assertIn("其中上期结转：¥100.00", out)
        out, _ = self.run_main("--date", "2027-01-01", "明天", "晚饭18")
        self.assertNotIn("已记录：", out)
        self.assertEqual(len(b.read_entries(self.path)), 1)

    def test_cli_default_date_and_no_allowance(self):
        with mock.patch.object(b, "local_today", return_value=TODAY):
            out, _ = self.run_main("晚饭", "18")
        self.assertIn("已记录：2026-12-29 支出", out)
        self.assertIn("本月已花：¥18.00", out)
        before = self.path.read_bytes()
        out, _ = self.run_main("--date", "2026-12-29", "今天没花钱")
        self.assertIn("今天暂无支出", out)
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_cli_date(self):
        with self.assertRaises(SystemExit) as caught:
            self.run_main("--date", "2026-02-30", "晚饭18")
        self.assertEqual(caught.exception.code, 2)
        self.assertFalse(self.path.exists())

    def test_interactive_cli(self):
        for ending in ("QUIT", "exit", "q", EOFError(), KeyboardInterrupt()):
            with self.subTest(ending=repr(ending)),                  mock.patch.object(b, "process_input", side_effect=[OSError("temporary"), None]) as process:
                out, err = self.run_main("--date", "2026-12-29", inputs=["  晚饭18 ", "", ending])
                self.assertEqual(process.call_count, 2)
                self.assertEqual(process.call_args_list[0].args[0], "晚饭18")
                self.assertIn("交互记账模式", out)
                self.assertIn("处理失败：temporary", err)

    def test_cli_file_error_exits_nonzero(self):
        with mock.patch.object(b, "process_input", side_effect=OSError("read only")):
            with self.assertRaises(SystemExit) as caught:
                self.run_main("--date", "2026-12-29", "晚饭18")
        self.assertEqual(caught.exception.code, 1)

    def test_cli_llm_fallback(self):
        os.environ["LLM_API_KEY"] = "test-key"
        self.urlopen.side_effect = TimeoutError()
        out, err = self.run_main("--date", "2026-12-29", "晚饭18")
        self.assertIn("已启用本地规则", err)
        self.assertEqual([e["amount"] for e in b.read_entries(self.path)], [Decimal("18")])

    def test_script_entry_points(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out),              mock.patch.object(sys, "argv", ["bookkeeping.py", "--ledger", str(self.path),
                                            "--date", "2026-12-29", "晚饭18"]):
            runpy.run_path(str(HERE / "bookkeeping.py"), run_name="__main__")
        self.assertIn("已记录", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            runpy.run_path(str(HERE / "agent_tools.py"), run_name="__main__")
        self.assertIn("> 还剩多少", out.getvalue())
        self.assertNotIn("保存账本失败", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            runpy.run_path(str(HERE / "nebius_llm.py"), run_name="__main__")
        self.assertIn("12.53", out.getvalue())

if __name__ == "__main__":
    unittest.main()
