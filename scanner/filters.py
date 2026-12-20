"""初筛规则：按地点和职位名，把职位分成三类，并给出原因。

    relevant    可能相关：进入简报主表，交给 Claude 定时任务逐个核实
    review      需要核实：有相关性但有疑点（实习、兼职、地点未注明、头衔含糊等），简报单列
    irrelevant  明确不相关：资深岗、技术岗、门店岗、仅限 Co-op 学生、外省等

这里只做粗筛，不等于申请资格；资格（A/B/C/D）和匹配分由定时任务判断。
被判为不相关的职位仍然保存在 data/seen.json 里（含原因），规则改进后可以用
`python -m scanner.main reclassify` 重新分类，不会被永久丢弃。
修改关键词只需改下面几个列表。
"""
import re

# ---------- 地点 ----------
LOCATIONS = [
    "toronto", "north york", "scarborough", "etobicoke", "mississauga", "brampton", "markham",
    "vaughan", "concord", "woodbridge", "richmond hill", "oakville", "burlington", "milton",
    "pickering", "ajax", "whitby", "oshawa", "newmarket", "aurora", "thornhill", "gta",
    "ottawa", "kanata", "nepean", "gatineau",
]
REMOTE_CANADA = re.compile(r"remote.*(canada|ontario)|(canada|ontario).*remote|canada\s*\(remote\)", re.I)
# 普通网页没有地点字段时，从链接里识别外省/非目标城市
NON_TARGET_URL = re.compile(
    r"[/-](vancouver|calgary|edmonton|montreal|winnipeg|halifax|regina|saskatoon|victoria|"
    r"kelowna|nisku|arthur|kitchener|waterloo|guelph|hamilton|london|laval|quebec|surrey|"
    r"burnaby|red-deer|lethbridge|moncton|fredericton|st-johns|windsor|sudbury|barrie)[/-]", re.I)
_loc = re.compile(r"\b(" + "|".join(re.escape(c) for c in LOCATIONS) + r")\b")
# 明确在加拿大的标志（有它就不按美国处理）
CANADA_MARK = re.compile(r"\bcanada\b|\(can\)|\bontario\b|,\s*on\b|\bon,|\bcan\b", re.I)
# 美国/其他国家：有些美国地名和 GTA 重名（Concord、Scarborough、Burlington、Richmond Hill 等）
US_STATES = ("alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|"
             "hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|"
             "michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|"
             "new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|"
             "rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|"
             "west virginia|wisconsin|wyoming")
US_CODES = ("AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|"
            "NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC")
FOREIGN_LOC = re.compile(r"\(usa\)|\busa\b|united states|\b(" + US_STATES + r")\b|"
                         r"\b(mexico|india|brazil|philippines|united kingdom|england|ireland|france|"
                         r"germany|poland|spain|singapore|australia|china|japan|argentina|colombia|"
                         r"costa rica|kenya|nairobi|rio de janeiro)\b", re.I)
US_CODE_AT_END = re.compile(r",\s*(" + US_CODES + r")\s*$")
# Workday 等系统的职位链接里通常带地点（如 /job/United-States-of-America-Eagan/...）
FOREIGN_URL = re.compile(r"/job/[^/]*(united-states|usa-|mexico|india|brazil|philippines|"
                         r"united-kingdom|germany|poland|singapore|australia|argentina|colombia)", re.I)

