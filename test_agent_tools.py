#!/usr/bin/env python3
"""Smoke tests for the LedgerTalk agent tool layer (no network, no keys)."""

from agent_tools import LedgerTalkTools, tool_specs


def main():
    tools = LedgerTalkTools()
    today = "2026-12-12"

    r = tools.handle_message("生活费3000到了", "2026-12-08")
    assert r["kind"] == "record" and r["summary"]["balance"] == 3000.0, r

    r = tools.handle_message("买零食12.53晚饭18", today)
    assert r["count"] if "count" in r else len(r["recorded"]) == 2, r
    assert r["summary"]["spent"] == 30.53, r

    r = tools.handle_message("退款20，昨天买的零食退了", today)
    assert r["recorded"][0]["type"] == "退款", r
    assert r["summary"]["balance"] == 2989.47, r

    r = tools.handle_message("和室友AA晚饭60，我付了30", today)
    assert r["recorded"][0]["amount"] == "30", r

    r = tools.handle_message("还剩多少", today)
    assert r["kind"] == "query" and r["summary"]["balance"] == 2959.47, r

    r = tools.handle_message("今天没花钱", today)
    assert r["kind"] == "noop", r

    # 回归：试用者同一天按 starter prompts 顺序操作时，
    # “昨天买的零食退了”的退款必须抵扣本期余额。
    same_day = LedgerTalkTools()
    for msg in ["生活费3000到了", "买零食12.53晚饭18",
                "退款20，昨天买的零食退了", "和室友AA晚饭60，我付了30"]:
        r = same_day.handle_message(msg, "2026-12-13")
    r = same_day.handle_message("还剩多少", "2026-12-13")
    assert r["summary"]["refunds"] == 20.0, r
    assert r["summary"]["balance"] == 2959.47, r

    names = {s["name"] for s in tool_specs()}
    assert names == {"parse_transactions", "record_message", "get_summary", "handle_message"}, names

    print("agent_tools smoke tests: ALL PASS")


if __name__ == "__main__":
    main()
