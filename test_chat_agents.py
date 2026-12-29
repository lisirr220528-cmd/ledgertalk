#!/usr/bin/env python3
"""Offline tests for local and Agentverse chat agents."""

import asyncio
import contextlib
import copy
import datetime as dt
import importlib
import inspect
import json
import urllib.error
import urllib.parse
import urllib.request
import io
import os
import runpy
import sys
import tempfile
import types
import unittest
from collections import defaultdict, deque
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import test_coverage as common

try:
    import uagents
except ImportError:
    uagents = None


_module_tmp = None
_module_patches = contextlib.ExitStack()
local_agent = None
hosted_agent = None


def setUpModule():
    global _module_tmp, local_agent, hosted_agent
    if uagents is None:
        raise unittest.SkipTest("uagents not installed")
    _module_tmp = tempfile.TemporaryDirectory()
    previous = os.getcwd()
    async def no_publish(self, manifest):
        return None

    _module_patches.enter_context(mock.patch.object(uagents.Agent, "publish_manifest", no_publish))
    try:
        os.chdir(_module_tmp.name)
        with mock.patch.dict(os.environ, {
            "AGENT_SEED_PHRASE": "coverage-test-seed-only-not-production",
            "LEDGERTALK_DB": os.path.join(_module_tmp.name, "import.sqlite3"),
        }):
            local_agent = importlib.import_module("agent")
            hosted_agent = importlib.import_module("agentverse_paste")
    finally:
        os.chdir(previous)


def tearDownModule():
    _module_patches.close()
    if local_agent is not None:
        local_agent.store.close()
    if _module_tmp is not None:
        _module_tmp.cleanup()


class MemoryStorage:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return copy.deepcopy(self.data.get(key))

    def set(self, key, value):
        self.data[key] = copy.deepcopy(value)


class Context:
    def __init__(self):
        self.sent = []
        self.logger = mock.Mock()
        self.storage = MemoryStorage()

    async def send(self, recipient, message):
        self.sent.append((recipient, message))