# ---------- 职位名 ----------
# 明确不相关（资深 / 技术 / 门店与网点销售 / 需执照 / 体力岗）
HARD_EXCLUDE = [
    (r"\bsenior\b|\bsr\.?\b|\bdirector\b|\bhead of\b|^head\b|\bvp\b|vice president|\bprincipal\b|\bchief\b|"
     r"\bmanager\b|\bteam lead\b|\blead\b|\bleader\b|\bpartner\b|associate director|associate vice|"
     r"associate partner",
     "资深或管理岗"),
    (r"\bsupervisors?\b|\bsupervising\b", "资深或管理岗"),
    (r"\bvtr\b|video editor|reporter|copywriter|copy editor|medical (?:editor|writer)", "新闻/影视/医学编辑岗"),
    (r"\bavp\b|\bsvp\b|\bevp\b", "资深或管理岗"),
    (r"engineer|developer|devops|architect|scientist|programmer|technician|\bsoc\b|cyber|"
     r"identity|access management|cloud|data center|network|infrastructure|technical|tech support|"
     r"\bsap\b|oracle|salesforce|servicenow|\bjava\b|python|\.net\b|back[- ]?end|front[- ]?end|"
     r"full[- ]?stack|software|application packaging|application development|application consultant|"
     r"\bitam\b|kubernetes|\bqa\b|satellite|information security|ccaas|"
     r"server administrator|systems? administrator|database|help ?desk|desktop support", "技术/IT岗"),
    (r"\bstore\b|sales associate|retail associate|cashier|barista|\bcook\b|warehouse|driver|"
     r"security guard|electrician|mechanic|millwright|machinist|seasonal retail|team associate|"
     r"fulfil?lment|overnight|distribution cent|team leader|stocking|asset protection|"
     r"food & consumables|\bdeli\b|bakery|welder|merchandise associate|unloader|\bmeat\b|grocery|"
     r"dairy|frozen|\bproduce\b|fashion associate|consumables|over-the-counter|\bcafe\b|custodian|"
     r"baker|packager|rotisserie|member specialist|electronics associate|freight|stock associate|"
     r"\bcashier|front end|community specialist|educator \(store\)", "门店/仓储/体力岗"),
    (r"lawyer|counsel|paralegal|\blegal\b", "法律专业岗"),
    (r"\bjobs?\b|categor|\bsearch\b|^see |\bcareers\b|career planning|opportunit|talent community|"
     r"join our|learn more", "不是具体职位（导航链接）"),
    (r"\blille\b|\bparis\b|\blondon\b|dubai|abu dhabi|\boman\b|muscat|singapore|hong kong|"
     r"new york|f/h|\(e\)", "境外岗位"),
    (r"personal banker|financial services? representative|customer experience associate|"
     r"mortgage specialist|branch|teller|call cent|contact cent", "银行网点/客服销售岗"),
    (r"licen[sc]ed|financial advisor|wealth advisor|financial planner", "需执照/持牌顾问岗"),
    (r"nurse|clinical|pharmac|physician|therapist", "医疗专业岗"),
    (r"executive assistant", "高管助理（通常要多年经验）"),
    (r"professor|lecturer|\binstructor|sessional|faculty|postdoc|post-doctoral|teaching assistant|"
     r"instructional assistant", "大学教职/助教岗"),
    (r"\bvolunteer\b|\bunpaid\b|b[ée]n[ée]vole", "志愿者/无薪岗位"),
    (r"payroll|benefits", "薪酬福利操作岗"),
    (r"settlement (?:worker|counsell?or)|newcomer settlement", "移民安置服务岗"),
    (r"quality assurance|quality control|\bqa\b|\bqc\b", "质量检验岗"),
    (r"early childhood|childcare|child care|\bece\b|dental|veterinar|optometr|massage", "幼教/牙科/医疗诊所岗"),
    (r"patholog|laborator|\blab (?:tech|assistant)|phlebotom|histolog|steriliz|pharmacy (?:assistant|tech)|"
     r"medical (?:laboratory|device reprocess)|radiolog|sonograph|kinesiolog|physiotherap|rehab(?:ilitation)? assistant",
     "医疗专业技术岗"),
    (r"\bco-?op\b|summer student|^students?\s*[,:&–-]|student work experience|student (intern|position|job)",
     "仅限在校 Co-op/学生"),
]
# 相关职能（命中其一即视为可能相关）
RELEVANT = [
    # 应届项目
    r"new grad|graduate program|graduate development|development program|leadership development|"
    r"rotational|analyst program|management trainee|trainee|early career|entry[- ]level|campus",
    # 财务会计审计
    r"analyst|accountant|accounting|audit|finance|financial|fp&a|treasury|payable|receivable|"
    r"reconciliation|reporting|controller|bookkeep|tax\b|valuation|credit|risk|compliance",
    # 咨询战略运营
    r"consultant|consulting|advisory|strategy|strategic|business transformation|transformation|"
    r"operations|business analyst|commercial|pricing|procurement|purchasing|buyer|planning|"
    r"forecast|replenishment|category|merchandis|supply chain|project coordinator|program",
    # 保险
    r"underwrit|insurance|claims|actuar",
    # 研究
    r"research|econom|insights|market intelligence|data analyst",
    # 艺术与非营利
    r"gallery|museum|curatorial|collections|registrar|arts? admin|arts? management|exhibition|"
    r"fundrais|philanthrop|advancement|development coordinator|stewardship|donor|grant",
    # 2026-11-10 新增岗位族（家人与 GPT 列出的 20 个职位 + 同义词）：财务运营、对账、支付、数据质量
    r"reconcil|financial operations|finance operations|accounting operations|cash management|cash operations|"
    r"liquidity|payments? operations|payments? analyst|payment processing|transaction operations|"
    r"settlements? (?:analyst|associate|specialist|officer|coordinator)|trade support|middle office|back office|"
    r"data quality|data integrity|data validat|data governance|data steward|master data|data operations|"
    r"data management",
    # 预算、定价、商业运营、流程、客户开户与实施、投标与 PMO
    r"budget|financial planning|commercial operations|revenue operations|sales operations|business operations|"
    r"business process|process improvement|process analyst|continuous improvement|operational excellence|"
    r"onboarding|\bkyc\b|account opening|implementation (?:coordinator|analyst|associate|specialist|consultant)|"
    r"client delivery|proposal|\brfp\b|\btender|\bbid (?:coordinator|specialist|writer)|\bpmo\b|"
    r"project management office|project controls|project analyst",
    # 资助、筹款、赞助、科研行政、产品与内容运营
    r"grants?\b|development assistant|fundraising|donor relations|sponsorship|partnerships|"
    r"research administrat|research (?:coordinator|services|office)|product operations|product coordinator|"
    r"content operations|content (?:coordinator|editor|writer|specialist|assistant)|web content|website content|"
    r"wordpress|digital content|(?:grant|proposal|bid|content) writer",
    # Claude 补充：审计（Assurance）、反洗钱、基金会计/后台、艺术品搬运与编目、中文优势
    r"assurance|\baml\b|anti-money|financial crime|fund account|fund admin|fund services|investment operations|"
    r"art handl|preparator|catalogu|cataloger|exhibition technician|installation technician|"
    r"mandarin|cantonese|chinese[- ]speaking|bilingual \(?(?:mandarin|chinese)",
    # 2026-12-20 新增：风险/合规/内控/监管/政策、AI 治理与模型风险、能源与基础设施、艺术金融与数字版权
    r"governance|regulatory|regulation|\bpolicy\b|internal controls?|\bcontrols? (?:analyst|testing|assurance)|"
    r"\bgrc\b|\bsox\b|model validation|responsible ai|\bai (?:ethics|policy|assurance)|privacy|digital trust|"
    r"third[- ]party risk|market conduct|consumer protection|sanctions|fraud|"
    r"energy (?:market|policy|econom|regulat|transition|planning)|electricity market|infrastructure financ|project finance|"
    r"art (?:advis|financ|lending|insurance|market|valuation)|(?:art|jewel\w*|estate) apprais|apprais\w+ (?:associate|assistant|coordinator)|provenance|copyright|"
    r"rights (?:and|&) (?:licensing|permissions|reproductions?)|digital asset management|digital archiv",
    # 通用入门头衔
    r"\bassociate\b|coordinator|administrator|assistant|officer|specialist|junior|\bjr\b",
]
# 职位名写明要已有 CPA 资格（不含 CPA 培养项目、CPA 学员/在读、应届项目）
_CPA = re.compile(r"\bCPA\b|chartered (?:professional )?accountant", re.I)
_CPA_OK = re.compile(r"pre-?approved|program|student|candidate|path|track|stream|graduate|new grad|trainee|"
                     r"intern|co-?op|articling|\bPEP\b|pursuing|in progress|working towards", re.I)


