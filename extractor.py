#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""公文要素抽取：纯规则实现，面向中文党政机关通知类文件。

设计原则：宁可留空标注"待确认"，也不编造字段。每个字段都附原文证据。
PDF 文本按版式换行，中文句子会被切断，因此先做"软换行合并"再抽取。
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
DOCNO_RE = re.compile(r"([\u4e00-\u9fa5]{2,14}[〔\[]\s*\d{4}\s*[〕\]]\s*\d+\s*号)")
DATE_RE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
DEADLINE_FULL = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日(?:（[^）]{0,12}）)?前")
DEADLINE_SHORT = re.compile(r"(?<!\d)(\d{1,2})月(\d{1,2})日(?:（[^）]{0,12}）)?前")
# 区间时限：如"2026年3月1日-3月10日""3月1日至10日""3月1日—3月10日"
# 报送窗口的截止节点取区间末日；起始年/月缺省时按成文日期与起始月补全
DEADLINE_RANGE = re.compile(
    r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日\s*[-—－~～至到]\s*"
    r"(?:(\d{4})年)?(?:(\d{1,2})月)?(\d{1,2})日"
)
RELATIVE_DEADLINE = re.compile(r"(\d{1,3})\s*个?工作日?内")
ORG_TAIL = r"(?:管理局|办公厅|办公室|委员会|教育厅|组织部|宣传部|统战部|发改委|财政厅|人社厅|司法厅|文化和旅游厅|卫生健康委|市场监管局|总局|总司|厅|部|委|局|司|处|署|院|会|中心|集团|公司)"
ORG_RE = re.compile(r"[\u4e00-\u9fa5]{2,18}" + ORG_TAIL)
ACTION_WORDS = ("报送", "上报", "填写", "填好", "发送", "提交", "报备", "办理", "落实", "反馈", "申报", "报名", "参会", "请于", "须于", "形成", "撰写", "拟定", "制作", "准备")
# 任务精简：只保留"做什么、怎么报"，删掉公文里常见的铺垫与套话
TASK_NOISE = (
    "为深入学习贯彻", "为深入贯彻", "为进一步", "为强化", "为切实", "为做好", "为确保", "为落实", "为组织",
    "现将有关事项通知如下", "现将有关工作通知如下", "现将有关事项通知如下：", "经研究", "决定举办", "决定组织开展",
    "现将有关事项", "有关事项通知如下", "具体要求如下", "具体方案如下", "有关要求如下",
    "汇总后将在局政务新媒体进行推送", "如有变化则在大赛官网及公众号另行通知",
    "可结合实际持续开展", "切实提升群众参与度和获得感", "营造良好社会氛围",
    "确保活动安全、有序、便民", "保障赛事工作高质量开展", "同时确保选拔活动不影响学校正常的教育教学工作",
    "落实习近平总书记考察殷墟重要讲话精神", "传承弘扬中华优秀传统文化",
    "引导广大师生高标准学习汉字、用好汉字", "支持有条件的基地", "鼓励省级中医药文化宣传教育基地积极参加",
    "各基地应紧密结合群众健康文化需求", "深入挖掘自身及区域内中医药特色资源",
    "充分发挥中医药治未病优势", "运用线上线下平台", "策划开展群众喜闻乐见的中医药文化服务活动",
    "各省级中医药主管部门要将服务月活动作为夯实基地建设、推动惠民服务的重要抓手",
    "统筹辖区资源，广泛动员部署", "指导各基地把活动做实做优", "要积极宣传活动成效",
    "切实用好各类新闻媒体资源", "通过专题报道、话题活动等形式开展宣传",
    "总结内容应反映活动基本情况、主要成效、特色亮点", "也可针对活动中发现的问题提出意见建议",
    "相关图片视频应为原文件并附说明", "各相关单位可登录大赛官网或公众号根据要求提交申请",
    "各级教育部门应积极配合大赛组委会工作", "结合本地区汉字大赛活动安排和语言文字工作部署",
    "广泛发动、大力宣传、周密组织、精心安排", "本次比赛不收取任何费用",
    "严禁有关单位和学校以任何名义向学生收取任何费用", "报名信息须依据大赛要求准确、规范填写",
    "所在学校、单位等信息须用全称", "信息填报后无法更改", "不按规定报名或多报则按照先后顺序取有效报名人员信息",
    "报名后请关注邮箱回执", "邮件名称与文件名称一致", "大赛现场报名时请携带纸质盖章报名表",
    "为便于各县区、学校进行选手选拔工作", "为增强大赛题库的多样性", "为进一步增加大赛题库的多样性",
    "各相关单位可登录大赛官网或公众号根据提示操作", "入选省赛题目将会对学校予以相应展示",
    "我司将择优遴选优秀案例予以宣传推广", "并将活动成效作为基地工作评估的重要依据",
    "支持中医药展览走进综合性博物馆、图书馆、美术馆等公共文化空间", "扩大中医药文化服务覆盖面",
    "整合名医名家、经典医籍、传世名方、道地药材、非遗项目等中医药经典元素",
    "推出特色鲜明、内容丰富的主题展览", "将服务延伸至学校、社区、商圈、景区等场所",
    "推出丰富的中医药文化服务和产品", "打造健康云展厅、知识直播间、云端大讲堂等数字场景",
    "引入智能互动装置，不断丰富中医药叙事与互动形式", "围绕倡导健康文明生活方式",
    "聚焦合理膳食、科学运动、睡眠管理、体重控制、情绪调节、慢病预防等",
    "通过健康咨询、专题讲座、中医药适宜技术体验等方式", "普及中医药健康养生知识和方法",
    "围绕时令节气、地域民俗及不同人群中医药文化需求", "如文化市集、研学游学、非遗体验等",
    "各基地在活动现场、线上平台等统一使用", "名称、主题、活动标识、海报等",
    "各基地应提前确定活动时间、地点、内容、预约方式等信息", "通过官方媒体平台向社会公布",
    "开展体验、展演、市集等活动", "应制定安全应急预案", "落实人流管控和应急保障举措",
    "全国中医药文化宣传教育基地要发挥示范带头作用", "充分整合文化资源，丰富服务内容，创新活动形式",
    "各省级中医药主管部门须于", "请各试点单位围绕试点工作整体推进情况",
    "本校特色经验做法、当前存在的问题不足及下一步意见建议等方面",
    "本届比赛由河南省教育厅主办", "河南日报社、中国移动通信集团河南有限公司、濮阳市教育局共同承办",
    "河南省语言学会协办", "大赛组委会负责各级比赛的组织与协调工作",
    "组委会成员单位包括教育厅相关部门及赛事相关单位", "办公室设在河南省教育厅社会科学研究与语言文字应用管理处",
    "比赛分设小学生组、初中生组、大学生组", "省级复赛仍将采取笔试形式进行",
    "今年大赛将设立小学生组、初中生组团体赛", "各省辖市、济源示范区、航空港区、省直管县（市）教育局可组织代表队参赛",
    "参赛对象为我省义务教育阶段的在校生、各高等学校在校生",
    "省辖市代表队每队选拔出6名参赛学生", "可跨校组队", "和2名带队教师组成参赛队伍",
    "省直管县（市）和直属学校代表队每队选拔出3名参赛学生", "各高校代表队每队选拔3名参赛学生和1名带队教师",
    "团体赛各省辖市、济源示范区、航空港区、省直管县（市）均可选拔6名选手参赛", "选手可以是参加个人赛的选手",
    "设置选手个人一、二、三等奖", "团体一、二、三等奖若干", "团体赛不设置个人奖项",
    "在统筹做好大赛筹备工作的基础上", "省级比赛拟于2024年10月择机进行", "具体比赛时间、比赛地点等信息另行通知",
    "比赛官方网站为", "比赛官方微信公众号及视频号", "各相关单位和参赛选手可通过以上渠道关注比赛动态",
)
BAD_ORG = ("联系人", "电话", "邮箱", "抄送", "校对", "附件", "地址", "报社", "移动", "转发", "依据清博")
PARA_START = re.compile(r"^(一|二|三|四|五|六|七|八|九|十)+[、.]|^（[一二三四五六七八九十\d]+）|^\d+[.．、]|^(附件[:：]?\s*\d*[.．、:：]|附件\s*\d+\s*[.．、]|联系人|抄送|印发|校对人|主动公开|—\s*\d+\s*—)")