class ChatAgentMixin:
    hosted = False

    def setUp(self):
        super().setUp()
        self.m = hosted_agent if self.hosted else local_agent
        self.ctx = Context()
        recent = {} if self.hosted else defaultdict(deque)
        patcher = mock.patch.object(self.m, "_recent", recent)
        patcher.start()
        self.addCleanup(patcher.stop)
        if not self.hosted:
            self.store = common.LedgerStore(self.dir / "agent.sqlite3")
            self.addCleanup(self.store.close)
            for name, value in (("store", self.store), ("_ledgers", {})):
                p = mock.patch.object(self.m, name, value)
                p.start()
                self.addCleanup(p.stop)

    def message(self, *parts, stamp=None, msg_id=None):
        from uuid import uuid4
        m = self.m
        return m.ChatMessage(
            timestamp=stamp if stamp is not None else dt.datetime.now(dt.timezone.utc),
            msg_id=msg_id or uuid4(),
            content=[m.TextContent(type="text", text=p) for p in parts],
        )

    def call(self, name, sender, msg):
        handler = inspect.unwrap(getattr(self.m, name))
        return asyncio.run(handler(self.ctx, sender, msg))

    def send(self, *parts, sender="alice", stamp=None, msg_id=None):
        msg = self.message(*parts, stamp=stamp, msg_id=msg_id)
        self.ctx.sent.clear()
        self.call("handle_message", sender, msg)
        self.assertEqual(len(self.ctx.sent), 2)
        ack_to, ack = self.ctx.sent[0]
        reply_to, reply = self.ctx.sent[1]
        self.assertEqual(ack_to, sender)
        self.assertEqual(reply_to, sender)
        self.assertIsInstance(ack, self.m.ChatAcknowledgement)
        self.assertEqual(ack.acknowledged_msg_id, msg.msg_id)
        self.assertIsInstance(reply, self.m.ChatMessage)
        self.assertIsInstance(reply.content[-1], self.m.EndSessionContent)
        return "".join(c.text for c in reply.content if isinstance(c, self.m.TextContent))

    def entries(self, sender="alice"):
        if self.hosted:
            return self.ctx.storage.get("ledger:" + sender) or []
        return self.store.load_entries(sender)

    def test_record_query_duplicate_and_isolation(self):
        first = self.message("生活费1000到了", "晚饭20")
        self.call("handle_message", "alice", first)
        original = self.ctx.sent[-1][1].content[0].text
        self.assertIn("已记录", original)
        self.assertEqual([e["amount"] for e in self.entries()], ["1000", "20"])
        duplicate = self.send("生活费1000到了", "晚饭20", msg_id=first.msg_id)
        self.assertEqual(duplicate, original)
        self.assertEqual(len(self.entries()), 2)
        self.assertIn("剩余 ¥980.00", self.send("还剩多少"))
        self.assertIn("还没有生活费收入记录", self.send("还剩多少", sender="bob"))
        self.assertEqual(self.entries("bob"), [])
        self.send("奶茶5", sender="bob", msg_id=first.msg_id)
        self.assertEqual([e["amount"] for e in self.entries("bob")], ["5"])

    def test_empty_and_nontext_messages(self):
        self.assertIn("Hi, I'm LedgerTalk", self.send("   "))
        msg = self.message()
        self.ctx.sent.clear()
        self.call("handle_message", "alice", msg)
        self.assertIn("Hi, I'm LedgerTalk", self.ctx.sent[-1][1].content[0].text)
        self.assertEqual(self.entries(), [])

    def test_oversized_messages(self):
        limit = common.b.MAX_MESSAGE_CHARS
        for size in (limit + 1, limit * 2 + 1):
            with self.subTest(size=size):
                self.assertIn("消息太长", self.send("饭" * size))
        self.assertEqual(self.entries(), [])

    def test_stale_timestamp_boundaries(self):
        class FrozenDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return FrozenDateTime(2026, 12, 29, 12, 0, tzinfo=dt.timezone.utc)

        now = FrozenDateTime.now()
        with mock.patch.object(self.m, "datetime", FrozenDateTime):
            cases = [
                (now, False),
                (now - dt.timedelta(days=7), False),
                (now - dt.timedelta(days=7, seconds=1), True),
                ((now - dt.timedelta(days=8)).replace(tzinfo=None), True),
                (now + dt.timedelta(hours=1), False),
                (None, False),
                ("2020-01-01", False),
            ]
            for stamp, expected in cases:
                with self.subTest(stamp=stamp):
                    self.assertEqual(self.m.is_stale(types.SimpleNamespace(timestamp=stamp)), expected)
            self.assertFalse(self.m.is_stale(object()))
        stale = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=8)
        self.assertIn("超过 7 天", self.send("晚饭18", stamp=stale))
        self.assertEqual(self.entries(), [])

    def test_sliding_rate_limit(self):
        m = self.m
        for _ in range(m.RATE_LIMIT_MESSAGES):
            self.assertFalse(m.rate_limited("alice", now=100))
        self.assertTrue(m.rate_limited("alice", now=100 + m.RATE_LIMIT_WINDOW_SECONDS))
        self.assertFalse(m.rate_limited("bob", now=100))
        self.assertFalse(m.rate_limited("alice", now=100 + m.RATE_LIMIT_WINDOW_SECONDS + 0.1))
        import time
        with mock.patch.object(time, "monotonic", return_value=1000):
            self.assertFalse(m.rate_limited("carol"))
        self.assertEqual(len(m._recent["carol"]), 1)

    def test_rate_limited_handler_does_not_record(self):
        with mock.patch.object(self.m, "RATE_LIMIT_MESSAGES", 2):
            self.send("晚饭18")
            self.send("你好")
            self.assertIn("消息太频繁", self.send("奶茶5"))
            self.assertIn("已记录", self.send("奶茶5", sender="bob"))
        self.assertEqual(len(self.entries()), 1)

    def test_rejected_and_unrecognized_messages(self):
        self.send("晚饭-18")
        self.assertIn("没识别到金额", self.send("你好"))
        self.assertEqual(self.entries(), [])

    def test_acknowledgement_has_no_reply(self):
        ack = self.m.ChatAcknowledgement(
            timestamp=dt.datetime.now(dt.timezone.utc),
            acknowledged_msg_id=self.message().msg_id)
        self.assertIsNone(self.call("handle_ack", "alice", ack))
        self.assertEqual(self.ctx.sent, [])

    def test_storage_error_is_reported_without_private_logs(self):
        if self.hosted:
            patcher = mock.patch.object(self.ctx.storage, "set", side_effect=OSError("private financial text"))
        else:
            patcher = mock.patch.object(self.m, "tools_for", side_effect=OSError("private financial text"))
        sender = "private-sender-address"
        with patcher:
            reply = self.send("晚饭18", sender=sender)
        self.assertIn("记账时出了点问题", reply)
        self.ctx.logger.error.assert_called_once()
        logs = repr(self.ctx.logger.mock_calls)
        self.assertIn("OSError", logs)
        self.assertNotIn("private financial text", logs)
        self.assertNotIn(sender, logs)
        self.assertNotIn("晚饭18", logs)
        self.assertEqual(self.entries(sender), [])