def _needs_cpa(title):
    return bool(_CPA.search(title or "")) and not _CPA_OK.search(title or "")


# 职位名命中这些时，不被“技术/IT岗”规则误伤（布展技术员、艺术品搬运不是 IT）
ARTS_TECH = re.compile(r"exhibit|installation technician|art handl|preparator|gallery|museum|collections", re.I)
# 职位名命中这些时，不被“技术/IT岗”规则误伤：风险、治理、信任、策略类岗位，名字里带 cyber / infrastructure /
# software 等词，但做的是风险评估、合规、咨询或融资，不写代码（如 Deloitte “Cyber Strategy & Transformation – New Grad”）。
GOV_TECH = re.compile(
    r"cyber.{0,30}(?:strategy|risk|governance|\bgrc\b|compliance|forensic|trust)|(?:risk|governance|\bgrc\b).{0,20}cyber|"
    r"digital trust|technology (?:risk|governance|controls?)|\bIT\b.{0,5}(?:/\s?IS )?(?:audit|governance|risk|controls?|compliance)|"
    r"(?:technical|data|cloud|information security|identity).{0,15}(?:governance|compliance|risk) (?:analyst|associate|specialist|coordinator)|"
    r"software strategy|financial engineering (?:&|and) model|model (?:risk|validation|governance)|"
    r"infrastructure.{0,25}(?:financ|capital markets|invest|banking|advisory|energy transition|econom|policy)|"
    r"(?:financ|capital markets|invest|banking|econom|policy).{0,25}infrastructure", re.I)
