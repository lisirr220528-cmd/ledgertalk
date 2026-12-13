"""LedgerTalk - Agentverse hosted agent. Hire it to keep your books in
plain Chinese: send 买零食12.53晚饭18, it splits/categorises/records
entries and reports remaining monthly budget + daily allowance.
Ask 还剩多少 anytime. Local deterministic parser, no LLM key needed.
Per-hirer ledgers persist in ctx.storage."""
import calendar, datetime as dt, re
from datetime import datetime
from decimal import Decimal
from uuid import uuid4
from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement, ChatMessage, EndSessionContent, TextContent,
    chat_protocol_spec)

QUERY = ("还剩多少", "剩多少钱", "余额多少", "还有多少", "花了多少",
         "已花多少", "日均多少", "查账", "汇总")
CATS = {
    "餐饮": ("早饭", "早餐", "午饭", "午餐", "晚饭", "晚餐", "夜宵",
             "零食", "奶茶", "咖啡", "饮料", "吃饭", "外卖", "餐费"),
    "交通": ("打车", "滴滴", "地铁", "公交", "出租车", "高铁", "火车票", "车费"),
    "通讯": ("话费", "流量", "宽带", "手机费"),
    "订阅": ("订阅", "会员", "模型", "谷歌模型", "openai", "chatgpt",
             "claude", "netflix", "spotify", "网盘"),
    "学习": ("买书", "书籍", "教材", "课程", "学费", "培训"),
    "生活": ("理发", "剪头发", "日用品", "洗衣", "房租", "水费", "电费"),
}
TRIGGERS = sorted({w for v in CATS.values() for w in v}, key=len, reverse=True)
EXPENSE_RE = re.compile(
    "(?P<keyword>" + "|".join(re.escape(w) for w in TRIGGERS) +
    r")(?P<middle>[^\d，,。；;]{0,12}?)(?P<amount>\d+(?:\.\d{1,2})?)")

def classify(text):
    low = text.lower()
    if "生活费" in low:
        return "生活费"
    for cat, words in CATS.items():
        if any(w.lower() in low for w in words):
            return cat
    return "其他"

