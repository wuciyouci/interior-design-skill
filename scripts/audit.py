#!/usr/bin/env python3
"""interior-design L2 审计 — L1 通用+领域专项 + Consistency Check（v7.0.0 升级）

用法:
  python audit.py <SKILL.md路径>          # L1 文件审计 + 文件级一致性检查
  python audit.py --prompt <提示词文本>    # L2 提示词运行时一致性检查 (PASS/WARN/FAIL)
  python audit.py --prompt-file <文件路径> # 同上，从文件读提示词
"""
import sys, re, json
from pathlib import Path

# === 文件级检查数据 ===
ABSOLUTE_CLAIMS = ["100%复刻", "100% 复刻", "100%还原", "100% 还原", "绝对一致",
                   "绝对相同", "保证复刻", "完全一致", "100%保持一致", "像素级 100%"]
ABSOLUTE_RULE_WORDS = ["不可妥协", "永不单吊灯", "必须严格执行的硬约束"]
HARD_601030 = [r"必须.*(?:60%|30%|10%).*比例", r"60%.*30%.*10%.*硬约束", r"严格.*(?:60/30/10|60\s*/\s*30\s*/\s*10)"]

# === 运行时提示词检查数据（可扩展）===
# 高风险漂移对：目标风格 -> (核心特征, 漂移特征, 默认色温K)
# v1.3.0 市场实况校准：modern minimalist 色温 4000K→3000K（无主灯暖光市场主流）；
# mid-century modern 补骨骼线柜门/洞石；cream style 补肤感哑光；wabi-sabi 补微水泥。
STYLE_DNA_HINTS = {
    "modern minimalist": {
        "core": ["modern minimalist", "clean lines", "matte white", "light oak",
                 "linear led", "no main light", "3000k", "black steel", "linear lighting", "integrated storage"],
        "drift": ["walnut", "rattan", "caramel leather", "brass", "mustard yellow",
                  "deep green", "edison", "2700k", "tapered", "danish", "mid-century"],
        # 现代简约有两档：无主灯 2700-3000K（配方表）/ 有主灯 3500-4000K（色温规则表）。
        # 原先只存单一 3000，按 3500-4000K 写的提示词会被误判偏离。
        "preferred_k_bases": [2700, 3000, 4000],
    },
    "mid-century modern": {
        "core": ["mid-century", "walnut", "teak", "rattan", "brass", "mustard",
                 "deep green", "3000k", "tapered leg", "caramel leather", "edison",
                 "bone-inlay cabinet", "travertine"],
        "drift": ["palace", "gilded", "rococo", "ornate classical", "neon",
                  "crystal chandelier", "industrial loft"],
        "preferred_k_bases": [2700, 3000],
    },
    "cream style": {
        "core": ["cream", "milk apricot", "beige", "curved", "soft healing", "3000k",
                 "matte skin-feel cabinet", "cocoa egg milk"],
        "drift": ["cold gray", "industrial", "sharp angular", "dark walnut dominant"],
        "preferred_k_bases": [2700, 3000],
    },
    "wabi-sabi": {
        "core": ["wabi-sabi", "plaster", "linen", "beige", "terracotta", "natural aging",
                 "imperfection", "microcement"],
        "drift": ["glossy", "polished luxury", "neon", "saturated bright color", "symmetrical formal"],
        "preferred_k_bases": [2700],
    },
}
# 渲染层词（出现在设计 Prompt 中允许，但不得改变设计层内容）
RENDER_LAYER_WORDS = ["advertising-grade", "studio commercial lighting", "ultra-sharp",
                      "controlled reflections", "polished material detail", "8k", "4k",
                      "ultra hd", "photorealistic", "global illumination", "contact shadows"]
# Material Fidelity 假质感词（v7.0.1：禁止用这些词代替真实材质物理表现）
MF_FAKE_WORDS = ["ultra detailed material", "maximum texture", "extreme texture",
                 "hyper-detailed wood grain", "luxurious material", "premium material",
                 "super realistic material"]