# 即使命中上面的词，这些仍然是真正的技术岗
REAL_TECH = re.compile(r"\bengineers?\b|developer|architect|scientist|programmer|technician|devops|\bsoc\b|penetration|"
                       r"software engineering|full[- ]?stack|administrator", re.I)
_NEWGRAD = re.compile(r"new grad|recent grad|\b2027\b|graduate program|campus|entry[- ]level|trainee", re.I)


def _gov_tech(title: str) -> bool:
    return bool(GOV_TECH.search(title or "")) and not REAL_TECH.search(title or "")


# Workday 职位挂在多个城市时，列表里的地点只写 “2 Locations”，真正的城市在链接里
_US_SEG_END = re.compile(r"\s(?:" + US_CODES.replace("|CA|", "|") + r")\s*$")   # 链接里的 "Burlington MA"
MULTI_LOC = re.compile(r"\s*\d+\s+locations?\s*", re.I)
# 有相关性但需要核实的信号
REVIEW_SIGNALS = [
    (r"\bintern(ship)?\b|summer analyst", "实习：需确认是否接受 2027 年 5 月毕业生"),
    (r"part[- ]?time|\bpt\b|casual|freelance|occasional", "兼职/临时：可在读期间做，需确认时间"),
    (r"contract|fixed[- ]term|temporary|\btemp\b|secondment|maternity", "合同/临时岗：需确认入职时间"),
    (r"^associate$|^specialist$|^officer$", "头衔过于笼统，需看职位描述"),
    (r"actuar", "精算岗通常要求考试进度"),
]

_hard = [(re.compile(p, re.I), why) for p, why in HARD_EXCLUDE]
_rel = re.compile("|".join(RELEVANT), re.I)
_review = [(re.compile(p, re.I), why) for p, why in REVIEW_SIGNALS]
_it = re.compile(r"\bIT\b")
_entry = re.compile(r"junior|\bjr\b|associate|analyst|entry|graduate|new grad|trainee|débutant|"
                    r"\bi\b|level 1", re.I)


def is_foreign(loc: str) -> bool:
    """地点明确在美国或其他国家（且没有加拿大标志）。"""
    if not loc or CANADA_MARK.search(loc):
        return False
    return bool(FOREIGN_LOC.search(loc) or US_CODE_AT_END.search(loc.strip()))


_WD_SEG = re.compile(r"/job/([^/]+)/")


def _url_location(url: str) -> str:
    """Workday 职位链接 /job/<地点>/<职位> 中的地点段，例如 Canada-Toronto-Ontario、Hong-Kong-Hong-Kong。"""
    m = _WD_SEG.search(url or "") if "myworkdayjobs.com" in (url or "") else None
    return m.group(1).replace("-", " ").strip() if m else ""


def _url_loc_ok(seg: str) -> bool:
    l = seg.lower()
    return bool(_loc.search(l)) or "canada" in l or "ontario" in l or "remote" in l or "multiple" in l


def location_ok(loc: str) -> bool:
    if not loc:
        return True  # 没有地点信息时先不排除，由 classify 标记为需核实
    if is_foreign(loc):
        return False
    # 按整词匹配，避免 "Hamilton" 被 "milton" 误匹配
    return bool(_loc.search(loc.lower())) or bool(REMOTE_CANADA.search(loc))


TARGET_IN_TITLE = re.compile(r"toronto|ottawa|\bGTA\b|mississauga|markham|vaughan|brampton|oakville|"
                             r"richmond hill|burlington|\bON\b|ontario|remote", re.I)
_US_STATES = ("AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|"
              "ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC")
