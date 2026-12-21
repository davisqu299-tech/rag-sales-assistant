"""Find source passages for explicit constraints. No answers or product-specific IDs."""
from datetime import date
import re


_MONTHS = {name: n for n, name in enumerate(
    "january february march april may june july august september october november december".split(), 1
)}
_DAY = re.compile(
    r"(?<!\d)(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})(?!\d)\s*[日号號]?"
    r"|\b(?P<name>" + "|".join(_MONTHS) + r")\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?\b", re.I
)
_SPAN = re.compile(r"\s*(?:至|到|[-–—~～]|through|to)\s*", re.I)


def _days(text):
    for m in _DAY.finditer(text):
        month = int(m["m"]) if m["m"] else _MONTHS[m["name"].lower()]
        try:
            # Annual schedules can include leap day and wrap into January.
            yield m, date(2000, month, int(m["d"] or m["day"]))
        except ValueError:
            continue


def _interval(text):
    days = list(_days(text))
    for (a, start), (b, end) in zip(days, days[1:]):
        if _SPAN.fullmatch(text[a.end():b.start()]):
            return start, end
    return None


def _covers(interval, day):
    start, end = interval
    return start <= day <= end if start <= end else day >= start or day <= end


def date_rows(intent, rows):
    """Match the requested day to a complete row, never subtract calendar months."""
    days = {day for _, day in _days(intent)}
    if not days:
        return []
    matches = []
    for row in rows:
        text = row["quote"]
        interval = _interval(text)
        if interval and any(_covers(interval, day) for day in days):
            if "|" in text or "\t" in text or len(list(_days(text))) >= 3:
                matches.append(row["id"])
    return matches


def dates_supported(intent, claim, rows):
    """A specific calendar result must be in the cited row, not just a generic lead time."""
    inputs = {day for _, day in _days(intent)}
    if not inputs:
        return True
    outputs = {day for _, day in _days(claim["text"])} - inputs
    if not outputs:
        return True
    relevant = set(date_rows(intent, rows))
    if not relevant:
        # A truncated schedule may contain only other date bands and the
        # relative lead time. Neither supplies a missing calendar result.
        if re.search(r"放号|放位|预订|开售|开卖|\b(?:booking|release|reservation)\b", intent, re.I):
            relative = any(re.search(r"提前.{1,8}个?月|months? in advance", r["quote"], re.I)
                           for r in claim["refs"])
            if relative or any(_interval(r["quote"]) and len(list(_days(r["quote"]))) >= 3 for r in rows):
                return outputs <= {day for r in claim["refs"] for _, day in _days(r["quote"])
                                   if not _interval(r["quote"])}
        return True
    cited = {day for ref in claim["refs"] if ref["source"] in relevant and _interval(ref["quote"])
             for _, day in _days(ref["quote"])}
    return outputs <= cited