# 灯光层级词：区分主照明层与辅助/重点层（同层级色温冲突检测用）
LAYER_MAIN = ["ambient", "general", "overall", "main light", "linear", "cove", "wash",
              "ceiling", "基础", "主光", "主照明", "线性", "洗墙", "顶光", "主灯"]
LAYER_ACCENT = ["accent", "task", "floor lamp", "pendant", "table lamp", "wall sconce",
                "reading", "art light", "落地灯", "吊灯", "台灯", "壁灯", "重点", "补光", "氛围"]
# 设计层泄漏判断：渲染词 + 设计层改变词同时出现 -> 泄漏（如"为了高级感改成胡桃木"）
DESIGN_CHANGE_LEAK_WORDS = ["改成胡桃木", "升级为胡桃木", "改用2700k", "加入藤编", "为了高级感"]

NEGATION_TOKENS = ["禁止", "不得", "不使用", "无绝对", "不要", "不能", "勿", "不可", "不是", "降级", "修订"]
# 规则名词：当否定词与命中词之间出现这些词时，该句是在【命名/列举规则】而非【真在承诺】
RULE_NOUNS = ["承诺词", "绝对承诺", "措辞", "表述", "等字样", "这类"]


def _find(text, words):
    """查找命中词；只豁免"该句在命名/列举规则"的情形。

    两类必须区分开：
      · 规则声明句（要豁免）：`⑳ 无绝对承诺词（100%复刻/绝对一致等）`、`禁止使用"100%复刻"`
      · 真实承诺句（要抓）：`这张图不可有任何偏差，必须100%复刻原图`

    此前是"整行含任一否定词就整行豁免"，于是真实承诺句只要同行出现
    不可/不能/不是/不要/禁止/不得/勿/降级/修订 中任意一个就被洗白（假 PASS）。
    v7.1.5 已为同一原因删掉过排除集里的裸 `→`，但其余 11 个 token 一直留着。

    判据：否定词须与命中词**同一个小句**（中间不得有 ，。；、 ），且二者之间
    出现规则名词（承诺词/绝对承诺/措辞/表述/这类/等字样），或紧邻（≤6 字）。
    """
    low = text.lower()
    neg = r"(?:" + "|".join(re.escape(t) for t in NEGATION_TOKENS) + r")"
    noun = r"(?:" + "|".join(re.escape(t) for t in RULE_NOUNS) + r")"
    gap = r"[^，。；、\n]{0,%d}"
    exempt = {
        w: [re.compile(neg + gap % 6 + re.escape(w.lower())),
            re.compile(neg + gap % 24 + noun)]
        for w in words
    }
    hits = []
    for w in words:
        wl = w.lower()
        found = False
        for ln in low.split('\n'):
            # 逐【小句】判定：同一行里"规则句 + 真承诺句"混写时，只豁免规则那一句
            for clause in re.split(r'[，。；、]', ln):
                if wl not in clause:
                    continue
                near, rule = exempt[w]
                # 否定词紧邻命中词 → 规则语境；或 该小句在命名规则名词
                if near.search(clause) or rule.search(clause):
                    continue
                found = True
                break
            if found:
                break
        if found:
            hits.append(w)
    return hits


def _count_hard_rules(text):
    """数硬规则条数，兼容两种写法（v7.1.1 接线）：
       A) '### 硬规则N' 小标题式（子技能 / 旧版）
       B) '## …硬规则…' 章节 + 顶格编号列表式（v7 主 SKILL.md）
    """
    a = len(re.findall(r'###\s*硬规则\s*\d', text))
    if a:
        return a
    m = re.search(r'^#{1,3}\s*[^\n]*硬规则[^\n]*$', text, re.MULTILINE)
    if not m:
        return 0
    rest = text[m.end():]
    nxt = re.search(r'^#{1,2}\s+', rest, re.MULTILINE)
    seg = rest[:nxt.start()] if nxt else rest
    return len(re.findall(r'^\d+\.\s+\*\*', seg, re.MULTILINE))