FOREIGN_IN_TITLE = re.compile(
    r",\s*(?:" + _US_STATES + r")\b(?!\s*\d)|\bUSA\b|\bU\.S\.|united states|united kingdom|\bUK\b|"
    r"mexico|brazil|argentina|colombia|bogot[aá]|chile|peru|china|zhejiang|shanghai|beijing|shenzhen|hong kong|"
    r"india|bangalore|bengaluru|mumbai|hyderabad|pune|singapore|malaysia|philippines|manila|indonesia|jakarta|"
    r"vietnam|thailand|bangkok|japan|tokyo|korea|seoul|australia|sydney|melbourne|new zealand|dubai|"
    r"germany|berlin|munich|france|paris|spain|madrid|barcelona|italy|milan|netherlands|amsterdam|poland|warsaw|"
    r"ireland|dublin|switzerland|zurich|belgium|brussels|sweden|stockholm|london\b(?!,?\s*on)|"
    r"calgary|edmonton|vancouver|burnaby|montr[eé]al|laval|qu[eé]bec|winnipeg|halifax|regina|saskatoon|victoria,",
    re.I)


def classify(job: dict):
    """返回 (candidate_status, filter_reason)。candidate_status ∈ relevant / review / irrelevant。"""
    title = (job.get("title") or "").strip()
    loc = job.get("location") or ""
    url = job.get("url") or ""
    t = title.lower()
    multi_by_title = False

    if not loc and (NON_TARGET_URL.search(url) or FOREIGN_URL.search(url)):
        return "irrelevant", "地点不在目标地区（从链接识别）"
    # 普通网页读到的职位常常没有单独的地点，但职位名里带着地点（如 "... Mexico City"、"Fremont, OH"）
    if not loc and not TARGET_IN_TITLE.search(title) and FOREIGN_IN_TITLE.search(title):
        return "irrelevant", f"职位名里的地点不在目标地区：{FOREIGN_IN_TITLE.search(title).group(0).strip(' ,')[:30]}"
    # 只写了 "Canada"（全国性雇主常见），城市未知：不排除，但需要核实
    country_only = bool(re.fullmatch(r"\s*(canada|ca|can|multiple locations|various locations)\s*", loc, re.I))
    if country_only:
        loc = ""
    # "2 Locations"：用链接里的首个城市，或职位名里写明的城市判断；都不是目标地区时才排除
    if MULTI_LOC.fullmatch(loc):
        first = _url_location(url)
        if first and _loc.search(first.lower()) and not is_foreign(first) and not _US_SEG_END.search(first):
            loc = first
        elif _loc.search(t):
            loc, multi_by_title = "Toronto", True
        elif first:
            return "irrelevant", f"多地点职位，链接显示的首个地点不在目标地区：{first[:40]}"
        else:
            loc = ""
    url_loc = _url_location(url) if not loc else ""
    if url_loc and not _url_loc_ok(url_loc):
        return "irrelevant", f"地点不在目标地区（链接显示：{url_loc[:40]}）"
    if loc and not location_ok(loc):
        return "irrelevant", f"地点不在目标地区：{loc[:40]}"

    review_reasons = [why for rx, why in _review if rx.search(t)]
    gov_tech = _gov_tech(title)
    if multi_by_title:
        review_reasons.append("多地点职位，需确认是否包含多伦多/渥太华")
    if gov_tech and not _NEWGRAD.search(t) and (
            _it.search(title) or any(rx.search(t) for rx, why in _hard if why == "技术/IT岗")):
        review_reasons.append("科技风险/治理类：需确认技术和经验要求")
    if _it.search(title) and not gov_tech:   # 大写 IT 才算技术岗，避免误伤普通单词
        return "irrelevant", "技术/IT岗"
    if _needs_cpa(t):
        return "irrelevant", "要求已有 CPA 资格"
    for rx, why in _hard:
        if rx.search(t):
            if why == "技术/IT岗" and ARTS_TECH.search(t) and not re.search(r"engineer|developer|software", t):
                continue
            if why == "技术/IT岗" and gov_tech:
                continue
            # “仅限学生”的实习另作处理：实习本身进 review，Co-op/学生岗直接排除
            return "irrelevant", why
    if not gov_tech and not _rel.search(t):
        return "irrelevant", "职位名没有相关职能关键词"
    if re.search(r"consultant|advisor", t) and not _entry.search(t):
        review_reasons.append("顾问/Advisor 头衔在银行和大公司常是中级岗，需确认是否入门")
    if country_only:
        review_reasons.append("地点只写了 Canada，需确认城市")
    if re.search(r"associate,?\s*[-–]?\s*(?:investment banking|capital markets|m&a|mergers|corporate banking|"
                 r"leveraged finance|equity research|global banking)|(?:investment banking|m&a|capital markets|"
                 r"corporate banking|leveraged finance)\s+associate", t, re.I):
        review_reasons.append("投行/资本市场 Associate 级别，通常要求 MBA 或 2–3 年分析师经验")
    src = str(job.get("source") or "")
    local_emp = TARGET_IN_TITLE.search(job.get("employer") or "")   # 如 City of Mississauga、Toronto Hydro
    if not loc and not url_loc and src and not src.startswith("channel:") and not local_emp:
        # 没写地点的（招聘页、或像 Lululemon 那样只写门店名的招聘系统）：跨国公司常列全球职位，先放“需要核实”
        # Job Bank 等外部渠道本身只列加拿大职位，不受影响
        review_reasons.append("没写地点，需确认是否在加拿大/目标城市")
    if review_reasons:
        return "review", "；".join(review_reasons)
    if not loc:
        return "relevant", "职能相关；地点未注明"
    return "relevant", "职能与地点相关"