# Each pattern identifies a *kind of passage* to inspect. It cannot supply a
# value, override the scope filter or create an answer without a source.
_RULES = (
    ("计费差异与查价入口", r"多少钱|收.?费|费用|价格|\b(?:cost|fees?|pricing)\b",
     r"(?:fees?|prices?|rates?)\s+(?:vary|varies|depend)|(?:费[用率]?|价格).{0,16}(?:而异|取决于|以.{1,12}为准)"),
    ("办理提前量", r"当天|当日|几天前|提前多久|预约时间|改到周|网上.{0,6}约|\b(?:schedule|same day|notice)\b",
     r"\d+\s*(?:working |business )?(?:hours?|days?|weeks?)[’']?\s+(?:advance )?notice|提前\s*\d+\s*个?(?:工作)?(?:日|天|周|小时)"),
    ("证件原件与时效", r"证件|身份证明|代领|代取|证明文件|\b(?:identification|photo id|on my behalf)\b",
     r"\boriginal\b.{0,32}\b(?:documents?|copies|proof|identification)\b|(?:证件|证明|文件).{0,16}原件"),
    ("领取必备凭证", r"(?:丢|扔|遗失|找不到|没带).{0,12}(?:卡|证|凭条)|(?:卡|证|凭条).{0,12}(?:丢|扔|遗失|找不到)|\blost\b.{0,24}\bcard\b",
     r"\b(?:bring|take with you|present)\b.{0,70}\bcard\b|(?:须|需|请).{0,10}(?:携带|出示).{0,15}(?:卡|证|凭条)"),
    ("需声明的事项", r"疫苗|接种|签字|健康证明|\b(?:vaccination|certificate|declaration)\b",
     r"\b(?:certify|declare|attest)\b.{0,100}\b(?:signing|document|vaccinations?)\b|签署.{0,15}(?:承诺|声明)"),
    ("签署手续", r"提前.{0,6}(?:办|手续)|手续.{0,6}提前|签署|提前准备|\b(?:paperwork|documents?|check.in)\b",
     r"\b(?:read and |must |please )sign\b|须.{0,6}签署"),
    ("能否转让", r"代用|本人不|缺席|轉發|转发|朋友.{0,12}(?:自己|去)|\b(?:forwarded|absent)\b",
     r"不得转让|不可转让|禁止转让|\b(?:non-transferable|cannot be transferred)\b"),
    ("版面与格式设置", r"底色|背景|只留|只保留|去掉.{0,8}(?:广告|导航)|\b(?:backgrounds?|text only)\b",
     r"(?:设置|选项).{0,100}(?:简化格式|打印背景|背景色)|\b(?:simplified format|print backgrounds?)\b"),
    ("邀请生效步骤", r"共享.{0,18}(?:添加|邮箱|邮件)|(?:同事|邮箱).{0,15}(?:共享|添加|邮箱)",
     r"(?:点击|点按)发送.{0,60}(?:邮件|邀请|链接)"),
    ("自动处理步骤", r"自动.{0,6}(?:对齐|同步|对时)|\b(?:auto(?:matic)?[- ](?:\w+ )?sync\w*)\b",
     r"(?:选择|点击|点按|启用)自动(?:同步|对齐|对时)"),
    ("完成或发布条件", r"自动.{0,6}(?:对齐|同步|对时)|\b(?:auto(?:matic)?[- ](?:\w+ )?sync\w*)\b",
     r"(?:设置|处理|同步)(?:完毕|完成)后.{0,30}(?:发布|提交|生效)"),
    ("组合的适用类别", r"组合设置|叠加设置|两边.{0,8}设|同时使用|\bcombin\w*\b.{0,24}\bsettings\b",
     r"(?:组合|叠加).{0,10}(?:分为|包括).{0,40}(?:类型|类别)|(?:支持的组合|兼容性).{0,60}\+"),
    ("保存组合设置", r"(?:组合|叠加|同时|两边|双方).{0,8}(?:设置|怎么设)|\bcombin\w*\b.{0,24}\bsettings\b",
     r"(?:选择|勾选).{0,30}(?:组合|叠加).{0,12}(?:类别|类型).{0,18}保存"),
)
_RULES = [(name, re.compile(trigger, re.I), re.compile(pattern, re.I)) for name, trigger, pattern in _RULES]


def supports(intent, rows, relevant):
    """Return source -> check label, prioritizing specific matches over loose neighbours."""
    result = {src: "日期区间对应行" for src in date_rows(intent, rows)[:2]}
    if result:
        # Link an explicitly named subject's release rule to the date table.
        names = re.findall(r"\b[A-Z][a-z]+(?: [A-Z][a-z]+)+\b", intent)
        for row in rows:
            text = row["quote"]
            if re.search(r"\breleased?\b.{0,32}\bmonths? in advance\b", text, re.I) and any(
                a + " " + b in text for name in names for a, b in zip(name.split(), name.split()[1:])
            ):
                result[row["id"]] = "适用对象与放号批次"
    for name, cue, pattern in _RULES:
        if not cue.search(intent):
            continue
        matches = [s for s in rows if pattern.search(s["quote"].replace("\n", " "))]
        if matches:
            best = max(matches, key=lambda s: len(relevant[s["id"]]))
            result.setdefault(best["id"], name)
    return result
