"""第二轮筛选：打开职位页，读出经验年限、截止日期、薪资和入职要求。

第一轮（filters.classify）只看职位名和地点；"Analyst" 这类头衔可能要应届生，也可能要 3 年经验。
这里对候选职位打开详情页（能用招聘系统接口的直接用接口），从职位描述里提取：
    years_min   要求的最少工作年限（找不到为 None）
    deadline    截止日期 YYYY-MM-DD（找不到为空）
    salary      薪资文字（找不到为空）
    flags       需要注意的条件：仅限在校生 / 要求立即入职 / 要求执照或证书
然后：
    要求 3 年以上经验 → 排除（不再出现在“可申请”里，简报里单独列出被排除的）
    要求 2 年        → 改为“需要核实”
    明确写 0–1 年 / 应届 → 匹配分加分
结果存进 seen.json 的记录里（details 字段），之后不会重复打开同一个职位页。
"""
from __future__ import annotations

import concurrent.futures as cf
import html as _html
import json
import re
from datetime import date, datetime

import requests

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/130.0 Safari/537.36")
MAX_PER_RUN = 150          # 每次最多打开多少个职位页
TIMEOUT = 25
EXCLUDE_YEARS = 3          # 要求 >= 3 年经验：排除
REVIEW_YEARS = 2           # 要求 2 年：需要核实

_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10}
_YEARS = re.compile(
    r"(?:minimum of |at least |min\.? |minimum )?"
    r"(\d{1,2}|one|two|three|four|five|six|seven|eight|ten)\s*(?:\+|plus)?\s*"
    r"(?:(?:-|–|to|or)\s*(?:\d{1,2})\s*\+?\s*)?(?:\(\d+\)\s*)?"
    r"years?(?:['’]s?)?\s+(?:of\s+)?(?:[\w/&,-]+\s+){0,6}?(?:experience|work experience)", re.I)
_TOOLS = [("SQL", r"\bSQL\b"), ("SAS", r"\bSAS\b"), ("Python", r"\bPython\b"),
          ("R", r"\bR\b(?= (?:programming|language|studio))|\bRStudio\b"),
          ("Power BI", r"\bPower ?BI\b"), ("Tableau", r"\bTableau\b"), ("SSRS", r"\bSSRS\b"), ("VBA", r"\bVBA\b"),
          ("Alteryx", r"\bAlteryx\b"), ("Snowflake", r"\bSnowflake\b")]
_TOOLS = [(n, re.compile(p, 0 if n in ("R", "SAS") else re.I)) for n, p in _TOOLS]
_REQ_CTX = re.compile(r"proficien|strong|experience (?:with|in|using)|knowledge of|skills? in|expertise|hands-on|"
                      r"required|must|ability to (?:write|use|build)|working knowledge", re.I)
_OPT_CTX = re.compile(r"asset|nice to have|preferred|an advantage|a plus|bonus|is helpful|would be beneficial|ideally",
                      re.I)


def _required_tools(text):
    """职位要求里写成必备的数据/编程工具（写成“加分项”的不算）。Claire 的简历只有 Excel/PowerPoint/Word。"""
    found = []
    for sent in re.split(r"(?<=[.;•\n])\s+|\s+[-•·]\s+", text):
        if not _REQ_CTX.search(sent) or _OPT_CTX.search(sent):
            continue
        for n, rx in _TOOLS:
            if n not in found and rx.search(sent):
                found.append(n)
    return found


_JOBBANK_YEARS = re.compile(r"experience:?\s*(\d{1,2})\s+years?\s+(?:or more|to less than)", re.I)
_MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|december|"
           "jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec")
_DEADLINE = re.compile(
    r"(?:apply by|deadline(?: to apply)?|closing date|close date|closes(?: on)?|applications? (?:will be accepted until|"
    r"close|closing|due|must be received by)|posting (?:end|close|closing) date|expiry date|end date|"
    r"date limite|accepting applications until)\s*(?:is|:|-|–|on)?\s*"
    r"((?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+)?(?:" + _MONTHS + r")\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|"
    r"\d{1,2}(?:st|nd|rd|th)?\s+(?:" + _MONTHS + r")\.?,?\s+\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})",
    re.I)