def title_ok(title: str) -> bool:
    """旧接口：职位名层面是否“可能相关”（不看地点）。"""
    st, _ = classify({"title": title, "location": "Toronto"})
    return st == "relevant"


def relevant(job: dict) -> bool:
    """旧接口：保留给旧报告字段 relevant 使用，等价于 candidate_status == relevant。"""
    return classify(job)[0] == "relevant"


# ---------- 与 Claire 的匹配度（用于排序，0–100） ----------
# Claire：U of T 经济学 + 艺术史，2027 年 5 月毕业，有 PwC 审计实习和画廊实习。
# 排序看岗位本身是否适合她，雇主层级（P0/P1/P2）只在分数接近时起一点作用。
_FIT_ENTRY = re.compile(r"new grad|graduate|\b2027\b|campus|junior|\bjr\b|entry|trainee|rotational|"
                        r"development program|leadership program|\bassociate\b|analyst\s*(i|1)\b|"
                        r"coordinator|assistant|\bintern", re.I)
_FIT_CORE = re.compile(r"audit|accounting|accountant|financial analyst|finance|fp&a|financial reporting|"
                       r"econom|valuation|investment|research analyst|risk|compliance|treasury|tax|"
                       r"actuar|underwrit|consult|strategy|business analyst|data analyst|analyst|"
                       r"reconcil|assurance|fund account|fund admin|fund services|investment operations|"
                       r"trade support|settlements? (?:analyst|associate|specialist|officer)|\bkyc\b|\baml\b|"
                       r"anti-money|financial crime|financial operations|accounts (?:payable|receivable)|"
                       r"financial officer|budget officer|treasury|"
                       r"governance|regulatory|internal control|\bgrc\b|\bsox\b|model validation|privacy|digital trust|"
                       r"market conduct|consumer protection|sanctions|fraud|cyber strategy|policy (?:analyst|advisor|officer|associate)", re.I)
# 新增岗位族：能力对口的协调/运营岗（排序用，不等于满足招聘要求）
_FIT_EXPANDED = re.compile(
    r"data quality|data integrity|data validat|data governance|data steward|master data|cash management|"
    r"payments? operations|transaction operations|budget|pricing|commercial operations|revenue operations|"
    r"sales operations|business operations|business process|process improvement|onboarding|implementation|"
    r"client delivery|proposal|\brfp\b|\bpmo\b|project controls|project analyst|grants?\b|development assistant|"
    r"sponsorship|partnerships|research administrat|product operations|content operations|web content|"
    r"website content|content (?:coordinator|editor|writer)|art handl|preparator|catalogu|cataloger", re.I)
_FIT_GENERIC_ADMIN = re.compile(r"administrative assistant|admin assistant|office (?:administrator|assistant|clerk)|"
                                r"receptionist|front desk|medical (?:office|administrative)|administrative (?:clerk|support)|"
                                r"data entry|clerical", re.I)
_FIT_MANDARIN = re.compile(r"mandarin|cantonese|chinese", re.I)
_FIT_NOT_WEAK = re.compile(r"sales operations|sales support analyst|accounts (?:payable|receivable)", re.I)
_FIT_ARTS = re.compile(r"gallery|museum|curat|art\b|arts\b|exhibit|collections? (?:manager|assistant|technician|"
                       r"coordinator|registrar)|registrar|archiv|cultur|"
                       r"artist|theatre|music|festival|fundrais|development (coordinator|officer|associate)|"
                       r"donor|philanthrop|grant|programs? (coordinator|associate|officer)", re.I)