@unittest.skipIf(uagents is None, "uagents not installed")
class LocalChatAgentTests(ChatAgentMixin, common.OfflineTest):
    def test_seed_validation(self):
        for seed in ("", "  ", self.m.DEV_SEED, " " + self.m.DEV_SEED + " "):
            os.environ["AGENT_SEED_PHRASE"] = seed
            with self.subTest(seed=seed), self.assertRaises(SystemExit):
                self.m.load_seed()
        os.environ["AGENT_SEED_PHRASE"] = "  my-private-test-seed  "
        self.assertEqual(self.m.load_seed(), "my-private-test-seed")

    def test_tools_are_cached_per_sender(self):
        self.assertIs(self.m.tools_for("alice"), self.m.tools_for("alice"))
        self.assertIsNot(self.m.tools_for("alice"), self.m.tools_for("bob"))

    def test_collect_text_joins_only_text(self):
        m = self.m
        msg = types.SimpleNamespace(content=[
            m.TextContent(type="text", text=" 晚饭18 "),
            m.EndSessionContent(type="end-session"),
            m.TextContent(type="text", text="奶茶5 "),
        ])
        self.assertEqual(m.collect_text(msg), "晚饭18 " + common.NL + "奶茶5")

    def test_save_failure_can_be_retried(self):
        msg = self.message("晚饭18")
        with mock.patch.object(self.store, "append", side_effect=OSError("full")):
            with self.assertLogs("ledgertalk", level="ERROR"):
                self.assertIn("保存账本失败", self.send("晚饭18", msg_id=msg.msg_id))
        self.assertIn("已记录", self.send("晚饭18", msg_id=msg.msg_id))
        self.assertEqual(len(self.entries()), 1)

    def test_main_starts_agent(self):
        fake = mock.Mock()
        original = self.m.store
        created = []

        def make_store(path):
            store = common.LedgerStore(path)
            created.append(store)
            return store

        with mock.patch.object(uagents, "Agent", return_value=fake) as factory,              mock.patch.object(sys.modules["agent"], "store", original),              mock.patch("ledger_store.LedgerStore", side_effect=make_store),              mock.patch.dict(os.environ, {
                 "AGENT_SEED_PHRASE": "coverage-test-seed-only-not-production",
                 "LEDGERTALK_DB": str(self.dir / "main.sqlite3"),
                 "AGENT_PORT": "8123",
             }):
            try:
                runpy.run_path(str(HERE / "agent.py"), run_name="__main__")
            finally:
                for store in created:
                    store.close()
        fake.run.assert_called_once_with()
        fake.include.assert_called_once()
        self.assertEqual(factory.call_args.kwargs["port"], 8123)


@unittest.skipIf(uagents is None, "uagents not installed")
class HostedChatAgentTests(ChatAgentMixin, common.OfflineTest):
    hosted = True

    def test_error_retry_and_duplicate_priority(self):
        msg = self.message("晚饭18")
        with mock.patch.object(self.ctx.storage, "set", side_effect=OSError("full")):
            self.send("晚饭18", msg_id=msg.msg_id)
        self.assertIsNone(self.ctx.storage.get("processed:alice"))
        original = self.send("晚饭18", msg_id=msg.msg_id)
        self.assertIn("已记录", original)
        with mock.patch.object(self.m, "rate_limited", return_value=True) as limited:
            self.assertEqual(self.send("晚饭18", msg_id=msg.msg_id), original)
            limited.assert_not_called()
        self.assertEqual(len(self.entries()), 1)

    def test_processed_message_history_is_bounded(self):
        seen = {"old-" + str(i): "reply" for i in range(self.m.MAX_STORED_IDS)}
        self.ctx.storage.set("processed:alice", seen)
        msg = self.message("晚饭18")
        self.send("晚饭18", msg_id=msg.msg_id)
        stored = self.ctx.storage.get("processed:alice")
        self.assertEqual(len(stored), self.m.MAX_STORED_IDS)
        self.assertNotIn("old-0", stored)
        self.assertIn("old-1", stored)
        self.assertIn(str(msg.msg_id), stored)

    def test_text_handler_capacity_and_queries(self):
        m = self.m
        entries = []
        reply, result, changed = m.handle_text(entries, None)
        self.assertIn("Hi, I'm LedgerTalk", reply)
        self.assertFalse(changed)
        with mock.patch.object(m, "MAX_ENTRIES_PER_LEDGER", 1):
            _, entries, changed = m.handle_text(entries, "晚饭18", common.TODAY)
            self.assertTrue(changed)
            reply, result, changed = m.handle_text(entries, "奶茶5", common.TODAY)
            self.assertIn("上限", reply)
            self.assertFalse(changed)
            self.assertIs(result, entries)
        reply, _, changed = m.handle_text([], "晚饭18，还剩多少", common.TODAY)
        self.assertTrue(changed)
        self.assertIn("本月已花 ¥18.00", reply)
        _, entries, _ = m.handle_text([], "生活费100到了", dt.date(2026, 11, 1))
        reply, _, changed = m.handle_text(entries, "还剩多少", common.TODAY)
        self.assertFalse(changed)
        self.assertIn("含上期结转 ¥100.00", reply)