# === L1 + 文件级一致性 ===
def audit(skill_path):
    path = Path(skill_path).resolve()
    if not path.exists():
        return {"error": f"文件不存在: {skill_path}"}
    # 编码回退：同包 output_audit.py 有回退，本脚本原先没有（GBK 保存的 SKILL.md 会崩成"脚本异常"）
    try:
        text = path.read_text(encoding='utf-8-sig')
    except UnicodeDecodeError:
        text = path.read_text(encoding='gbk', errors='replace')

    # === 通用检查（L1，保持原有）===
    lines = text.split('\n')
    fm_m = re.match(r'^---\s*\n(.*?)\n---', text, re.DOTALL)
    fm = {}
    if fm_m:
        for l in fm_m.group(1).split('\n'):
            kv = re.match(r'^(\w+):\s*(.+)', l)
            if kv: fm[kv.group(1)] = kv.group(2).strip().strip('"').strip("'")
        # v7.1.3: 版本已迁至 metadata.version（框架支持的扩展容器），补读嵌套字段
        mv = re.search(r'^[ \t]+version:\s*["\']?([\d.]+)', fm_m.group(1), re.MULTILINE)
        if mv:
            fm['version'] = mv.group(1)

    refs_dir = path.parent / 'references'
    vers_dir = path.parent / 'versions'
    check_dirs = [path.parent] + ([refs_dir] if refs_dir.is_dir() else []) + ([vers_dir] if vers_dir.is_dir() else [])
    ghost = []
    for p in re.findall(r'[参见参考]+\s*[`]*([\w/\-\.]+\.md)', text):
        p1 = p.split('/', 1)[1] if '/' in p else p
        if re.search(r'[XYZ]', p1):
            continue  # 模板占位引用（如 SKILL-vX.Y.Z.md）不算幽灵
        if not any((d / p).exists() or (d / p1).exists() for d in check_dirs): ghost.append(p)

    triggers = re.findall(r"'\w[\w\d\s]*'", fm.get('description',''))
    desc_len = len(fm.get('description',''))

    generic = {
        "行数": {"value": len(lines), "hard_pass": len(lines)<=1500, "recommended_pass": len(lines)<=500},
        "frontmatter": {"parse_ok": bool(fm_m), "version": fm.get('version'), "version_semver": bool(re.match(r'^\d+\.\d+\.\d+', fm.get('version','')))},
        "description": {"length": desc_len, "over_500": desc_len>500},
        "触发词": {"count": len(triggers), "pass": len(triggers)>=5},
        "幽灵引用": {"count": len(ghost), "files": ghost, "pass": len(ghost)==0},
        "references目录": str(refs_dir) if refs_dir.is_dir() else "不存在"
    }

    # 角色判定（v7.1.1 上移至此，供领域专项共用；原先只用在一致性检查里）
    is_root = (path.name == 'SKILL.md' and path.parent.name == 'interior-design')
    is_styles = (path.name == 'SKILL.md' and path.parent.name == 'interior-styles')

    # === 领域专项（L1，保持原有）===
    hardrule_price_ban = bool(re.search(r'禁止.*(?:输出|编造|估算).*(?:价格|单价|市场价)', text))
    budget_rule_price_ok = bool(re.search(r'市场参考', text))
    budget_conflict = hardrule_price_ban and budget_rule_price_ok
    style_rows = len(re.findall(r'^\|\s*\d+\s*\|', text, re.MULTILINE))
    style_complete = style_rows >= 28
    hard_rules = _count_hard_rules(text)
    rules_with_exemption = len(re.findall(r'> 说明[：:]', text))
    has_selfcheck = bool(re.search(r'极简自检', text))  # v7.1.2: 兼容带/不带【】两种写法
    has_brand_ban = bool(re.search(r'禁止.*(?:装修)?品牌', text))
    has_brand_disclaimer = bool(re.search(r'不构成.*推荐|仅用于.*搜索|不主动推荐', text))

    domain = {
        "预算规则冲突": {"detected": budget_conflict, "detail": "硬规则2禁市场价区间·但预算规则写了'市场参考范围'" if budget_conflict else "无冲突"},
        "风格表完整性": ({"count": style_rows, "pass": style_complete, "detail": f"检测到{style_rows}种风格·期望≥28"} if is_styles
                     else {"count": "SKIP", "pass": "SKIP", "detail": "SKIP·非风格表宿主（风格表在 skills/interior-styles/SKILL.md）"}),
        "硬规则数": {"count": hard_rules, "pass": hard_rules>=4},
        "豁免说明": {"count": rules_with_exemption, "detail": "硬规则中含'说明/豁免'的条数"},
        "自检报告格式": has_selfcheck,
        "品牌措辞": {"禁令存在": has_brand_ban, "免责存在": has_brand_disclaimer}
    }

    # === 文件级一致性检查（v7.0.0 新增）===
    claims = _find(text, ABSOLUTE_CLAIMS)
    abs_words = _find(text, ABSOLUTE_RULE_WORDS)
    hard_601030_hits = [m for pat in HARD_601030 for m in re.findall(pat, text)]
    dna_count = len(re.findall(r'^MUST_HAVE:', text, re.MULTILINE))
    has_design_render = bool(re.search(r'Design Layer|Render Layer|DESIGN_RENDER_SEPARATION', text))
    has_consistency_matrix = bool(re.search(r'Cross-Rule Consistency Matrix|跨规则一致性', text))
    has_style_drift = bool(re.search(r'Style Drift|风格漂移', text))

    # DNA 宿主文件要求 28 字段；非宿主文件（主 SKILL）要求引用 Style DNA 即可
    dna_pass = (dna_count >= 28) or (dna_count == 0 and 'Style DNA' in text)
    # is_root / is_styles 已上移到领域专项之前定义（v7.1.1 接线）
    consistency = {
        "绝对承诺词": {"hits": claims, "pass": len(claims) == 0},
        "绝对化规则措辞": {"hits": abs_words, "pass": len(abs_words) == 0, "note": "命中时建议改为条件化表述"},
        "60-30-10硬约束表述": {"hits": hard_601030_hits, "pass": len(hard_601030_hits) == 0, "note": "60/30/10 应为视觉占比参考，非硬比例"},
        "Style DNA 完整性": {"MUST_HAVE字段数": dna_count, "pass": dna_pass, "note": "宿主文件期望≥28字段；非宿主文件检查是否引用DNA"},
        "Design/Render 分离章节": has_design_render if is_root else "SKIP",
        "一致性矩阵章节": has_consistency_matrix if is_root else "SKIP",
        "漂移检测章节": has_style_drift if (is_root or is_styles) else "SKIP",
    }

    result = {"skill": str(path.name), "通用": generic, "领域专项": domain, "consistency": consistency}

    # 目标类型校验：主技能专用检查（触发词/硬规则数/自检报告格式）只对主 SKILL.md 有意义。
    # 此前对 references/ 子技能也一律判 FAIL → 喷 3-4 项假警（误指目标就得到灾难性假信号）。
    # 主 SKILL.md 的可靠特征：文件名 SKILL.md 且含「## 本套工具包含」章节。
    is_skill_md = path.name == 'SKILL.md'
    is_main = is_skill_md and '## 本套工具包含' in text
    if not is_main:
        for sec, key in (("通用", "触发词"), ("领域专项", "硬规则数"),
                         ("领域专项", "自检报告格式"), ("领域专项", "预算规则冲突")):
            # 注意：这几项有的是 dict（带 pass/时间戳），有的是裸布尔
            # （如 自检报告格式 = has_selfcheck），所以只在"存在"上判断，不判断类型
            if sec in result and key in result[sec]:
                result[sec][key] = {
                    "pass": "SKIP",
                    "detail": "SKIP·目标非主 SKILL.md，本项为主技能专用检查",
                }
    # 风格 DNA 完整性：只在**确实有 Style DNA 章节**的文件上判。
    # 此前对每个 references/*.md、每个无 DNA 的子技能都判 FAIL（假警）。
    if 'Style DNA' not in text and isinstance(result.get("consistency", {}).get("Style DNA 完整性"), dict):
        result["consistency"]["Style DNA 完整性"] = {
            "pass": "SKIP",
            "detail": "SKIP·文件内无 Style DNA 章节，完整性无从判定",
        }
    return result