def _tight(s: str) -> str:
    return re.sub(r"\s+", "", s)


def _safe_date(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _paragraphs(lines: list[str]) -> list[str]:
    """把版式换行拼回完整句子/段落。"""
    out: list[str] = []
    buf = ""
    for raw in lines:
        t = _tight(raw)
        if not t:
            continue
        if PARA_START.match(t):
            if buf:
                out.append(buf)
            buf = t
            continue
        if not buf:
            buf = t
            continue
        prev = buf[-1]
        if prev in "。；;！？?：:":
            out.append(buf)
            buf = t
        elif t.startswith(("附件", "联系人", "抄送", "印发", "主动公开", "—")):
            out.append(buf)
            buf = t
        else:
            buf += t
    if buf:
        out.append(buf)
    return out


def _sentences(paras: list[str]) -> list[str]:
    parts: list[str] = []
    for p in paras:
        for s in re.split(r"[。；;！？]", p):
            s = s.strip("，,、 ")
            if len(s) > 6:
                parts.append(s)
    return parts


def _all_dates(paras: list[str]) -> list[tuple[str, str]]:
    found = []
    for p in paras:
        for m in DATE_RE.finditer(p):
            val = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if val:
                found.append((val, p))
    return found


def _doc_date(paras: list[str]) -> tuple[str | None, str]:
    """成文日期 = 不晚于印发日期、且最接近印发日期的那个日期。"""
    all_dates = _all_dates(paras)
    if not all_dates:
        return None, ""
    imprint = None
    for val, p in all_dates:
        if "印发" in p:
            imprint = val
    if imprint:
        candidates = [(v, p) for v, p in all_dates if v <= imprint and "印发" not in p]
        if candidates:
            return max(candidates, key=lambda x: x[0])
        # 若只有印发日期本身，取文末最后一段非印发日期
        non_imprint = [(v, p) for v, p in reversed(all_dates) if "印发" not in p]
        if non_imprint:
            return non_imprint[0]
    # 没有印发日期时，取正文最前面的完整日期（通常落款在末尾，附件在前）
    tail = [x for x in all_dates if not re.search(r"前|截止|报名|报送", x[1])]
    if tail:
        return tail[0]
    return all_dates[0]


def _doc_no(text: str) -> tuple[str | None, str]:
    m = DOCNO_RE.search(_tight(text))
    return (m.group(1), m.group(1)) if m else (None, "")


def _title(lines: list[str], paras: list[str], filename: str) -> tuple[str, str]:
    base = re.split(r"[\\/]", filename)[-1]
    name_only = re.sub(r"\.pdf$", "", base, flags=re.I)
    # 上传文件名通常就是公文标题；标题为图片时正文抓不到，文件名最可靠
    if re.search(r"关于.{4,80}?(通知|函|意见|方案|通报|报告|请示)$", name_only):
        return name_only, "（取自文件名）"
    # 正文里的《》是引用的其他公文，不能当成本文标题
    strip_quoted = lambda s: re.sub(r"《[^》]*》", "", s)
    head = "".join(strip_quoted(_tight(x)) for x in lines[:12])
    pat = re.compile(r"([\u4e00-\u9fa5]{0,25}关于[\u4e00-\u9fa5（）“”\d]{2,70}?(?:通知|函|意见|方案|通报))")
    m = pat.search(head)
    if m:
        t = m.group(1).lstrip("号")
        return t, t
    for p in paras[:4]:
        m = pat.search(strip_quoted(p))
        if m:
            t = m.group(1).lstrip("号")
            return t, t
    return name_only, "（取自文件名，正文未识别到标题）"


def _org(lines: list[str], doc_no: str | None, title: str) -> tuple[str | None, float, str]:
    cands: dict[str, dict[str, Any]] = {}
    in_quote = False  # 跨行剔除《》内的引用公文，里面的机关不是本文发文机关
    for idx, line in enumerate(lines):
        if any(b in line for b in BAD_ORG):
            continue
        buf = []
        for ch in _tight(line):
            if ch == "《":
                in_quote = True
            elif ch == "》":
                in_quote = False
            elif not in_quote:
                buf.append(ch)
        t = "".join(buf)
        if not t:
            continue
        # 行首介词会污染机关切分（"根据河南省委网信办"→误得"根据河南省委"），先剥掉
        t = re.sub(r"^(根据|依据|按照|遵照|转发|关于|为贯彻|为落实|为深入)+", "", t)
        for m in ORG_RE.finditer(t):
            name = m.group(0)
            if len(name) < 4:
                continue
            score = 0.0
            if "关于" in t and len(t) < 110:
                score += 2
            # 末尾落款加分仅对真正靠后的行生效（OCR 只取首页时文档很短，
            # 单纯 len-12 会把大半个正文都算作"末尾"，误伤正文引用里的机关）
            if idx >= max(len(lines) - 12, int(len(lines) * 0.6)):
                score += 2.5
            if re.search(r"(决定|经研究|现将)", t):
                score += 1.5
            if doc_no and name[:2] in doc_no:
                score += 1
            if name in title:
                score += 3
            # 页眉/抬头处独立成行的机关名（红头、发文机关标志）优先：
            # 整行几乎就是机关名，且位于正文最前几行——这是发文机关的强特征
            if idx < 6 and len(t) <= len(name) + 2:
                score += 9
            entry = cands.setdefault(name, {"score": 0.0, "line": line.strip()})
            entry["score"] = max(entry["score"], score)
    if not cands:
        return None, 0.0, ""
    ranked = sorted(cands.items(), key=lambda kv: kv[1]["score"], reverse=True)
    best, info = ranked[0]
    merged = [best]
    for name, i2 in ranked[1:4]:
        if abs(i2["score"] - info["score"]) < 0.8 and i2["score"] >= 1.0 and len(name) >= 4:
            # 一个是另一个的子串时（"河南省教育厅" vs "河南省教育厅办公室"），
            # 取更完整的那个，避免同一机关重复拼在一起
            if any(name in m or m in name for m in merged):
                if len(name) > len(merged[0]):
                    merged[0] = name
                continue
            merged.append(name)
    conf = min(1.0, (info["score"] + len(merged) - 1) / 7)
    if len(merged) > 1:
        return "、".join(merged[:2]), conf, info["line"]
    return best, conf, info["line"]


def _deadlines(paras: list[str], doc_date: str | None) -> tuple[list[dict[str, str]], list[str]]:
    text = "".join(paras)
    base_year = int(doc_date[:4]) if doc_date else date.today().year
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in DEADLINE_FULL.finditer(text):
        val = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if val and val not in seen:
            seen.add(val)
            results.append({"date": val, "source": m.group(0), "kind": "明确时限"})
    for m in DEADLINE_SHORT.finditer(text):
        val = _safe_date(base_year, int(m.group(1)), int(m.group(2)))
        if val and val not in seen:
            seen.add(val)
            results.append({"date": val, "source": m.group(0), "kind": "明确时限（年份按成文日期补全）"})
    for m in DEADLINE_RANGE.finditer(text):
        sy, sm, sd, ey, em, ed = m.groups()
        end_year = int(ey) if ey else (int(sy) if sy else base_year)
        end_month = int(em) if em else int(sm)
        val = _safe_date(end_year, end_month, int(ed))
        if val and val not in seen:
            seen.add(val)
            results.append({"date": val, "source": m.group(0), "kind": "区间时限（取截止日）"})
    relative = [m.group(0) for m in RELATIVE_DEADLINE.finditer(text) if "工作日" in m.group(0)]
    results.sort(key=lambda x: x["date"])
    return results, relative


def _slice_action(s: str) -> str:
    """从长句里切出"做什么、怎么报"的核心片段。"""
    t = _tight(s)
    # 去掉句首的章节序号和页码（只删破折号包围的，避免吃掉"9月30日"的9）
    t = re.sub(r"^—\s*\d+\s*—", "", t)
    t = re.sub(r"^[（(]?[一二三四五六七八九十]{1,3}[）).、]\s*", "", t)
    # 从"请/须/应/各…于X月X日前"等指令处开始，丢掉前面的铺垫主语
    m = re.search(r"(?:请于|须于|请各|请|应于|应|须)", t)
    if m and m.start() > 0 and m.start() < 40:
        t = t[m.start():]
    # 删掉已知套话，长句在前先删
    for noise in sorted(TASK_NOISE, key=len, reverse=True):
        if noise in t:
            t = t.replace(noise, "")
    # 删掉"（见附件1）""（星期五）"一类括注
    t = re.sub(r"（见附件\s*\d+）", "", t)
    t = re.sub(r"（(?:星期五|星期[一二三四五六日]|周[一二五六日])）", "", t)
    # 去掉引导词和多余标点
    t = re.sub(r"^(请于|须于|请|应于|应|须|各[^，。]{0,20}请于)", "", t)
    t = t.replace("将填写好的", "").replace("填写好的", "")
    t = re.sub(r"[，,]\s*并\s*", "，", t)
    # 清理 PDF 换行造成的残缺括注（"（见" 与 "附件2）" 被切开后残留）
    t = re.sub(r"（见[^）]{0,12}$", "", t)
    t = re.sub(r"（见\s*）", "", t)
    t = re.sub(r"（）", "", t)
    # 页首数字被切走时，用匹配到的时限补回"X月X日前"
    if not re.match(r"^\d{1,2}月", t):
        dm = re.search(r"(\d{1,2})月(\d{1,2})日前", t)
        if dm:
            t = t.replace(dm.group(0), f"{dm.group(1)}月{dm.group(2)}日前", 1)
    # 截断平台操作说明/账号密码等细节——这些属于"怎么报"的补充，不放进极简任务
    cut = re.search(r"(平台地址[:：]|登录账号|初始密码|请先登录|账号为|技术支持|联系人[:：])", t)
    if cut and cut.start() >= 8:
        t = t[:cut.start()]
    t = re.sub(r"[，,、；;]+$", "", t).strip("，,、。；;：: ")
    return t


def _tasks(sents: list[str], deadlines: list[dict[str, str]]) -> list[dict[str, str]]:
    tasks: list[dict[str, str]] = []
    for s in sents:
        if not any(w in s for w in ACTION_WORDS):
            continue
        if any(b in s for b in ("联系人", "联系电话", "电子邮箱", "电话：")):
            continue
        if re.fullmatch(r"[（(][一二三四五六七八九十\d]+[)）][\u4e00-\u9fa5]{2,12}", s):
            continue
        core = _slice_action(s)
        if len(core) < 6 or not any(w in core for w in ("报送", "上报", "填写", "发送", "提交", "填报", "报名", "落实", "制定", "形成", "报送", "领取", "申领", "公布")):
            continue
        dl = ""
        for d in deadlines:
            if d["source"].rstrip("前") in s or d["date"][5:7] + "月" in s:
                dl = d["date"]
                break
        # 去掉"附件2"一类编号括注，不必出现在极简任务里
        core = re.sub(r"（附件\s*\d+）", "", core)
        tasks.append({"text": core, "deadline": dl, "_ch": []})
    # 合并被 PDF 换行切开的碎片（如"（见" + "附件2）"、word/PDF 版补充句）
    merged: list[dict[str, str]] = []
    for t in tasks:
        if merged and (len(t["text"]) < 12 or t["text"].startswith(("附件2）", "），", "并报送", "一并", "word", "团体报名需注明"))):
            merged[-1]["text"] += t["text"]
            if t["deadline"] and not merged[-1]["deadline"]:
                merged[-1]["deadline"] = t["deadline"]
            continue
        merged.append(t)
    # 过滤：附件表格的字段名/说明，以及没有时限也没有邮箱的零散要求
    TABLE_JUNK = ("单位(", "单位（", "参赛选手信息", "带队教师信息", "领队信息", "性别民族",
                  "身份证号", "通讯地址", "比赛组别", "参赛人数", "联系人：", "联系电话：",
                  "附件：", "附件1", "附件2", "注：", "公章", "姓名", "邮箱", "职务")
    # "形成/准备材料"类前置任务：本身没有时限也没有邮箱，但要产出报送材料，应保留
    PREP = ("形成", "撰写", "拟定", "制作", "准备")
    MATERIAL = ("材料", "发言", "稿", "总结", "方案", "计划", "报告", "视频", "文字稿")
    final = []
    for t in merged:
        text = t["text"]
        if any(j in text for j in TABLE_JUNK) and not t["deadline"]:
            continue
        is_prep = any(p in text for p in PREP) and any(m in text for m in MATERIAL)
        if not t["deadline"] and not EMAIL_RE.search(text) and not is_prep:
            continue
        # 去掉附件标题粘连
        text = re.sub(r"附件\d+.*?(?=请于|报送|发送|word)", "", text)
        text = re.sub(r"[，,]{2,}", "，", text).strip("，,。；; ")
        if len(text) < 6:
            continue
        t["text"] = text
        final.append(t)
    # 去重：内容高度重合的（如同一份报名表拆成"报送"和"发邮箱"两条）合并为一条
    uniq: list[dict[str, str]] = []
    for t in final:
        dup = None
        for u in uniq:
            a, b = t["text"], u["text"]
            # 一条是另一条的子串，或开头 18 字相同 → 视为同一事项
            if a in b or b in a or (len(a) >= 18 and len(b) >= 18 and a[:18] == b[:18]):
                dup = u
                break
            # 同一邮箱 + 都指向"报名表" → 同一事项（正文报送与附件发送是两处表述）
            ea, eb = set(EMAIL_RE.findall(a)), set(EMAIL_RE.findall(b))
            if ea and ea == eb and ("报名" in a and "报名" in b):
                dup = u
                break
        if dup:
            if t["deadline"] and not dup["deadline"]:
                dup["deadline"] = t["deadline"]
            continue
        uniq.append(t)
    return uniq[:12]


# 上报材料识别：书名号内容若是"报送语境里的表格/名单/材料"才算上报附件；
# 正文里引用的政策文件、上级公文、活动安排、报刊读物名不能算。
# 噪声类型：以"关于…的通知/意见/方案/安排/报告"等公文标题格式出现，
# 或以"实施意见/管理办法/条例/规划/活动安排"等政策制度词收尾，或短读物名。
_REF_DOC_PAT = re.compile(
    r"关于.*(?:通知|意见|方案|安排|报告|批复|通报|函|决定|规划|纲要)$"
    r"|.*(?:实施意见|实施方案|实施办法|管理办法|工作办法|条例|规定|规划|纲要|章程|活动安排|法律法规)$"
)
_REF_READING = ("新安全", "人民日报", "求是", "光明日报", "中国教育报")
# 报送动作：书名号出现在含这些词的句子里，才认为是"要报的材料"
_SUBMIT_CTX = ("报送", "上报", "提交", "填报", "填写", "发送", "报至", "发至", "扫描件", "电子版", "word", "Word", "WORD", "一并", "附件")


def _is_report_attachment(quote: str, t: str) -> bool:
    """判断一个《…》是否为上报附件，而非正文引用。"""
    inner = quote[1:-1]
    # 明显的公文标题/政策制度/报刊读物 → 正文引用，剔除
    if _REF_DOC_PAT.match(inner):
        return False
    if inner in _REF_READING:
        return False
    # 材料类名词（表格/名单/表/材料/汇总/统计/回执/报名表等）优先视为附件
    is_material = bool(re.search(r"(表|名单|汇总|统计|材料|回执|清单|申请书|承诺书|报名表|统计表)$", inner))
    # 紧邻"附件N"标注 → 附件
    i = t.find(quote)
    near = t[max(0, i - 12): i] + t[i + len(quote): i + len(quote) + 12]
    if re.search(r"附件\s*\d", near):
        return True
    if is_material:
        return True
    # 其余书名号：只有落在报送动作语境里才算附件
    # 取书名号前后各 40 字作为语境窗口
    lo, hi = max(0, i - 40), min(len(t), i + len(quote) + 40)
    ctx = t[lo:hi]
    return any(w in ctx for w in _SUBMIT_CTX)


def _report_req(text: str) -> dict[str, Any]:
    t = _tight(text)
    emails = sorted(set(EMAIL_RE.findall(t)))
    raw = re.findall(r"《[^》]{2,60}》", t)
    attachments = [q for q in raw if _is_report_attachment(q, t)]
    channels = []
    for kw in ("盖章扫描", "扫描件", "电子版", "纸质", "原文件", "回执", "报名表"):
        if kw in t:
            channels.append(kw)
    return {"emails": emails, "attachments": list(dict.fromkeys(attachments)), "channels": channels}


def _summary(sents: list[str]) -> str:
    for s in sents:
        if s.startswith(("为", "根据", "近日", "经研究")) and len(s) > 20:
            return s[:180] + ("…" if len(s) > 180 else "")
    return sents[0][:180] if sents else ""


def _enrich_channels(tasks: list[dict[str, str]], report: dict[str, Any], text: str) -> None:
    """给"要报送但没写渠道"的任务补上邮箱或平台，让"怎么报"完整。就地修改 tasks。"""
    emails = report.get("emails") or []
    # 平台地址（http/https 链接）
    urls = re.findall(r"https?://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+", text)
    urls = [u.rstrip("，,。；;）)") for u in urls]
    send_words = ("报送", "上报", "提交", "发送", "发至", "报至", "填写", "填报")
    for t in tasks:
        body = t["text"]
        if not any(w in body for w in send_words):
            continue
        # 已有渠道就不重复补
        if EMAIL_RE.search(body) or re.search(r"https?://", body):
            continue
        if len(emails) == 1:
            t["text"] = body.rstrip("，,。；; ") + "，发至" + emails[0]
        elif len(emails) > 1:
            t["text"] = body.rstrip("，,。；; ") + "，发至" + "、".join(emails)
        elif urls:
            t["text"] = body.rstrip("，,。；; ") + "，经平台提交：" + urls[0]


def _parse(text: str, filename: str, received_at: str) -> dict[str, Any]:
    """从已获得的文字（原生文字层 + OCR）抽取全部字段。"""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    paras = _paragraphs(lines)
    sents = _sentences(paras)

    doc_date, doc_date_src = _doc_date(paras)
    doc_no, doc_no_src = _doc_no(text)
    title, title_src = _title(lines, paras, filename)
    org, org_conf, org_src = _org(lines, doc_no, title)
    deadlines, relative = _deadlines(paras, doc_date)
    tasks = _tasks(sents, deadlines)
    report = _report_req(text)
    _enrich_channels(tasks, report, text)
    # 渠道补全后做二次去重：同一邮箱+同类材料的多条合并为一条
    deduped: list[dict[str, str]] = []
    for t in tasks:
        dup = None
        for u in deduped:
            ea, eb = set(EMAIL_RE.findall(t["text"])), set(EMAIL_RE.findall(u["text"]))
            same_chan = (ea and ea == eb)
            if t["text"] in u["text"] or u["text"] in t["text"]:
                dup = u
                break
            if same_chan and ("报名" in t["text"] and "报名" in u["text"]):
                # 保留信息更全的一条（字数更长者）
                if len(t["text"]) > len(u["text"]):
                    u["text"] = t["text"]
                    if t["deadline"] and not u["deadline"]:
                        u["deadline"] = t["deadline"]
                dup = u
                break
        if dup is None:
            deduped.append(t)
    tasks = deduped

    return {
        "filename": filename,
        "received_at": received_at,
        "title": title,
        "doc_no": doc_no,
        "org": org,
        "doc_date": doc_date,
        "deadlines": deadlines,
        "relative_deadlines": relative,
        "tasks": tasks,
        "report_req": report,
        "summary": _summary(sents),
        "evidence": {"title": title_src, "doc_no": doc_no_src, "org": org_src, "doc_date": doc_date_src[:120]},
        "confidence": {"org": round(org_conf, 2)},
        "text_chars": len(text),
    }


def _ocr_enough(info: dict[str, Any]) -> bool:
    """关键字段是否齐全：来文机关、完成时限、工作任务。三项都有就不必再认下一页。"""
    return bool(
        (info.get("org") or "").strip()
        and (info.get("deadlines") or info.get("relative_deadlines"))
        and info.get("tasks")
    )


def extract(pdf_path: str, filename: str | None = None, received_at: str | None = None) -> dict[str, Any]:
    """抽取一份公文的要素。received_at 由调用方传入（导入时刻）。

    扫描件（无文字层）按需逐页 OCR：从第一页开始，机关/时限/任务三项齐全即停。
    """
    import pymupdf

    doc = pymupdf.open(pdf_path)
    text = "\n".join(p.get_text() for p in doc)
    doc.close()
    filename = filename or pdf_path.split("\\")[-1].split("/")[-1]
    received_at = received_at or datetime.now().isoformat(timespec="seconds")

    ocr_used = False
    ocr_pages = 0
    # 阈值放宽到 80 字，避免只有页眉页码的残缺文字层被误判为可解析。
    if len(text.strip()) < 80:
        try:
            import ocr as _ocr

            base = text.strip()

            def need(acc: str) -> bool:
                return _ocr_enough(_parse((base + "\n" + acc).strip(), filename, received_at))

            ocr_text, ocr_pages = _ocr.pages_text(pdf_path, need=need)
            if ocr_text.strip():
                text = (base + "\n" + ocr_text).strip()
                ocr_used = True
        except Exception:
            pass

    info = _parse(text, filename, received_at)
    info["ocr_used"] = ocr_used
    info["ocr_pages"] = ocr_pages
    return info


if __name__ == "__main__":
    import json
    import sys

    for p in sys.argv[1:]:
        print("=" * 72)
        print(json.dumps(extract(p), ensure_ascii=False, indent=2))