_FIT_OK = re.compile(r"operations|procurement|purchasing|marketing|communications|project|program|"
                     r"administrat|client service|account services|planning", re.I)
_FIT_WEAK = re.compile(r"sales|customer service|representative|call cent|banking associate|personal banking|"
                       r"teller|receptionist|clerk|cashier|retail", re.I)
_FIT_TARGET = re.compile(r"toronto|ottawa|mississauga|markham|vaughan|brampton|oakville|richmond hill|"
                         r"north york|scarborough|etobicoke|\bGTA\b|burlington|pickering|ajax|whitby|"
                         r"newmarket|aurora|milton", re.I)


def fit_score(rec: dict):
    """返回 (分数, 简短理由)。分数越高越值得 Claire 先看。"""
    title = rec.get("title") or ""
    loc = rec.get("location") or ""
    score, why = 0, []
    if _FIT_TARGET.search(loc):
        score += 30
        why.append("多伦多/渥太华")
    elif re.search(r"remote|hybrid", loc, re.I):
        score += 20
        why.append("可远程")
    elif not loc.strip() or re.fullmatch(r"\s*(canada|ca|can)\s*", loc, re.I):
        score += 10
        why.append("地点待确认")
    else:
        score += 15
    if _FIT_ENTRY.search(title):
        score += 30
        why.append("入门级")
    elif re.search(r"analyst|staff accountant|specialist|officer", title, re.I):
        score += 15          # 常见的初级到中级头衔，需打开确认经验要求
    if re.search(r"new grad|graduate|\b2027\b|campus|rotational|development program|leadership program", title, re.I):
        score += 10
        why.append("应届/项目")
    if _FIT_CORE.search(title):
        score += 25
        why.append("财务/审计/分析")
    elif _FIT_ARTS.search(title):
        score += 25
        why.append("艺术/文化")
    elif _FIT_EXPANDED.search(title):
        score += 22
        why.append("新增岗位族：财务运营/数据/协调")
    elif _FIT_OK.search(title):
        score += 12
        why.append("运营/项目类")
    if _FIT_MANDARIN.search(title):
        score += 5
        why.append("用得上中文")
    if re.search(r"supervisor|manager|\blead\b|head of|director|principal|senior|\bsr\b", title, re.I):
        score -= 30
        why.append("头衔偏资深")
    if _FIT_GENERIC_ADMIN.search(title):
        score -= 15
        why.append("通用行政岗，和财务/分析/艺术方向关系较远")
    if _FIT_WEAK.search(title) and not _FIT_NOT_WEAK.search(title):
        score -= 15
        why.append("偏销售/柜台")
    if re.search(r"\b(ii|2|iii|3)\b", title, re.I) and not re.search(r"\b2027\b", title):
        score -= 5
    if rec.get("candidate_status") == "review":
        score -= 10
    score += {"P0": 3, "P1": 2, "P2": 1}.get(rec.get("tier") or "", 0)
    return max(0, min(100, score)), "、".join(why)