# === 提示词运行时一致性检查（L2）===
def check_prompt(text, target_style=None):
    low = text.lower()
    out = {}

    # 1. 绝对承诺词 -> FAIL
    claims = _find(low, ABSOLUTE_CLAIMS)
    out["ABSOLUTE_CLAIM"] = "FAIL" if claims else "PASS"
    if claims: out["ABSOLUTE_CLAIM_DETAIL"] = claims

    # 2. 风格身份 + 漂移
    style = (target_style or "").lower()
    if style and style in STYLE_DNA_HINTS:
        dna = STYLE_DNA_HINTS[style]
        core_hits = [w for w in dna["core"] if w in low]
        # 漂移检测排除否定/禁止语境（如配方表"不要水晶灯"→ no crystal chandelier 不算漂移特征）
        drift_hits = []
        for w in dna["drift"]:
            wl = w.lower()
            for ln in low.split('\n'):
                if wl in ln and not re.search(r'禁止|不得|不使用|无绝对|不要|不能|勿|不可|不是|no |without|avoid|never|降低|减少', ln):
                    drift_hits.append(w)
                    break
        out["STYLE_IDENTITY"] = "PASS" if core_hits else "WARN"
        if not core_hits: out["STYLE_IDENTITY_DETAIL"] = f"未命中目标风格核心特征: {dna['core'][:4]}"
        out["STYLE_DRIFT"] = "FAIL" if len(drift_hits) >= 3 else ("WARN" if drift_hits else "PASS")
        if drift_hits: out["STYLE_DRIFT_DETAIL"] = f"漂移特征命中{len(drift_hits)}个(≥3判HIGH): {drift_hits}"
    else:
        out["STYLE_IDENTITY"] = "SKIP" if not style else "WARN"
        out["STYLE_DRIFT"] = "SKIP"

    # 3. 色温冲突：同层级冲突检测（v7.0.1）
    #    同一主照明层 4000K+2700K → FAIL；不同照明层（4000K ambient + 2700K accent）→ PASS（layered lighting 允许）
    # 双色温可调（如 "2700K-4000K 可调"）是一个范围值，不是"同层两盏灯"冲突。
    # 此前不做区分 → 常见的可调色温被判 FAIL（且 FAIL 分支原先不写 detail，用户拿到 FAIL 无解释）。
    _k_ranges = [(m.start(), m.end()) for m in re.finditer(r'(\d{4})\s*k\s*[-~–—至到]\s*(\d{4})\s*k', low)]
    def _in_krange(m):
        return any(s <= m.start() and m.end() <= e for s, e in _k_ranges)
    k_values = [int(m.group(1)) for m in re.finditer(r'(\d{4})\s*k', low) if not _in_krange(m)]
    has_4000 = 4000 in k_values
    has_2700 = 2700 in k_values
    has_3000 = 3000 in k_values
    def _ctx(m):
        # 就近层级窗口：前 25 字符（如 "ambient 4000K"）+ 后 45 字符（如 "4000K linear cove"）
        # 窗口不可过宽，否则相邻色温的层级词互相污染
        return low[max(0, m.start()-25): min(len(low), m.end()+45)]
    k_ctx = {k: [] for k in set(k_values)}
    for m in re.finditer(r'(\d{4})\s*k', low):
        k_ctx.setdefault(int(m.group(1)), []).append(_ctx(m))
    def _in_layer(ctx_list, layer_words):
        return any(any(w in c for w in layer_words) for c in ctx_list)
    layered = False
    if has_4000 and has_2700:
        c4, c7 = k_ctx.get(4000, []), k_ctx.get(2700, [])
        c4_main, c4_acc = _in_layer(c4, LAYER_MAIN), _in_layer(c4, LAYER_ACCENT)
        c7_main, c7_acc = _in_layer(c7, LAYER_MAIN), _in_layer(c7, LAYER_ACCENT)
        # 分层 = 一个在主层 + 另一个在辅助层（双方都需有明确层标记）
        layered = (c4_main and c7_acc) or (c4_acc and c7_main)
    if has_4000 and has_2700 and not layered:
        out["LIGHTING_CONSISTENCY"] = "FAIL"
        out["LIGHTING_CONSISTENCY_DETAIL"] = (
            f"同层出现多个色温 {sorted(set(k_values))}K 且无主/辅层级标记 → 判同层冲突。"
            "若确为分层灯光，请显式标注主层/辅助层（main / accent / cove / floor lamp）"
        )
    else:
        out["LIGHTING_CONSISTENCY"] = "PASS"
    if layered:
        out["LIGHTING_CONSISTENCY_DETAIL"] = "多层色温（如 4000K ambient + 2700K accent）→ layered lighting，允许"
    # 风格默认色温偏离 >1000K = WARN（用主层色温比较；用户指定优先，不自动 FAIL）
    main_k = [k for k in k_values if _in_layer(k_ctx.get(k, []), LAYER_MAIN)] or k_values
    if style and style in STYLE_DNA_HINTS:
        bases = STYLE_DNA_HINTS[style].get("preferred_k_bases") or []
        # 判"偏离"用**离最近合规基准的距离**：同一风格的无主灯(2700-3000K)与
        # 有主灯(3500-4000K)是两档，只存单一 preferred_k 时按后一档写的提示词会被误判。
        # 另外：不得把已判定的 FAIL 降级为 WARN。
        if bases and main_k and out["LIGHTING_CONSISTENCY"] != "FAIL":
            dist = min(abs(k - b) for k in main_k for b in bases)
            if dist > 1000:
                out["LIGHTING_CONSISTENCY"] = "WARN"
                out["LIGHTING_CONSISTENCY_DETAIL"] = (
                    f"提示词主层色温 {main_k}K 距 {style} 各合规基准 {bases}K 均 >1000K"
                    "——WARN 提示，用户明确指定则用户优先（P0）"
                )

    # 4. 材质-灯光冲突：深暖木 + 高色温
    has_dark_warm_wood = bool(re.search(r'(walnut|teak|dark oak|深(?:暖)?胡桃|柚木)', low))
    has_cool_light = bool(re.search(r'4000\s*k|5000\s*k|冷白光|cool white', low))
    out["MATERIAL_CONSISTENCY"] = "WARN" if (has_dark_warm_wood and has_cool_light) else "PASS"
    if has_dark_warm_wood and has_cool_light:
        out["MATERIAL_CONSISTENCY_DETAIL"] = "深暖木材+高色温冷光 → 木材易发灰，建议协调或提示用户"

    # 5. 色彩一致性：暖色系词 + 冷色系词同现（饱和度冲突）
    warm_colors = bool(re.search(r'(mustard|caramel|terracotta|burnt orange|芥末黄|焦糖)', low))
    cool_colors = bool(re.search(r'(cool gray|icy blue|steel blue|冷灰)', low))
    out["COLOR_CONSISTENCY"] = "WARN" if (warm_colors and cool_colors and not has_4000) else "PASS"

    # 6. 渲染层泄漏
    leak_hits = [w for w in DESIGN_CHANGE_LEAK_WORDS if w.lower() in low]
    out["DESIGN_RENDER_SEPARATION"] = "FAIL" if leak_hits else "PASS"
    if leak_hits: out["DESIGN_RENDER_SEPARATION_DETAIL"] = f"渲染层试图改变设计层: {leak_hits}"

    # 6.5 Material Fidelity 假质感词（v7.0.1）：禁止以"过度纹理词"代替真实材质物理表现
    mf_hits = [w for w in MF_FAKE_WORDS if w in low]
    out["MATERIAL_FIDELITY"] = "FAIL" if mf_hits else "PASS"
    if mf_hits: out["MATERIAL_FIDELITY_DETAIL"] = f"假质感词（应描述物理表现而非堆纹理强度）: {mf_hits}"

    # 7. 渲染词存在性（P5/P6 表现层）
    rl = [w for w in RENDER_LAYER_WORDS if w in low]
    out["RENDER_LAYER"] = "PASS" if rl else "INFO"
    if not rl: out["RENDER_LAYER_DETAIL"] = "未检测到渲染目标词（可选）"

    return out