def entry_date(text, today):
    if "前天" in text:
        return today - dt.timedelta(days=2)
    if "昨天" in text:
        return today - dt.timedelta(days=1)
    if "明天" in text:
        return today + dt.timedelta(days=1)
    m = re.search(r"(\d{1,2})月(\d{1,2})日?", text)
    if m:
        try:
            return dt.date(today.year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            pass
    return today

def make(date, typ, amount, cat, note):
    amt = format(Decimal(str(amount)).quantize(Decimal("0.01")), "f")
    amt = amt.rstrip("0").rstrip(".") or "0"
    return {"date": date.isoformat(), "type": typ, "amount": amt,
            "category": cat, "note": re.sub(r"\s+", " ", note).strip()}

def parse(text, today):
    raw = text.strip()
    if not raw or re.search(r"(没花钱|没有花钱|没消费|零支出)", raw):
        return []
    date = entry_date(raw, today)
    aa = re.search(r"(?:我付了|我出了|我支付了)\s*(\d+(?:\.\d{1,2})?)", raw)
    if "AA" in raw.upper() and aa:
        return [make(date, "支出", aa.group(1), classify(raw), raw)]
    if "退款" in raw or "退了" in raw or "退回" in raw:
        m = (re.search(r"(?:退款|退回|退了)\D{0,6}?(\d+(?:\.\d{1,2})?)", raw)
             or re.search(r"(\d+(?:\.\d{1,2})?)\s*(?:元|块)?[^，,。；;]{0,8}(?:退了|退款|退回)", raw))
        if m:
            # “昨天买的…退了”：昨天是购买日，退款今天到账，
            # 否则退款落在本期开始前、余额不抵扣。
            rdate = today if re.search(
                r"(昨天|前天|上周|上个月).{0,6}(买|购|下单|消费)", raw) else date
            return [make(rdate, "退款", m.group(1), classify(raw), raw)]
    inc = (re.search(r"(?:生活费|收入|工资|奖金|到账|入账)\D{0,8}?(\d+(?:\.\d{1,2})?)", raw)
           or re.search(r"(\d+(?:\.\d{1,2})?)\s*(?:元|块)?\D{0,5}?(?:到账|入账)", raw))
    if inc and any(w in raw for w in ("收入", "生活费", "工资", "奖金", "到账", "入账")):
        cat = "生活费" if ("生活费" in raw or raw.startswith("收入")) else classify(raw)
        return [make(date, "收入", inc.group(1), cat, raw)]
    out = []
    for m in EXPENSE_RE.finditer(raw):
        out.append(make(date, "支出", m.group("amount"),
                        classify(m.group("keyword")), raw))
    if out:
        return out
    m = re.search(r"(?:支出|花了|花|支付|付了|消费)\D{0,12}?(\d+(?:\.\d{1,2})?)", raw)
    return [make(date, "支出", m.group(1), classify(raw), raw)] if m else []

def summary(entries, today):
    starts = [dt.date.fromisoformat(e["date"]) for e in entries
              if e["type"] == "收入" and e["category"] == "生活费"
              and dt.date.fromisoformat(e["date"]) <= today]
    if not starts:
        return None
    start = max(starts)
    y, mo = (start.year + 1, 1) if start.month == 12 else (start.year, start.month + 1)
    end = dt.date(y, mo, min(start.day, calendar.monthrange(y, mo)[1]))
    period = [e for e in entries
              if start <= dt.date.fromisoformat(e["date"]) < end]
    total = lambda t: sum((Decimal(e["amount"]) for e in period
                           if e["type"] == t), Decimal("0"))
    income, spent, refunds = total("收入"), total("支出"), total("退款")
    balance = income - spent + refunds
    days = max((end - today).days, 0)
    daily = balance / Decimal(days) if days else Decimal("0")
    return {"spent": spent, "refunds": refunds, "balance": balance,
            "days": days, "daily": daily}

def handle_text(entries, text, today=None):
    today = today or dt.date.today()
    text = (text or "").strip()
    if not text:
        return ("Hi, I'm LedgerTalk, your bookkeeping agent. "
                "Try: 生活费3000到了 / 买零食12.53晚饭18 / 还剩多少"), entries
    if any(w in text for w in QUERY):
        s = summary(entries, today)
        if s is None:
            return "还没有生活费收入记录，先记一笔，比如「生活费3000到了」。", entries
        return (f"本期已花 ¥{s['spent']:.2f}，退款 ¥{s['refunds']:.2f}，"
                f"剩余 ¥{s['balance']:.2f}，距下期 {s['days']} 天，"
                f"日均可用 ¥{s['daily']:.2f}。"), entries
    recorded = parse(text, today)
    if not recorded:
        return "没识别到金额，未记账。试试「晚饭18」这样的说法。", entries
    entries = entries + recorded
    lines = [f"已记录：{e['type']} ¥{e['amount']} {e['category']}｜{e['note']}"
             for e in recorded]
    s = summary(entries, today)
    if s:
        lines.append(f"剩余 ¥{s['balance']:.2f}，日均可用 ¥{s['daily']:.2f}。")
    return "\n".join(lines), entries

agent = Agent()
protocol = Protocol(spec=chat_protocol_spec)

@protocol.on_message(ChatMessage)
async def handle_message(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(sender, ChatAcknowledgement(
        timestamp=datetime.now(), acknowledged_msg_id=msg.msg_id))
    text = "".join(i.text for i in msg.content
                   if isinstance(i, TextContent)).strip()
    key = f"ledger:{sender}"
    entries = ctx.storage.get(key) or []
    try:
        reply, entries = handle_text(entries, text)
        ctx.storage.set(key, entries)
    except Exception as err:
        ctx.logger.exception("LedgerTalk error: %s", err)
        reply = "记账时出了点问题，再发一次试试，比如「晚饭18」。"
    await ctx.send(sender, ChatMessage(
        timestamp=datetime.now(), msg_id=uuid4(),
        content=[TextContent(type="text", text=reply),
                 EndSessionContent(type="end-session")]))

@protocol.on_message(ChatAcknowledgement)
async def handle_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass

agent.include(protocol, publish_manifest=True)