_SALARY = re.compile(
    r"(?:CAD|C\$|\$)\s?\d{2,3}(?:[,\s]?\d{3})*(?:\.\d{2})?\s*(?:k\b)?"
    r"(?:\s*(?:-|–|to|and)\s*(?:CAD|C\$|\$)?\s?\d{2,3}(?:[,\s]?\d{3})*(?:\.\d{2})?\s*(?:k\b)?)?"
    r"(?:\s*(?:per|/|an?)\s*(?:year|annum|hour|hr|annually))?", re.I)
_SALARY_CTX = re.compile(r"salary|compensation|pay range|pay rate|base pay|hourly|annual|per year|per hour|"
                         r"/hour|/year|range", re.I)
FLAGS = [
    (re.compile(r"currently enrolled|must be (?:a )?(?:current|full[- ]time) student|returning to (?:school|studies)|"
                r"return to (?:full[- ]time )?(?:school|studies)|enrolled in a (?:post-secondary|co-?op)|"
                r"co-?op (?:program|placement) requirement", re.I), "仅限在校生/需返校"),
    (re.compile(r"start(?:ing)? immediately|immediate start|available immediately|asap start|start date:? asap|"
                r"start(?:ing)? date:?\s*as soon as possible|start as soon as possible", re.I), "要求立即入职"),
    (re.compile(r"\b(?:CPA|CFA|CIA|CPP|LLQP|FRM)\b[^.]{0,40}\b(?:required|designation required|must)|"
                r"(?:must|required to) (?:hold|have) (?:a|an|the)? ?(?:CPA|CFA|LLQP|licen[cs]e)", re.I),
     "要求执照/证书"),
    # 投资/证券类执照：IR/RR、CIRE、CSC、CIRO 注册（入职前或入职后若干个月内须取得）
    (re.compile(r"\bCIRE\b|Canadian Investment Regulatory Exam|\b(?:IR|RR)[- ]licen[cs]ed|"
                r"Investment Representative (?:licen[cs]e|registration)|CIRO (?:licen[cs]ed|registered|registration)|"
                r"Canadian Securities Course\b[^.]{0,40}(?:required|must|completed)|\bCSC\b[^.]{0,30}(?:required|must|completed)|"
                r"\b(?:LLQP|life insurance licen[cs]e)\b", re.I),
     "要求投资/保险执照"),
    # 投行/资本市场：要求已有交易执行、可比公司估值、并购/LBO 建模经验的，Claire 目前不满足（只有课程 DCF 项目）
    (re.compile(r"experience (?:with|in|building|performing) [^.]{0,50}(?:comparable compan|comps\b|precedent "
                r"transaction|\blbo\b|m&a|merger|transaction (?:execution|modell?ing)|deal (?:execution|modell?ing))|"
                r"(?:\blbo\b|m&a|merger|transaction|deal|comps|valuation) (?:modell?ing )?experience (?:is )?"
                r"(?:required|an asset|preferred)?|(?:prior|previous) (?:deal|transaction|investment banking) experience|"
                r"live deal experience", re.I),
     "要求交易/估值建模经验"),
]
_NEW_GRAD_TXT = re.compile(r"new grad|recent grad|recent graduate|graduating in 2027|class of 2027|0\s*(?:-|–|to)\s*[12]"
                           r"\s*years|no (?:prior )?experience (?:is )?required|entry[- ]level", re.I)


# ---------- 取职位描述文字 ----------
def _text(html):
    t = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    t = re.sub(r"<br\s*/?>|</p>|</li>|</div>|</h\d>", "\n", t, flags=re.I)
    t = _html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"[ \t\r\f\v]+", " ", t)


def _ld(html):
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            d = json.loads(block.strip())
        except Exception:  # noqa: BLE001
            continue
        for x in (d if isinstance(d, list) else d.get("@graph", [d]) if isinstance(d, dict) else []):
            if isinstance(x, dict) and x.get("@type") == "JobPosting":
                return x
    return None