# ---------- 职位类别 → 建议使用的简历版本（7 版；艺术类再分 5 个方向，按职位描述动态组合） ----------
RESUME_VERSIONS = {
    "arts": "Arts_Culture", "audit": "Audit_FinOps", "ib": "IB_Capital_Markets", "consulting": "Consulting",
    "finance": "Finance", "coordination": "Coordination_Client_Ops", "ba": "Business_Analyst",
    "commercial": "Commercial_Product_Ops", "project": "Project_Proposal_Program",
}
_FAMILY = [
    ("arts", r"gallery|museum|curat|exhibit|art handl|preparator|catalogu|cataloger|collections registrar|archiv|cultur|"
             r"\barts?\b|artist|theatre|festival|grants?\b|fundrais|donor|philanthrop|"
             r"development (?:assistant|coordinator|officer|associate)|advancement|"
             r"box office|patron|membership|collections? (?:assistant|coordinator|technician|manager|registrar)"),
    ("audit", r"(?<!data )(?<!data & ai )governance|regulatory(?! organi)|internal control|operational risk|enterprise risk|technology risk|"
              r"third[- ]party risk|risk (?:management|governance|&|and) |cyber|digital trust|privacy|model (?:risk|validation)|"
              r"responsible ai|\bgrc\b|\bsox\b|market conduct|sanctions|fraud|"
              r"audit|assurance|accountant|accounting|reconcil|fund account|fund admin|fund services|"
              r"settlement|trade support|middle office|back office|investment operations|accounts (?:payable|receivable)|"
              r"bookkeep|\btax\b|\bkyc\b|\baml\b|anti-money|financial crime|compliance|(?<!project )controls?\b|"
              r"financial operations|finance operations|payments? operations|payments? analyst|payment processing|"
              r"treasury operations|cash (?:management|operations)|transaction operations"),
    ("ib", r"investment bank|capital markets|equity research|corporate development|m&a|mergers|private equity|"
           r"investment (?:analyst|associate)|portfolio (?:analyst|associate)|wealth|asset management|"
           r"investor relations|sales & trading|trading"),
    ("consulting", r"consult|strategy|strategic|advisory|transformation|business process|process improvement|"
                   r"continuous improvement|operational excellence|change management"),
    ("commercial", r"commercial operations|sales operations|revenue operations|product operations|product coordinator|"
                   r"pricing|merchandis|category (?:analyst|assistant|coordinator|specialist)|inventory|demand planning|"
                   r"planning (?:assistant|analyst|coordinator)|assortment|sales (?:support|analyst|coordinator)"),
    ("project", r"\bpmo\b|project management office|project controls|project (?:coordinator|analyst|assistant|"
                r"administrator)|proposal|\brfp\b|\bbid\b|tender|program (?:assistant|coordinator|administrator|"
                r"associate)|research administrat|research (?:coordinator|office|services|grants?)"),
    ("finance", r"financ|fp&a|treasury|budget|pricing|credit|risk|valuation|revenue|payment|cash|liquidity|"
                r"bank|investment|private client|client engagement|"
                r"underwrit|actuar|insurance|econom|controller|billing|collections officer|commercial"),
    ("coordination", r"onboarding|implementation|content|client service|customer service|customer success|"
                     r"sponsorship|partnerships|event|operations coordinator|administrat|office|mandarin|cantonese|"
                     r"bilingual|coordinator"),
]
_FAMILY = [(k, re.compile(p, re.I)) for k, p in _FAMILY]

# 艺术机构内部的方向：不同方向突出不同经历（由事实库动态组合）
ARTS_BRANCHES = [
    ("Development", r"grant|fundrais|donor|philanthrop|development|advancement|sponsor|membership|stewardship"),
    ("Arts Marketing", r"marketing|communications|content|digital|social media|audience|box office|patron|"
                       r"publicity|media"),
    ("Arts Finance", r"financ|accounting|accountant|bookkeep|budget|payroll|controller"),
    ("Museum Administration", r"administrat|registrar|collections|archiv|research|office|program|coordinator|"
                              r"records|database"),
]
ARTS_BRANCHES = [(k, re.compile(p, re.I)) for k, p in ARTS_BRANCHES]


def arts_branch(title: str) -> str:
    for k, rx in ARTS_BRANCHES:
        if rx.search(title or ""):
            return k
    return "Gallery / Exhibition"


ARTS_EMPLOYER = re.compile(r"gallery|museum|\bart\b|\barts\b|theatre|theater|symphony|orchestra|opera|ballet|"
                           r"festival|cultur|heritage|\bago\b|\brom\b|canada council|artscape", re.I)


def resume_version(title: str, employer: str = "") -> str:
    fam = resume_family(title)
    # 艺术机构里的财务、行政、市场、协调岗：用艺术版并按方向组合
    if fam in ("audit", "finance", "coordination", "ba") and ARTS_EMPLOYER.search(employer or ""):
        fam = "arts"
    v = RESUME_VERSIONS[fam]
    return f"{v} · {arts_branch(title)}" if fam == "arts" else v


# 只靠这些通用头衔被选中、没有命中任何职能关键词的职位，资格不能给 A/B（职能是否对口要人看）
FAMILY_REASONS = ("财务/审计/分析", "艺术/文化", "新增岗位族", "运营/项目类")


def resume_family(title: str) -> str:
    """按职位名归类，返回简历版本的类别键（arts / audit / ib / consulting / finance / ba）。"""
    for k, rx in _FAMILY:
        if rx.search(title or ""):
            return k
    return "ba"
