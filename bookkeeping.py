#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 收支小助手：中文口语记账 CLI（Merry Shipmas 项目）。

由 Infinall 上的 Fable 5.2 生成初稿（2026-12-09），贾维斯落地并实测。
解析分两层：优先 LLM（OpenAI 兼容接口，环境变量配置），失败或无 key 时
自动回退到本地规则解析（fallback_parse）。
"""

import argparse
import calendar
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path

LEDGER_HEADER = (
    "| 日期 | 类型 | 金额(¥) | 分类 | 说明 |\n"
    "|---|---|---:|---|---|\n"
)

QUERY_WORDS = (
    "还剩多少", "剩多少钱", "余额多少", "还有多少", "花了多少",
    "已花多少", "支出了多少", "日均多少", "查账", "汇总",
)

CATEGORY_KEYWORDS = {
    "餐饮": (
        "早饭", "早餐", "午饭", "午餐", "晚饭", "晚餐", "夜宵",
        "零食", "奶茶", "咖啡", "饮料", "吃饭", "外卖", "餐费",
    ),
    "交通": ("打车", "滴滴", "地铁", "公交", "出租车", "高铁", "火车票", "车费"),
    "通讯": ("话费", "流量", "宽带", "手机费"),
    "订阅": (
        "订阅", "会员", "模型", "谷歌模型", "openai", "chatgpt",
        "claude", "netflix", "spotify", "网盘",
    ),
    "学习": ("买书", "书籍", "教材", "课程", "学费", "培训"),
    "生活": ("理发", "剪头发", "日用品", "洗衣", "房租", "水费", "电费"),
}

TRIGGERS = sorted(
    {word for words in CATEGORY_KEYWORDS.values() for word in words},
    key=len,
    reverse=True,
)

AMOUNT_PATTERN = r"(?P<amount>\d+(?:\.\d{1,2})?)"
TRIGGER_PATTERN = "|".join(re.escape(word) for word in TRIGGERS)
EXPENSE_RE = re.compile(
    rf"(?P<keyword>{TRIGGER_PATTERN})(?P<middle>[^\d，,。；;]{{0,12}}?){AMOUNT_PATTERN}"
)


def parse_date(value):
    """解析 YYYY-MM-DD 日期。"""
    if isinstance(value, dt.date):
        return value
    return dt.datetime.strptime(value, "%Y-%m-%d").date()


def resolve_entry_date(text, today):
    """从口语中识别今天、昨天及月日。"""
    today = parse_date(today)

    if "前天" in text:
        return today - dt.timedelta(days=2)
    if "昨天" in text:
        return today - dt.timedelta(days=1)
    if "明天" in text:
        return today + dt.timedelta(days=1)

    full_date = re.search(r"(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})日?", text)
    if full_date:
        try:
            return dt.date(
                int(full_date.group(1)),
                int(full_date.group(2)),
                int(full_date.group(3)),
            )
        except ValueError:
            pass

    month_day = re.search(r"(\d{1,2})月(\d{1,2})日?", text)
    if month_day:
        try:
            return dt.date(today.year, int(month_day.group(1)), int(month_day.group(2)))
        except ValueError:
            pass

    return today


def decimal_amount(value):
    """金额统一保留最多两位小数。"""
    amount = Decimal(str(value))
    if amount < 0:
        amount = -amount
    return amount.quantize(Decimal("0.01"))


def amount_text(value):
    amount = decimal_amount(value)
    return format(amount, "f").rstrip("0").rstrip(".") or "0"


def classify(text):
    lowered = text.lower()

    # 生活费优先按收入分类，避免被其他词干扰。
    if "生活费" in lowered:
        return "生活费"

    for category, keywords in CATEGORY_KEYWORDS.items():
        if any(keyword.lower() in lowered for keyword in keywords):
            return category

    return "其他"


def clean_note(text):
    note = re.sub(r"\s+", " ", text).strip(" ，,。；;")
    return note or "未备注"


def make_entry(date_value, entry_type, amount, category, note):
    return {
        "date": parse_date(date_value).isoformat(),
        "type": entry_type,
        "amount": amount_text(amount),
        "category": category or "其他",
        "note": clean_note(note),
    }


def fallback_parse(text, today=None):
    """无 LLM 时使用关键词与正则解析常见中文账单。"""
    today = parse_date(today or dt.date.today())
    raw = text.strip()

    if not raw or re.search(r"(没花钱|没有花钱|没消费|零支出)", raw):
        return []

    entry_date = resolve_entry_date(raw, today)

    # AA 制只记录“我付了”的金额，不记录账单总额。
    aa_match = re.search(
        r"(?:我付了|我出了|我支付了)\s*(\d+(?:\.\d{1,2})?)",
        raw,
    )
    if ("AA" in raw.upper() or "aa" in raw) and aa_match:
        return [
            make_entry(
                entry_date,
                "支出",
                aa_match.group(1),
                classify(raw),
                raw,
            )
        ]

    # 退款是冲销支出，分类可从后文原消费描述中判断。
    if "退款" in raw or "退了" in raw or "退回" in raw:
        refund_match = re.search(
            r"(?:退款|退回|退了)\D{0,6}?(\d+(?:\.\d{1,2})?)",
            raw,
        )
        if not refund_match:
            refund_match = re.search(
                r"(\d+(?:\.\d{1,2})?)\s*(?:元|块)?[^，,。；;]{0,8}(?:退了|退款|退回)",
                raw,
            )
        if refund_match:
            # “昨天买的…退了”里昨天是购买日，退款是今天到账；
            # 若按购买日记账，退款会落到本期生活费开始之前而不抵扣。
            refund_date = today if re.search(
                r"(昨天|前天|上周|上个月).{0,6}(买|购|下单|消费)", raw
            ) else entry_date
            return [
                make_entry(
                    refund_date,
                    "退款",
                    refund_match.group(1),
                    classify(raw),
                    raw,
                )
            ]

    # “收入”与“生活费到账”按收入处理。
    income_match = re.search(
        r"(?:生活费|收入|工资|奖金|到账|入账)\D{0,8}?(\d+(?:\.\d{1,2})?)",
        raw,
    )
    if not income_match:
        income_match = re.search(
            r"(\d+(?:\.\d{1,2})?)\s*(?:元|块)?\D{0,5}?(?:到账|入账)",
            raw,
        )

    if income_match and (
        "收入" in raw
        or "生活费" in raw
        or "工资" in raw
        or "奖金" in raw
        or "到账" in raw
        or "入账" in raw
    ):
        category = "生活费" if ("生活费" in raw or raw.startswith("收入")) else classify(raw)
        return [
            make_entry(
                entry_date,
                "收入",
                income_match.group(1),
                category,
                raw,
            )
        ]

    entries = []

    # 按“关键词 + 金额”扫描，可从一句话拆出多笔。
    for match in EXPENSE_RE.finditer(raw):
        keyword = match.group("keyword")
        amount = match.group("amount")
        category = classify(keyword)

        segment_end = match.end()
        next_separator = re.search(r"[，,。；;]", raw[segment_end:])
        if next_separator:
            segment_end += next_separator.start()

        segment_start = match.start()
        previous_separator = max(
            raw.rfind("，", 0, segment_start),
            raw.rfind(",", 0, segment_start),
            raw.rfind("。", 0, segment_start),
            raw.rfind("；", 0, segment_start),
            raw.rfind(";", 0, segment_start),
        )
        note = raw[previous_separator + 1:segment_end].strip() or keyword

        entries.append(
            make_entry(entry_date, "支出", amount, category, note)
        )

    if entries:
        return entries

    # 最后兜底：明确“支出/花了/支付”后跟金额。
    generic_match = re.search(
        r"(?:支出|花了|花|支付|付了|消费)\D{0,12}?(\d+(?:\.\d{1,2})?)",
        raw,
    )
    if generic_match:
        return [
            make_entry(
                entry_date,
                "支出",
                generic_match.group(1),
                classify(raw),
                raw,
            )
        ]

    return []


def build_system_prompt(today):
    return f"""