def _style_from_args(args):
    """解析 --style <风格名>，供 --prompt/--prompt-file 使用"""
    if '--style' in args:
        i = args.index('--style')
        if i + 1 < len(args):
            return args[i + 1]
    return None

USAGE = ("python audit.py <SKILL.md路径>\n"
         "  python audit.py --prompt <文本> [--style <风格名>]\n"
         "  python audit.py --prompt-file <文件> [--style <风格名>]\n"
         "  python audit.py --help")


def _collect_failures(result: dict) -> list:
    """收集未通过项。

    此前只认键名恰好为 "pass" 的条目，于是 hard_pass / recommended_pass /
    over_500 / detected 四类结果**永远无法影响退出码**——把 SKILL.md 写到 1600 行
    （hard_pass=False）脚本仍报 exit 0。门控漏项与"没检查"等价。
    """
    bad = []
    for sec, vals in result.items():
        if not isinstance(vals, dict):
            continue
        for k, v in vals.items():
            if v is False or (isinstance(v, dict) and v.get("pass") is False):
                bad.append(f"{sec}.{k}")
            elif isinstance(v, dict):
                if v.get("hard_pass") is False:
                    bad.append(f"{sec}.{k}(hard)")
                elif v.get("over_500") is True:
                    bad.append(f"{sec}.{k}(超长)")
                elif v.get("detected") is True:
                    bad.append(f"{sec}.{k}(冲突)")
    return bad