def _workday_api(url):
    m = re.match(r"https://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)(/job/.+)$", url)
    if not m:
        return None
    t, wd, site, path = m.groups()
    return f"https://{t}.{wd}.myworkdayjobs.com/wday/cxs/{t}/{site}{path}"


def _oracle_api(url):
    m = re.match(r"https://([\w.-]+oraclecloud\.com)/hcmUI/CandidateExperience/[a-z]{2}/sites/([\w]+)/job/(\d+)", url)
    if not m:
        return None
    host, site, jid = m.groups()
    return (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
            f"&finder=ById;Id=%22{jid}%22,siteNumber={site}")


def fetch(s, url):
    """返回 (描述文字, JSON-LD 或其他结构化信息 dict)。"""
    api = _workday_api(url)
    if api:
        from .adapters import workday_request
        r = workday_request(lambda: s.get(api, headers={"Accept": "application/json"}, timeout=TIMEOUT),
                            api, kind="detail", tries=3)
        r.raise_for_status()
        info = (r.json() or {}).get("jobPostingInfo") or {}
        return _text(info.get("jobDescription") or ""), {"startDate": info.get("startDate"),
                                                          "validThrough": info.get("endDate") or ""}
    api = _oracle_api(url)
    if api:
        r = s.get(api, headers={"Accept": "application/json"}, timeout=TIMEOUT)
        r.raise_for_status()
        items = (r.json() or {}).get("items") or [{}]
        it = items[0]
        txt = " ".join(_text(it.get(k) or "") for k in ("ExternalDescriptionStr", "ExternalQualificationsStr",
                                                         "ExternalResponsibilitiesStr"))
        return txt, {"validThrough": (it.get("ExternalPostedEndDate") or "")[:10]}
    r = s.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    ld = _ld(r.text) or {}
    txt = _text(ld.get("description") or "") if ld.get("description") else ""
    page = _text(r.text)
    # Phenom 等招聘网站（BMO、OMERS…）把职位描述放在网页脚本的数据里，页面文字只有导航
    blob = _script_fields(r.text)
    if len(txt) < 400 and len(blob) >= 400:
        return blob, ld
    if len(txt) < 400:
        txt = page
    if len(txt) < 1200:
        # 脚本加载的页面：职位描述常藏在网页脚本里的数据中
        scripts = " ".join(re.findall(r"<script[^>]*>(.*?)</script>", r.text, re.S | re.I))
        scripts = (scripts.replace("\\u003c", "<").replace("\\u003e", ">").replace("\\u0026", "&")
                   .replace('\\"', '"').replace("\\n", " ").replace("\\/", "/"))
        txt += " " + _text(scripts[:200000])
    return txt, ld


_FIELD = re.compile(r'"(description|jobDescription|qualifications|requirements|responsibilities|skills|'
                    r'externalDescription)"\s*:\s*("(?:[^"\\]|\\.){60,}"|\[(?:"(?:[^"\\]|\\.)*"\s*,?\s*)+\])')


def _script_fields(html):
    """从网页脚本的 JSON 数据里取出职位描述、要求、技能等字段（正确解码 \\u2013 之类的转义）。"""
    scripts = " ".join(re.findall(r"<script[^>]*>(.*?)</script>", html or "", re.S | re.I))
    seen, parts = set(), []
    for _, raw in _FIELD.findall(scripts):
        try:
            val = json.loads(raw)
        except Exception:  # noqa: BLE001
            continue
        for v in (val if isinstance(val, list) else [val]):
            t = _text(v) if isinstance(v, str) else ""
            if len(t) > 40 and t[:120] not in seen:
                seen.add(t[:120])
                parts.append(t)
    return " ".join(parts)