你是一个严格的中文记账解析器。今天日期是 {today.isoformat()}。
你只能返回 JSON 数组，不要返回 Markdown、代码围栏、解释或其他文本。

每一项格式必须是：
{{"date":"YYYY-MM-DD","type":"收入或支出或退款","amount":数字,"category":"分类","note":"简短说明"}}

规则：
1. 一条消息可能包含多笔交易，必须拆成多个数组元素。
2. type 只能是“收入”“支出”“退款”。
3. 退款用于冲销原支出，type 必须是“退款”；汇总时抵扣支出，不能当成新收入。
4. AA 制只记录用户明确说“我付了 X”“我出了 X”的 X，不记录整单金额。
5. “今天”“昨天”“前天”按今天 {today.isoformat()} 换算。
6. “12月10日”等缺少年份的日期，默认使用今天所在年份。
7. 元、块、人民币视为同一种货币，amount 只填数字。
8. 没有金额或明确表示没花钱，例如“今天没花钱”，返回 []。
9. 建议分类：餐饮、交通、通讯、订阅、学习、生活、生活费、工资、其他。
10. 生活费到账属于收入，category 填“生活费”。
11. 早饭、午饭、晚饭、零食、奶茶属于餐饮；打车、滴滴、地铁属于交通；
    话费属于通讯；模型月费或会员属于订阅；买书属于学习；理发属于生活。