def _die(msg: str, code: int = 2, extra: dict | None = None):
    """错误路径必须非零退出：此前"文件不存在/参数写错"一律 exit 0，
    与同文件下面的 exit(1) 自相矛盾，且 CI 会把错误当通过。"""
    payload = {"error": msg}
    if extra:
        payload.update(extra)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"// ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


if __name__ == '__main__':
    args = sys.argv[1:]

    if not args:
        _die("缺少参数", 2, {"usage": USAGE})
    if args[0] in ('-h', '--help'):
        print(USAGE)
        sys.exit(0)

    mode = args[0]

    # 模式必须出现在首位。此前只看 args[0]，把 `--style X --prompt Y` 这类
    # 顺序写错当成文件路径 → {"error": ...} 且 exit 0，门控形同虚设。
    if mode not in ('--prompt', '--prompt-file'):
        if mode.startswith('--'):
            _die(f"未知参数或参数顺序错误: {mode}", 2, {"usage": USAGE})
        target = Path(mode)
        if not target.is_file():
            _die(f"文件不存在: {mode}", 1, {"usage": USAGE})
        try:
            result = audit(mode)
        except FileNotFoundError:
            _die(f"文件不存在: {mode}", 1)
        except Exception as e:
            _die(f"脚本异常: {str(e)[:200]}", 2)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        bad = _collect_failures(result)
        if bad:
            print(f"// FAIL: {'; '.join(bad)}", file=sys.stderr)
            sys.exit(1)
        sys.exit(0)

    if len(args) < 2:
        _die(f"{mode} 缺少参数", 2, {"usage": USAGE})
    style = _style_from_args(args)
    if mode == '--prompt':
        text = args[1]
    else:
        p = Path(args[1])
        if not p.is_file():
            _die(f"文件不存在: {args[1]}", 1)
        try:
            text = p.read_text(encoding='utf-8-sig')
        except UnicodeDecodeError:
            text = p.read_text(encoding='gbk', errors='replace')
    print(json.dumps(check_prompt(text, style), ensure_ascii=False, indent=2))
    sys.exit(0)