def hosted_llm_dependencies(test):
    # The hosted agent never calls an LLM. Its copied, unused LLM helpers
    # currently omit these standard-library imports; supply them only to
    # exercise the copied parsing and validation code offline.
    for name, module in (("json", json), ("sys", sys), ("urllib", urllib)):
        if not hasattr(hosted_agent, name):
            patcher = mock.patch.object(hosted_agent, name, module, create=True)
            patcher.start()
            test.addCleanup(patcher.stop)

if uagents is not None:
    class HostedParserTests(common.ParserEdgeTests):
        def setUp(self):
            super().setUp()
            hosted_llm_dependencies(self)

    # The hosted module is imported in setUpModule, after test discovery.
    def _resolve_hosted(self):
        return hosted_agent

    HostedParserTests.module = property(_resolve_hosted)


    class HostedHelperTests(common.OfflineTest):
        def setUp(self):
            super().setUp()
            hosted_llm_dependencies(self)

        def test_classification_and_prompt(self):
            self.assertEqual(hosted_agent.classify("生活费"), "生活费")

        def test_llm_wrapper_fallback(self):
            m = hosted_agent
            os.environ["LLM_API_KEY"] = "test-key"
            rules = m.fallback_parse("晚饭18", common.TODAY)
            with mock.patch.object(m, "llm_parse", return_value=[dict(rules[0], note="面食")]) as llm:
                self.assertEqual(m.parse_transactions("晚饭18", common.TODAY)[0]["note"], "面食")
                llm.reset_mock()
                self.assertEqual(m.parse_transactions("你好", common.TODAY), [])
                llm.assert_not_called()
            with mock.patch.object(m, "llm_parse", side_effect=TimeoutError()):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(m.parse_transactions("晚饭18", common.TODAY), rules)
                self.assertIn("TimeoutError", err.getvalue())

        def test_helpers(self):
            m = hosted_agent
            self.assertIn(common.TODAY.isoformat(), m.build_system_prompt(common.TODAY))
            self.assertEqual(m.classify("午饭20"), "餐饮")
            self.assertEqual(m.classify("未知物品"), "其他")
            for url in ("https://example.com", "http://localhost:1234"):
                m._check_base_url(url)
            with self.assertRaises(RuntimeError):
                m._check_base_url("http://example.com")

        def test_http_helper_with_mocked_transport(self):
            import io as _io
            m = hosted_agent
            body = common.http_response(common.completion([{"type": "支出", "amount": 18}]))
            os.environ["LLM_API_KEY"] = "test-key"
            self.urlopen.side_effect = [body]
            self.assertEqual(m.llm_parse("晚饭18", common.TODAY)[0]["amount"], "18")
            body.close()
            import urllib.error
            failures = [
                urllib.error.HTTPError("https://example.invalid", 500, "error", {}, None),
                TimeoutError(),
            ]
            for failure in failures:
                self.urlopen.side_effect = failure
                with self.assertRaises(RuntimeError):
                    m.llm_parse("晚饭18", common.TODAY)
            self.urlopen.side_effect = None
            with _io.BytesIO(b"{}") as stream:
                self.urlopen.return_value = stream
                with self.assertRaisesRegex(RuntimeError, "响应格式无效"):
                    m.llm_parse("晚饭18", common.TODAY)
            os.environ["LLM_API_KEY"] = ""
            with self.assertRaisesRegex(RuntimeError, "LLM_API_KEY"):
                m.llm_parse("晚饭18", common.TODAY)


if __name__ == "__main__":
    unittest.main()