# ---------- 提取 ----------
def _parse_date(s):
    s = re.sub(r"(\d)(st|nd|rd|th)", r"\1", s.strip().replace(",", " ").replace(".", " "))
    s = re.sub(r"^(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\s+", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    for fmt in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y", "%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(s.replace("Sept", "Sep"), fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def extract(text, extra=None):
    extra = extra or {}
    out = {"years_min": None, "deadline": "", "salary": "", "flags": [], "new_grad_text": False}
    if early_start("", text):
        out["flags"].append(EARLY_FLAG)
    years = []
    for m in _YEARS.finditer(text or ""):
        v = m.group(1).lower()
        n = int(v) if v.isdigit() else _NUM.get(v)
        before = re.split(r"[.;\n]", text[max(0, m.start() - 60):m.start()])[-1]
        after = re.split(r"[.;\n]", text[m.end():m.end() + 60])[0]
        ctx = (before + m.group(0) + after).lower()
        # 超过 10 年的数字多半是在介绍公司（"over 15 years of experience in the industry"），不当要求
        if n is None or n > 10 or re.search(r"asset|preferred|nice to have|an advantage|ideally|bonus", ctx):
            continue
        years.append(n)
    # Job Bank 的固定格式：“Experience: 5 years or more”“1 year to less than 2 years”“Will train”
    for m in _JOBBANK_YEARS.finditer(text or ""):
        years.append(int(m.group(1)))
    if years:
        out["years_min"] = min(years)
    tools = _required_tools(text or "")
    if tools:
        out["flags"].append("要求 " + "/".join(tools) + " 等技术能力（简历里没有）")
    vt = (extra.get("validThrough") or "")[:10]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", vt):
        out["deadline"] = vt
    else:
        m = _DEADLINE.search(text or "")
        if m:
            out["deadline"] = _parse_date(m.group(1))
    bs = extra.get("baseSalary")
    if isinstance(bs, dict):
        v = bs.get("value") or {}
        if isinstance(v, dict) and (v.get("minValue") or v.get("value")):
            lo, hi = v.get("minValue") or v.get("value"), v.get("maxValue")
            out["salary"] = f"${lo}" + (f"–${hi}" if hi else "") + (f" /{v.get('unitText', '').lower()}"
                                                                       if v.get("unitText") else "")
    if not out["salary"]:
        for m in _SALARY.finditer(text or ""):
            ctx = text[max(0, m.start() - 80):m.end() + 30]
            if _SALARY_CTX.search(ctx) and re.search(r"\d{2,3}[,\s]?\d{3}|\d+\s*k\b|/\s*h|hour", m.group(0), re.I):
                out["salary"] = re.sub(r"\s+", " ", m.group(0)).strip()[:40]
                break
    for rx, label in FLAGS:
        if rx.search(text or ""):
            out["flags"].append(label)
    out["new_grad_text"] = bool(_NEW_GRAD_TXT.search(text or ""))
    return out


_PROGRAM_TITLE = re.compile(r"graduate|new grad|\b20(?:26|27|28)\b|\bintern(?:ship)?s?\b|co-?op|summer|campus|rotational|"
                            r"development program|leadership program|trainee|amplify|student", re.I)


def summary(d, title=""):
    """简报里显示的一句话。应届/实习/项目类职位不显示经验年限（描述里常是"3 年轮岗"之类，容易误读）。"""
    if not d or not d.get("ok"):
        return ""
    parts = []
    program = bool(_PROGRAM_TITLE.search(title or ""))
    if d.get("years_min") is not None and not program:
        parts.append(f"经验≥{d['years_min']}年")
    elif d.get("new_grad_text"):
        parts.append("写明应届可申")
    if d.get("deadline"):
        parts.append(f"截止 {d['deadline']}")
    if d.get("salary"):
        parts.append(d["salary"])
    parts += d.get("flags") or []
    return "；".join(parts)


def apply(rec, d):
    """根据职位页信息调整一条记录。返回 'excluded' / 'review' / None。"""
    rec["details"] = d
    if not d.get("ok"):
        return None
    y = d.get("years_min")
    # 应届/实习/项目类职位：描述里常出现“3 年轮岗”“过去 3 年内毕业”等，提取容易误判，只提示、不排除
    program = bool(_PROGRAM_TITLE.search(rec.get("title") or ""))
    if program:
        notes = ([f"职位页提到 {y} 年经验，请确认是否针对应届生"] if y is not None and y >= REVIEW_YEARS else []) + \
                [f"职位页：{f}" for f in d.get("flags") or []]
        if notes and rec.get("candidate_status") == "relevant":
            rec["candidate_status"], rec["relevant"] = "review", False
            rec["filter_reason"] = "；".join(notes)
            return "review"
        return None
    # “欢迎应届生”常是招聘网站的通用页脚（如 Scotiabank 每个职位都有），不能抵消正文里的经验年限要求
    if y is not None and y >= EXCLUDE_YEARS:
        rec["candidate_status"] = "irrelevant"
        rec["relevant"] = False
        rec["filter_reason"] = f"职位页要求 {y} 年以上经验"
        rec["excluded_by_details"] = True
        return "excluded"
    if "仅限在校生/需返校" in d.get("flags", []) and not re.search(r"\bintern(?:ship)?s?\b|co-?op|summer|student",
                                                                rec.get("title") or "", re.I):
        rec["candidate_status"] = "irrelevant"
        rec["relevant"] = False
        rec["filter_reason"] = "职位页写明仅限在校生"
        rec["excluded_by_details"] = True
        return "excluded"
    notes = []
    if y is not None and y >= REVIEW_YEARS:
        notes.append(f"职位页要求 {y} 年经验")
    for f in d.get("flags") or []:
        notes.append(f"职位页：{f}")
    if notes and rec.get("candidate_status") == "relevant":
        rec["candidate_status"] = "review"
        rec["relevant"] = False
        rec["filter_reason"] = "；".join(notes)
        return "review"
    if notes:
        rec["filter_reason"] = "；".join([rec.get("filter_reason") or ""] + notes).strip("；")
    return None


def fit_adjust(d):
    """职位页信息对匹配分的调整。"""
    if not d or not d.get("ok"):
        return 0
    y = d.get("years_min")
    if d.get("new_grad_text") or (y is not None and y <= 1):
        return 10
    if y == 2:
        return -15
    return 0


GONE = "职位页已不存在"
MAX_TRIES = 3              # 职位页没读到时，以后几次扫描再试，最多试几次


def needs_check(rec, today):
    """还没打开过职位页，或上次没读到、还可以再试（同一天不重复试）。"""
    d = rec.get("details")
    if not d:
        return True
    return not d.get("ok") and d.get("checked") != today and (d.get("tries") or 1) < MAX_TRIES


def check_many(recs, today=None, workers=8):
    """打开一批职位页。recs: 记录列表（会被原地修改）。返回 {'excluded': [...], 'review': [...], 'checked': n}。"""
    from . import browser
    today = today or date.today().isoformat()
    s = requests.Session()
    s.headers.update({"User-Agent": BROWSER_UA, "Accept-Language": "en-CA,en;q=0.9"})
    results, short = {}, []

    def one(rec):
        try:
            txt, extra = fetch(s, rec["url"])
            return rec, txt, extra, None
        except requests.HTTPError as e:
            code = getattr(e.response, "status_code", None)
            return rec, "", {}, GONE if code in (404, 410) else f"HTTP {code}"
        except Exception as e:  # noqa: BLE001
            return rec, "", {}, f"{type(e).__name__}"

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for rec, txt, extra, err in ex.map(one, recs):
            if err != GONE and (err or len(txt.strip()) < 300):
                short.append(rec)
            results[id(rec)] = (txt, extra, err)
    if short and browser.available():
        rendered = browser.render_all([r["url"] for r in short])
        for rec in short:
            r = rendered.get(rec["url"])
            if r and not r.get("error"):
                html = browser.combined_html(r)
                ld = _ld(html) or {}
                results[id(rec)] = (_text(ld.get("description") or "") or _text(html), ld, None)
    out = {"excluded": [], "review": [], "checked": 0}
    for rec in recs:
        txt, extra, err = results.get(id(rec), ("", {}, "未读取"))
        if err or len(txt.strip()) < 300:
            tries = ((rec.get("details") or {}).get("tries") or 0) + 1
            rec["details"] = {"ok": False, "checked": today, "error": err or "职位页内容太少", "tries": tries}
            if err == GONE:          # 职位页已经不存在：标为下架，不再报告
                rec.update(active=False, closed_seen=today, closed_reason="打开职位页时已不存在")
            continue
        d = extract(txt, extra)
        d.update(ok=True, checked=today)
        out["checked"] += 1
        res = apply(rec, d)
        if res:
            out[res].append(rec)
    return out


# ---------- 入职时间：Claire 2027 年 5 月才毕业 ----------
_EARLY = r"(?:[a-z]+\.? )?2026"   # 家人决定：2027 年 1 月及以后入职都可以，只标 2026 年内入职
EARLY_START_TITLE = re.compile(r"\b(?:start(?:ing)?|intake|cohort|join)[^,;()]{0,15}2026|\(\s*(?:[a-z]+\.? )?2026\s*(?:start)?\s*\)|(?:[a-z]+ )?2026 (?:start|intake|cohort)", re.I)
EARLY_START_TEXT = re.compile(
    r"(?:start(?:ing)?(?: date)?|commenc\w*|begin\w*|intake|join(?:ing)? us)[^.\n]{0,25}?(?:in |on |:|of )?\s*(?:" + _EARLY + r")|"
    r"(?:" + _EARLY + r")\s+(?:start|intake|cohort)", re.I)
EARLY_FLAG = "要求 2026 年内入职（早于 2027 年 1 月）"


def early_start(title, text=""):
    """职位名或描述写明 2026 年内入职（家人决定：2027 年 1 月及以后入职都可以）。"""
    return bool(EARLY_START_TITLE.search(title or "") or (text and EARLY_START_TEXT.search(text)))


# 投行、资本市场的 Associate 是分析师之上一级（MBA 或 2–3 年分析师经验），不是入门岗
IB_ASSOCIATE = re.compile(r"associate,?\s*[-–]?\s*(?:investment banking|capital markets|m&a|mergers|corporate banking|"
                          r"leveraged finance|equity research|global banking)|(?:investment banking|m&a|capital markets|"
                          r"corporate banking|leveraged finance)\s+associate", re.I)


# ---------- A/B/C 资格初评 ----------
# A：职位页读到了，没发现 Claire 不满足的硬性要求
# B：职位页读到了，有 1 项需要确认或弥补（要 2 年经验、要执照/证书、要求立即入职、仅限在校生的实习）
# C：职位页没读到（只能凭职位名判断），或有 2 项以上差距
# D：明确不符合（要 3 年以上经验、写明仅限在校生的全职岗）——在第二轮筛选里已排除，不进报告
GRADE_TEXT = {"A": "A 已满足", "B": "B 部分满足", "C": "C 待核查"}


def grade(rec):
    """返回 (等级, 原因列表)。"""
    d = rec.get("details") or {}
    title_early = bool(EARLY_START_TITLE.search(rec.get("title") or ""))
    if not d.get("ok"):
        return "C", ["职位页没读到，只按职位名判断"] + ([EARLY_FLAG] if title_early else [])
    gaps = [EARLY_FLAG] if title_early and EARLY_FLAG not in (d.get("flags") or []) else []
    if IB_ASSOCIATE.search(rec.get("title") or ""):
        gaps.append("投行/资本市场 Associate 级别（通常要求 MBA 或 2–3 年分析师经验）")
    y = d.get("years_min")
    program = bool(_PROGRAM_TITLE.search(rec.get("title") or ""))
    if y is not None and y >= REVIEW_YEARS and not program:
        gaps.append(f"要求 {y} 年经验")
    for f in d.get("flags") or []:
        gaps.append(f)
    if not gaps:
        return "A", []
    return ("B" if len(gaps) == 1 else "C"), gaps