12. 不得猜测未出现的金额，不得输出 JSON 数组以外的内容。
""".strip()


def extract_json_array(content):
    content = content.strip()
    content = re.sub(r"^```(?:json)?\s*", "", content, flags=re.I)
    content = re.sub(r"\s*```$", "", content)

    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\[[\s\S]*\]", content)
        if not match:
            raise ValueError("LLM 未返回 JSON 数组")
        data = json.loads(match.group(0))

    if not isinstance(data, list):
        raise ValueError("LLM 返回值不是数组")
    return data


def normalize_llm_entries(data, today):
    valid_types = {"收入", "支出", "退款"}
    entries = []

    for item in data:
        if not isinstance(item, dict):
            continue

        entry_type = str(item.get("type", "")).strip()
        if entry_type not in valid_types:
            continue

        try:
            amount = decimal_amount(item.get("amount"))
            if amount <= 0:
                continue
            entry_date = parse_date(item.get("date", today.isoformat()))
        except (ValueError, TypeError, InvalidOperation):
            continue

        category = str(item.get("category") or "其他").strip()
        note = str(item.get("note") or category).strip()

        entries.append(
            make_entry(entry_date, entry_type, amount, category, note)
        )

    return entries


def llm_parse(text, today):
    """调用 OpenAI 兼容的 chat/completions 接口。"""
    api_key = os.getenv("LLM_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未配置 LLM_API_KEY")

    base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").strip()
    model = os.getenv("LLM_MODEL", "gpt-4o-mini").strip()
    endpoint = base_url.rstrip("/") + "/chat/completions"

    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": build_system_prompt(today)},
            {"role": "user", "content": text},
        ],
    }

    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LLM HTTP {exc.code}: {body[:200]}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"LLM 请求失败: {exc}") from exc

    try:
        content = result["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("LLM 响应格式无效") from exc

    return normalize_llm_entries(extract_json_array(content), today)


def parse_transactions(text, today):
    """优先使用 LLM，失败时自动回退到本地规则。"""
    if os.getenv("LLM_API_KEY", "").strip():
        try:
            return llm_parse(text, today)
        except Exception as exc:
            print(f"LLM 解析失败，已启用本地规则：{exc}", file=sys.stderr)

    return fallback_parse(text, today)


def ensure_ledger(path):
    ledger = Path(path)
    ledger.parent.mkdir(parents=True, exist_ok=True)

    if not ledger.exists() or ledger.stat().st_size == 0:
        ledger.write_text(LEDGER_HEADER, encoding="utf-8")

    return ledger


def escape_cell(value):
    return str(value).replace("|", r"\|").replace("\n", " ").strip()


def append_entries(path, entries):
    ledger = ensure_ledger(path)

    with ledger.open("a", encoding="utf-8") as file:
        for item in entries:
            file.write(
                "| {date} | {type} | {amount} | {category} | {note} |\n".format(
                    date=escape_cell(item["date"]),
                    type=escape_cell(item["type"]),
                    amount=escape_cell(amount_text(item["amount"])),
                    category=escape_cell(item["category"]),
                    note=escape_cell(item["note"]),
                )
            )


def split_markdown_row(line):
    content = line.strip().strip("|")
    return [cell.replace(r"\|", "|").strip() for cell in re.split(r"(?<!\\)\|", content)]


def read_entries(path):
    ledger = ensure_ledger(path)
    entries = []

    for line in ledger.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue

        cells = split_markdown_row(line)
        if len(cells) != 5 or cells[0] in {"日期", "---"} or set(cells[0]) == {"-"}:
            continue

        try:
            entry_date = parse_date(cells[0])
            entry_type = cells[1]
            amount = decimal_amount(cells[2])
        except (ValueError, InvalidOperation):
            continue

        if entry_type not in {"收入", "支出", "退款"}:
            continue

        entries.append(
            {
                "date": entry_date,
                "type": entry_type,
                "amount": amount,
                "category": cells[3],
                "note": cells[4],
            }
        )

    return entries


def add_one_month(date_value):
    if date_value.month == 12:
        year, month = date_value.year + 1, 1
    else:
        year, month = date_value.year, date_value.month + 1

    day = min(date_value.day, calendar.monthrange(year, month)[1])
    return dt.date(year, month, day)


def calculate_summary(entries, today):
    today = parse_date(today)
    starts = [
        item["date"]
        for item in entries
        if item["type"] == "收入"
        and item["category"] == "生活费"
        and item["date"] <= today
    ]

    if not starts:
        return None

    start = max(starts)
    end = add_one_month(start)
    period_entries = [item for item in entries if start <= item["date"] < end]

    income = sum(
        (item["amount"] for item in period_entries if item["type"] == "收入"),
        Decimal("0"),
    )
    spent = sum(
        (item["amount"] for item in period_entries if item["type"] == "支出"),
        Decimal("0"),
    )
    refunds = sum(
        (item["amount"] for item in period_entries if item["type"] == "退款"),
        Decimal("0"),
    )

    balance = income - spent + refunds
    days_left = max((end - today).days, 0)
    daily = balance / Decimal(days_left) if days_left else Decimal("0")

    return {
        "start": start,
        "end": end,
        "income": income,
        "spent": spent,
        "refunds": refunds,
        "balance": balance,
        "days_left": days_left,
        "daily": daily,
    }


def print_summary(path, today):
    summary = calculate_summary(read_entries(path), today)

    if summary is None:
        print("尚未找到“生活费”收入，无法确定本期。")
        return

    print(f"本期：{summary['start']} 至 {summary['end']}（不含结束日）")
    print(f"本期收入：¥{summary['income']:.2f}")
    print(f"已花：¥{summary['spent']:.2f}")
    print(f"退款：¥{summary['refunds']:.2f}")
    print(f"剩余：¥{summary['balance']:.2f}")
    print(f"距下期：{summary['days_left']} 天")
    print(f"日均可用：¥{summary['daily']:.2f}")


def is_query(text):
    return any(word in text for word in QUERY_WORDS)


def process_input(text, ledger_path, today):
    text = text.strip()
    if not text:
        return

    if is_query(text):
        print_summary(ledger_path, today)
        return

    entries = parse_transactions(text, today)
    if not entries:
        print("今天暂无支出，未写入账本。")
        return

    append_entries(ledger_path, entries)

    for item in entries:
        print(
            f"已记录：{item['date']} {item['type']} "
            f"¥{amount_text(item['amount'])} {item['category']}｜{item['note']}"
        )

    print_summary(ledger_path, today)


def build_arg_parser():
    parser = argparse.ArgumentParser(description="中文口语记账 CLI")
    parser.add_argument("text", nargs="*", help="要解析的中文账单")
    parser.add_argument("--ledger", default="ledger.md", help="账本文件，默认 ledger.md")
    parser.add_argument(
        "--date",
        default=dt.date.today().isoformat(),
        help="默认今天日期，格式 YYYY-MM-DD",
    )
    return parser


def main():
    parser = build_arg_parser()
    args = parser.parse_args()

    try:
        today = parse_date(args.date)
    except ValueError:
        parser.error("--date 必须是 YYYY-MM-DD 格式")
        return

    try:
        ensure_ledger(args.ledger)

        if args.text:
            process_input(" ".join(args.text), args.ledger, today)
            return

        print("进入交互记账模式。输入 quit、exit 或 q 退出。")
        while True:
            try:
                text = input("记账> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if text.lower() in {"quit", "exit", "q"}:
                break

            try:
                process_input(text, args.ledger, today)
            except Exception as exc:
                print(f"处理失败：{exc}", file=sys.stderr)

    except OSError as exc:
        print(f"账本文件操作失败：{exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
