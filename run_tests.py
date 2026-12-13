#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 20 条测试用例跑 bookkeeping.fallback_parse 并打分（默认日期 2026-12-08）。"""

from decimal import Decimal

from bookkeeping import fallback_parse

DEFAULT_DATE = "2026-12-08"

TEST_CASES = [
    {"input": "收入3000", "expected": [{"type": "收入", "amount": "3000", "category": "生活费"}]},
    {"input": "早饭10元", "expected": [{"type": "支出", "amount": "10", "category": "餐饮"}]},
    {"input": "午饭10元", "expected": [{"type": "支出", "amount": "10", "category": "餐饮"}]},
    {"input": "谷歌模型支出一个月29.96", "expected": [{"type": "支出", "amount": "29.96", "category": "订阅"}]},
    {"input": "买零食12.53晚饭18", "expected": [
        {"type": "支出", "amount": "12.53", "category": "餐饮"},
        {"type": "支出", "amount": "18", "category": "餐饮"},
    ]},
    {"input": "午饭25，打车18", "expected": [
        {"type": "支出", "amount": "25", "category": "餐饮"},
        {"type": "支出", "amount": "18", "category": "交通"},
    ]},
    {"input": "滴滴18.5", "expected": [{"type": "支出", "amount": "18.5", "category": "交通"}]},
    {"input": "早饭8午饭12晚饭20", "expected": [
        {"type": "支出", "amount": "8", "category": "餐饮"},
        {"type": "支出", "amount": "12", "category": "餐饮"},
        {"type": "支出", "amount": "20", "category": "餐饮"},
    ]},
    {"input": "买了杯奶茶15", "expected": [{"type": "支出", "amount": "15", "category": "餐饮"}]},
    {"input": "昨天晚饭30", "expected": [
        {"date": "2026-12-07", "type": "支出", "amount": "30", "category": "餐饮"},
    ]},
    {"input": "充话费50", "expected": [{"type": "支出", "amount": "50", "category": "通讯"}]},
    {"input": "退款20，昨天买的零食退了", "expected": [{"type": "退款", "amount": "20", "category": "餐饮"}]},
    {"input": "和室友AA晚饭60，我付了30", "expected": [{"type": "支出", "amount": "30", "category": "餐饮"}]},
    {"input": "地铁4块", "expected": [{"type": "支出", "amount": "4", "category": "交通"}]},
    {"input": "买书68", "expected": [{"type": "支出", "amount": "68", "category": "学习"}]},
    {"input": "生活费3000到了", "expected": [{"type": "收入", "amount": "3000", "category": "生活费"}]},
    {"input": "晚饭18.8，零食6.5", "expected": [
        {"type": "支出", "amount": "18.8", "category": "餐饮"},
        {"type": "支出", "amount": "6.5", "category": "餐饮"},
    ]},
    {"input": "今天没花钱", "expected": []},
    {"input": "剪头发35", "expected": [{"type": "支出", "amount": "35", "category": "生活"}]},
    {"input": "12月10日午饭22", "expected": [
        {"date": "2026-12-10", "type": "支出", "amount": "22", "category": "餐饮"},
    ]},
]


def same_amount(actual, expected):
    try:
        return Decimal(str(actual)) == Decimal(str(expected))
    except Exception:
        return False


def compare_entries(actual, expected):
    errors = []
    if len(actual) != len(expected):
        errors.append(f"条目数：期望 {len(expected)}，实际 {len(actual)}")
        return errors
    for index, (actual_item, expected_item) in enumerate(zip(actual, expected), start=1):
        for key, expected_value in expected_item.items():
            actual_value = actual_item.get(key)
            matched = same_amount(actual_value, expected_value) if key == "amount" else actual_value == expected_value
            if not matched:
                errors.append(f"第 {index} 笔 {key}：期望 {expected_value!r}，实际 {actual_value!r}")
    return errors


def main():
    passed = 0
    for number, case in enumerate(TEST_CASES, start=1):
        try:
            actual = fallback_parse(case["input"], DEFAULT_DATE)
            errors = compare_entries(actual, case["expected"])
        except Exception as exc:
            errors = [f"运行异常：{type(exc).__name__}: {exc}"]
            actual = None
        if not errors:
            passed += 1
            print(f"{number:02d} PASS｜{case['input']}")
        else:
            print(f"{number:02d} FAIL｜{case['input']}")
            for error in errors:
                print(f"         {error}")
            print(f"         实际结果：{actual!r}")
    total = len(TEST_CASES)
    rate = passed / total * 100 if total else 0
    print("-" * 60)
    print(f"通过：{passed}/{total}")
    print(f"总通过率：{rate:.1f}%")
    raise SystemExit(0 if passed == total else 1)


if __name__ == "__main__":
    main()
