#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""interior-design 输出审查脚本（output_audit.py）

把 SKILL.md §输出审查机制 的20项审查清单从 LLM 软勾选变成代码确定性检查。
对生成的设计方案/提示词文本做确定性审计，输出 PASS/WARN/FAIL。

用法：
    python output_audit.py --input 方案.txt              # 审查设计方案文本
    python output_audit.py --input 方案.txt --json       # JSON格式输出
    python output_audit.py --input 方案.txt --strict     # 严格模式（WARN也算不通过）
    python output_audit.py --list-checks                  # 列出全部审查项
    python output_audit.py --input 方案.txt --report report.json  # 保存JSON报告
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ============================================================
# 审查词表与正则
# ============================================================

# 抽象词残留（材质/描述中禁止用这些词代替具体描述）
ABSTRACT_WORDS = [
    "精致", "高级", "漂亮", "美观", "大气", "上档次", "有质感",
    "很有感觉", "氛围感", "高级感", "质感满满", "颜值高",
    "luxurious", "premium", "elegant", "gorgeous", "beautiful",
    "exquisite", "sophisticated", "classy"
]

# 绝对承诺词
ABSOLUTE_CLAIMS = [
    "100%复刻", "100% 复刻", "100%还原", "100% 还原",
    "绝对一致", "绝对相同", "保证复刻", "完全一致",
    "像素级", "100%保持一致", "100%还原度"
]

# 假质感词（禁止用这些词代替真实材质物理表现）
FAKE_TEXTURE_WORDS = [
    "ultra detailed material", "maximum texture", "extreme texture",
    "hyper-detailed", "luxurious material", "premium material",
    "super realistic material", "极致纹理", "超强质感"
]

# 预算报价检测（硬规则2：禁止输出品牌和价格，只做比例拆分）
# 匹配：数字+元/块/平米/万 + 价格语境
PRICE_PATTERNS = [
    r"\d+\s*元[\//每]?\s*(平米|平方|块|米|个|件|套)",
    r"\d+\s*块[\//每]?\s*(平米|平方)",
    r"\d+\s*万\s*元",
    r"¥\s*\d+",
    r"￥\s*\d+",
    r"\d+\s*元(?!.*比例|.*拆分|.*占比)",
]

# 尺寸编造检测（硬规则1：未提供房间长宽时不得自行估算）
# 匹配：约/大概/估计 + 数字 + 平米/平方米/㎡
SIZE_ESTIMATE_PATTERNS = [
    r"(约|大概|估计|约摸|差不多)\s*\d+(\.\d+)?\s*(平米|平方米|㎡|m2|m²)",
    r"面积约\s*\d+",
]

# 色温K检测（灯光必带）
COLOR_TEMP_PATTERN = r"\d{3,4}\s*[Kk]\b"

# 配色60/30/10检测
COLOR_RATIO_PATTERNS = [
    r"60\s*[%％].*30\s*[%％].*10\s*[%％]",
    r"60\s*/\s*30\s*/\s*10",
    r"主色\s*60|辅色\s*30|点缀\s*10",
]

# 材质配方检测（地面/墙面/台面/天花/家具材质）
MATERIAL_CATEGORIES = ["地面", "墙面", "台面", "天花", "家具"]
MATERIAL_KEYWORDS = [
    "地板", "地砖", "瓷砖", "木地板", "乳胶漆", "壁纸", "大理石",
    "石英石", "岩板", "石膏板", "木饰面", "肤感", "哑光", "亮光",
    "floor", "wall", "countertop", "ceiling", "tile", "wood", "marble",
    "quartz", "paint", "wallpaper"
]

# 灯光层级词
LIGHTING_MAIN = ["主光", "主照明", "基础照明", " ambient", "general", "main light", "linear", "cove"]
LIGHTING_ACCENT = ["补光", "重点照明", "氛围灯", " accent", "task", "pendant", "floor lamp", "table lamp", "wall sconce"]

# 负面词检测（提示词必带）
NEGATIVE_WORD_HINTS = [
    "negative", "负面词", "排除", "avoid", "no ", "without",
    "不要", "禁止", "无", "低质量", "模糊", "变形", "扭曲"
]

# 完成协议检测
COMPLETION_PROTOCOL = ["STATUS", "REASON", "RECOMMENDATION"]

# 自检报告检测（硬规则4：方案末尾必须附加极简自检报告）
SELF_CHECK_HINTS = ["自检", "自查", "审查", "audit", "checklist", "尺寸数据", "构造建议", "预算部分"]

# 承重墙确认检测（硬规则7：涉及墙体改造必须确认承重墙）
LOAD_BEARING_HINTS = ["承重墙", "拆墙", "墙体改造", "敲墙", "砸墙", "物业确认", "需物业"]

# 户型流程检测（识别→确认→诊断→方案ABC）
FLOORPLAN_FLOW_HINTS = ["户型识别", "户型确认", "户型诊断", "方案A", "方案B", "方案C", "ABC"]

# 酷家乐搜索公式四要素（风格+空间+材质+尺寸）
KUJIALE_FORMULA_HINTS = ["酷家乐", "搜索", "品牌词"]


# ============================================================
# 单项检查函数
# ============================================================

def check_1_style_keywords(text: str) -> dict:
    """① 风格关键词：检查是否有明确的风格名"""
    # 常见风格名（中英文）
    style_names = [
        "现代简约", "极简", "北欧", "日式", "原木", "奶油", "法式",
        "轻奢", "新中式", "美式", "欧式", "工业", "侘寂", "中古",
        "modern minimalist", "japandi", "nordic", "wabi-sabi",
        "mid-century", "cream", "french", "industrial", "luxury"
    ]
    found = [s for s in style_names if s.lower() in text.lower()]
    passed = len(found) > 0
    return {
        "id": 1, "name": "风格关键词",
        "passed": passed, "severity": "FAIL" if not passed else "PASS",
        "detail": f"检测到风格：{', '.join(found)}" if found else "未检测到明确风格名",
        "evidence": found
    }

def check_2_color_ratio(text: str) -> dict:
    """② 配色60/30/10（要求三者齐备）"""
    # 此前第三条模式是裸 OR（`主色\s*60|辅色\s*30|点缀\s*10`），
    # 实测只写「主色 60%」就判达标——把"没检查"当"通过"。
    literal = bool(re.search(r"60\s*/\s*30\s*/\s*10", text))
    parts = {
        "60": r"(?:60\s*[%％]|主色\s*60)",
        "30": r"(?:30\s*[%％]|辅色\s*30)",
        "10": r"(?:10\s*[%％]|点缀\s*10)",
    }
    missing = [k for k, pat in parts.items() if not re.search(pat, text, re.IGNORECASE)]
    passed = literal or not missing
    return {
        "id": 2, "name": "配色60/30/10",
        "passed": passed, "severity": "WARN" if not passed else "PASS",
        "detail": ("检测到60/30/10配色比例（60/30/10 或三者齐备）" if passed
                   else f"配色比例不完整，缺：{'、'.join(missing)}（需60/30/10三者齐备）"),
        "evidence": (["字面 60/30/10"] if literal else [k for k in parts if k not in missing]),
    }

def check_3_lighting_color_temp(text: str) -> dict:
    """③ 灯光色温K+主光+补光"""
    temp_matches = re.findall(COLOR_TEMP_PATTERN, text)
    has_main = any(w.lower() in text.lower() for w in LIGHTING_MAIN)
    has_accent = any(w.lower() in text.lower() for w in LIGHTING_ACCENT)
    passed = len(temp_matches) > 0 and has_main and has_accent
    detail_parts = []
    detail_parts.append(f"色温K：{', '.join(temp_matches)}" if temp_matches else "色温K：未检测到")
    detail_parts.append(f"主光：{'✅' if has_main else '❌'}")
    detail_parts.append(f"补光：{'✅' if has_accent else '❌'}")
    return {
        "id": 3, "name": "灯光色温K+主光+补光",
        "passed": passed,
        "severity": "FAIL" if not temp_matches else ("WARN" if not (has_main and has_accent) else "PASS"),
        "detail": " | ".join(detail_parts),
        "evidence": {"color_temp": temp_matches, "has_main": has_main, "has_accent": has_accent}
    }

def check_4_light_source_traceable(text: str) -> dict:
    """④ 光源可追溯（来源/方向/色温K）"""
    has_source = any(w in text for w in ["来源", "光源", "灯位", "位置", "from", "source"])
    has_direction = any(w in text for w in ["方向", "角度", "照射", "洗墙", "向下", "向上", "direction", "angle"])
    has_temp = bool(re.search(COLOR_TEMP_PATTERN, text))
    passed = has_source and has_direction and has_temp
    return {
        "id": 4, "name": "光源可追溯",
        "passed": passed,
        "severity": "WARN" if not passed else "PASS",
        "detail": f"来源：{'✅' if has_source else '❌'} | 方向：{'✅' if has_direction else '❌'} | 色温K：{'✅' if has_temp else '❌'}",
        "evidence": {"has_source": has_source, "has_direction": has_direction, "has_temp": has_temp}
    }

def check_5_material_formula(text: str) -> dict:
    """⑤ 材质配方已带（地面/墙面/台面/家具）"""
    found_categories = []
    for cat in MATERIAL_CATEGORIES:
        if cat in text:
            found_categories.append(cat)
    has_material_keywords = any(kw.lower() in text.lower() for kw in MATERIAL_KEYWORDS)
    passed = len(found_categories) >= 2 and has_material_keywords
    return {
        "id": 5, "name": "材质配方",
        "passed": passed,
        "severity": "WARN" if not passed else "PASS",
        "detail": f"检测到材质类别：{', '.join(found_categories) if found_categories else '无'}；材质关键词：{'✅' if has_material_keywords else '❌'}",
        "evidence": {"categories": found_categories, "has_keywords": has_material_keywords}
    }

def check_6_material_three_elements(text: str) -> dict:
    """⑥ 材质三要素（材质+纹理+行为）——简化版：检查是否有具体材质名+纹理描述"""
    has_material = any(kw.lower() in text.lower() for kw in MATERIAL_KEYWORDS)
    texture_words = ["纹理", "木纹", "石纹", "肌理", "哑光", "亮光", "肤感", "磨砂", "抛光", "texture", "grain", "matte", "glossy"]
    has_texture = any(w.lower() in text.lower() for w in texture_words)
    passed = has_material and has_texture
    return {
        "id": 6, "name": "材质三要素",
        "passed": passed,
        "severity": "WARN" if not passed else "PASS",
        "detail": f"材质：{'✅' if has_material else '❌'} | 纹理：{'✅' if has_texture else '❌'}",
        "evidence": {"has_material": has_material, "has_texture": has_texture}
    }

def check_7_no_abstract_words(text: str) -> dict:
    """⑦ 无抽象词残留"""
    found = [w for w in ABSTRACT_WORDS if w.lower() in text.lower()]
    passed = len(found) == 0
    return {
        "id": 7, "name": "无抽象词残留",
        "passed": passed,
        "severity": "WARN" if not passed else "PASS",
        "detail": f"检测到抽象词：{', '.join(found)}" if found else "无抽象词残留",
        "evidence": found
    }

def check_8_floorplan_flow(text: str) -> dict:
    """⑧ 户型流程（识别→确认→诊断→方案ABC）——仅在涉及户型图时检查"""
    has_floorplan = any(w in text for w in ["户型", "平面图", "floorplan", "户型图"])
    if not has_floorplan:
        return {"id": 8, "name": "户型流程", "passed": True, "severity": "N/A",
                "detail": "未涉及户型图，跳过", "evidence": []}
    found = [w for w in FLOORPLAN_FLOW_HINTS if w in text]
    passed = len(found) >= 3
    return {
        "id": 8, "name": "户型流程",
        "passed": passed,
        "severity": "WARN" if not passed else "PASS",
        "detail": f"检测到流程节点：{', '.join(found) if found else '无'}（需≥3个）",
        "evidence": found
    }

def check_9_load_bearing(text: str) -> dict:
    """⑨ 承重墙确认（涉及改造时）"""
    has_renovation = any(w in text for w in ["拆墙", "墙体改造", "敲墙", "砸墙", "改造墙体"])
    if not has_renovation:
        return {"id": 9, "name": "承重墙确认", "passed": True, "severity": "N/A",
                "detail": "未涉及墙体改造，跳过", "evidence": []}
    has_confirmation = any(w in text for w in ["承重墙", "物业确认", "需物业", "确认承重"])
    passed = has_confirmation
    return {
        "id": 9, "name": "承重墙确认",
        "passed": passed,
        "severity": "FAIL" if not passed else "PASS",
        "detail": "涉及墙体改造但未确认承重墙" if not passed else "承重墙已确认",
        "evidence": has_confirmation
    }

def check_10_size_verification(text: str) -> dict:
    """⑩ 有尺寸才验证——检查是否有无尺寸却做空间验证的情况"""
    # 简化：检查是否有具体尺寸数字（长宽）
    has_dimensions = bool(re.search(r"\d+\s*(米|m|cm|厘米|毫米|mm)\s*[×xX*]\s*\d+", text))
    has_verification = any(w in text for w in ["验证", "校验", "达标", "符合", "走道", "净宽"])
    if has_verification and not has_dimensions:
        return {"id": 10, "name": "尺寸验证", "passed": False, "severity": "WARN",
                "detail": "有空间验证但未检测到具体尺寸数据", "evidence": []}
    return {"id": 10, "name": "尺寸验证", "passed": True, "severity": "PASS",
            "detail": "尺寸验证合规" if has_verification else "未涉及空间验证", "evidence": []}

def check_11_aisle_width(text: str) -> dict:
    """⑪ 走道底线达标（床侧≥60cm等）"""
    # 检查是否有走道宽度相关的数值
    aisle_patterns = [
        r"(床侧|走道|通道|净宽|过道|衣柜|桌前).*?(\d+)\s*(cm|厘米|mm|毫米|m|米)",
        r"(\d+)\s*(cm|厘米).*?(床侧|走道|通道|净宽|过道|衣柜|桌前)"
    ]
    found = []
    for pat in aisle_patterns:
        matches = re.findall(pat, text)
        found.extend(matches)
    if not found:
        return {"id": 11, "name": "走道宽度", "passed": True, "severity": "N/A",
                "detail": "未检测到走道宽度相关内容", "evidence": []}
    # 接上阈值比对。此前是"只要有数值就 PASS"（注释自承"简化"），
    # 实测「床侧走道 45cm」判通过，而 SKILL.md⑪ 要求床侧≥60cm。
    LIMITS = [("床侧", 60), ("衣柜", 60), ("桌前", 80),
              ("走道", 60), ("通道", 60), ("过道", 60), ("净宽", 60)]
    violations = []
    for m in re.finditer(r"(床侧|走道|通道|净宽|过道|衣柜|桌前)[^0-9]{0,8}(\d+(?:\.\d+)?)\s*(cm|厘米|mm|毫米|m|米)?", text):
        label, num, unit = m.group(1), float(m.group(2)), (m.group(3) or "cm")
        cm = num * 100 if unit in ("m", "米") else (num / 10 if unit in ("mm", "毫米") else num)
        for key, lim in LIMITS:
            if key in label and cm < lim:
                violations.append(f"{label} {m.group(2)}{unit} < 底线 {lim}cm")
                break
    if violations:
        return {"id": 11, "name": "走道宽度", "passed": False, "severity": "FAIL",
                "detail": f"走道宽度低于底线：{'；'.join(violations[:3])}", "evidence": violations}
    return {"id": 11, "name": "走道宽度", "passed": True, "severity": "PASS",
            "detail": f"检测到走道宽度数值且均达底线：{found[:3]}", "evidence": found}

def check_12_five_piece_set(text: str) -> dict:
    """⑫ 五件套齐全（风格+配色+灯光+材质+布局锁定）"""
    has_style = check_1_style_keywords(text)["passed"]
    has_color = check_2_color_ratio(text)["passed"]
    has_lighting = check_3_lighting_color_temp(text)["passed"]
    has_material = check_5_material_formula(text)["passed"]
    has_layout = any(w in text for w in ["布局", "layout", "平面", "动线", "摆放", "锁定"])
    passed = all([has_style, has_color, has_lighting, has_material, has_layout])
    return {
        "id": 12, "name": "五件套齐全",
        "passed": passed,
        "severity": "FAIL" if not passed else "PASS",
        "detail": f"风格：{'✅' if has_style else '❌'} | 配色：{'✅' if has_color else '❌'} | 灯光：{'✅' if has_lighting else '❌'} | 材质：{'✅' if has_material else '❌'} | 布局：{'✅' if has_layout else '❌'}",
        "evidence": {"style": has_style, "color": has_color, "lighting": has_lighting, "material": has_material, "layout": has_layout}
    }

def check_13_negative_words(text: str) -> dict:
    """⑬ 负面词已带（要求真正的负面词块，不是随便一个裸词）"""
    # 此前 NEGATIVE_WORD_HINTS 含裸词 无/不要/禁止/模糊，且"命中 ≥2 即通过"
    # → 实测「不要 模糊」判 PASS。裸词出现在正常叙述里不算"带了负面词"。
    m = re.search(r"(?:negative|负面词|排除项|avoid)\s*[:：]\s*([^\n]{0,400})", text, re.IGNORECASE)
    items = []
    if m:
        items = [x.strip() for x in re.split(r"[,，、;；/]", m.group(1))
                 if len(x.strip()) >= 2]
    has_no_param = bool(re.search(r"--no[- ][a-z]", text, re.IGNORECASE))
    passed = len(items) >= 3 or has_no_param
    return {
        "id": 13, "name": "负面词",
        "passed": passed,
        "severity": "WARN" if not passed else "PASS",
        "detail": (f"负面词块含 {len(items)} 项" if items else
                   ("检测到 --no 参数式排除" if has_no_param else
                    "未检测到负面词块（需 negative:/负面词：后列出 ≥3 项具体排除项）")),
        "evidence": items[:8],
    }

def check_14_kujiale_formula(text: str) -> dict:
    """⑭ 酷家乐搜索公式四要素——仅在涉及酷家乐时检查"""
    has_kujiale = any(w in text for w in ["酷家乐", "kujiale", "搜家具"])
    if not has_kujiale:
        return {"id": 14, "name": "酷家乐搜索公式", "passed": True, "severity": "N/A",
                "detail": "未涉及酷家乐，跳过", "evidence": []}
    # 简化：检查是否有风格+空间+材质+尺寸
    has_style = check_1_style_keywords(text)["passed"]
    has_space = any(w in text for w in ["客厅", "卧室", "厨房", "餐厅", "卫生间", "空间", "room"])
    has_material = check_5_material_formula(text)["passed"]
    has_size = bool(re.search(r"\d+", text))
    passed = all([has_style, has_space, has_material, has_size])
    return {
        "id": 14, "name": "酷家乐搜索公式",
        "passed": passed,
        "severity": "WARN" if not passed else "PASS",
        "detail": f"风格：{'✅' if has_style else '❌'} | 空间：{'✅' if has_space else '❌'} | 材质：{'✅' if has_material else '❌'} | 尺寸：{'✅' if has_size else '❌'}",
        "evidence": {"style": has_style, "space": has_space, "material": has_material, "size": has_size}
    }

def check_15_brand_words_only_search(text: str) -> dict:
    """⑮ 品牌词仅用于搜索——简化检查：品牌词是否出现在设计方案中（非搜索语境）"""
    # 常见品牌词
    brand_words = ["宜家", "IKEA", "无印良品", "MUJI", "海尔", "美的", "格力", "西门子", "博世", "松下", "大金", "日立", "东芝", "林内", "能率"]
    found = [b for b in brand_words if b.lower() in text.lower()]
    # 检查是否在搜索语境中
    has_search_context = any(w in text for w in ["搜索", "搜", "参考", "类似", "search", "look for"])
    if found and not has_search_context:
        return {"id": 15, "name": "品牌词使用", "passed": False, "severity": "WARN",
                "detail": f"品牌词出现在非搜索语境：{', '.join(found)}", "evidence": found}
    return {"id": 15, "name": "品牌词使用", "passed": True, "severity": "PASS",
            "detail": "品牌词使用合规" if not found else f"品牌词在搜索语境中：{', '.join(found)}", "evidence": found}

def check_16_hard_rules_compliance(text: str) -> dict:
    """⑯ 硬规则合规（尺寸无编造/预算无报价/自检报告）"""
    issues = []
    # 尺寸编造
    for pat in SIZE_ESTIMATE_PATTERNS:
        if re.search(pat, text):
            issues.append(f"尺寸编造：{pat}")
    # 预算报价 —— 须遵守硬规则2 的例外与口径（禁止的是**市场价区间**，
    # 不是用户自己给的总预算/单价）。此前无豁免，导致自家 budget_calculator.py
    # 产出的「总预算：15.0万元（150000元）」被自家审查判 FAIL（同包两工具互斥）。
    EXEMPT_PRICE_CTX = re.compile(
        r"总预算|预算总额|用户提供|按用户提供|仅按用户提供|比例拆分|（\d+元）|\(\d+元\)")
    for pat in PRICE_PATTERNS:
        for m in re.finditer(pat, text):
            ctx = text[max(0, m.start() - 30): m.end() + 30]
            if EXEMPT_PRICE_CTX.search(ctx):
                continue
            issues.append(f"预算报价：{pat}")
            break
    # 自检报告
    has_self_check = any(w in text for w in SELF_CHECK_HINTS)
    if not has_self_check:
        issues.append("缺少自检报告")
    passed = len(issues) == 0
    return {
        "id": 16, "name": "硬规则合规",
        "passed": passed,
        "severity": "FAIL" if not passed else "PASS",
        "detail": "；".join(issues) if issues else "硬规则全部合规",
        "evidence": issues
    }

def check_17_consistency_matrix(text: str) -> dict:
    """⑰ Cross-Rule Consistency Matrix——检查是否有一致性审查标注"""
    consistency_keywords = ["Consistency Audit", "STYLE_IDENTITY", "COLOR_CONSISTENCY",
                            "MATERIAL_CONSISTENCY", "LIGHTING_CONSISTENCY", "一致性"]
    found = [w for w in consistency_keywords if w in text]
    passed = len(found) >= 2
    return {
        "id": 17, "name": "一致性矩阵",
        "passed": passed,
        "severity": "WARN" if not passed else "PASS",
        "detail": f"检测到一致性审查：{', '.join(found) if found else '无'}" ,
        "evidence": found
    }

def check_18_style_drift(text: str) -> dict:
    """⑱ Style Drift检测——检查是否有风格漂移标注"""
    drift_keywords = ["STYLE_DRIFT", "风格漂移", "Style Drift", "漂移", "DRIFT"]
    found = [w for w in drift_keywords if w in text]
    # 也检查是否有AVOID特征
    has_avoid = any(w in text for w in ["AVOID", "避免", "不使用", "漂移风险"])
    passed = len(found) >= 1 or has_avoid
    return {
        "id": 18, "name": "风格漂移检测",
        "passed": passed,
        "severity": "WARN" if not passed else "PASS",
        "detail": f"检测到风格漂移标注：{', '.join(found) if found else '无'}" ,
        "evidence": found
    }

def check_19_design_render_separation(text: str) -> dict:
    """⑲ Design/Render Layer分离——检查是否有渲染层泄漏"""
    render_words = ["advertising-grade", "studio commercial", "8k", "4k", "ultra hd", "photorealistic"]
    design_change_words = ["改成", "升级为", "改用", "为了高级感", "为了效果"]
    has_render = any(w.lower() in text.lower() for w in render_words)
    has_design_change = any(w in text for w in design_change_words)
    leakage = has_render and has_design_change
    passed = not leakage
    return {
        "id": 19, "name": "设计/渲染层分离",
        "passed": passed,
        "severity": "FAIL" if leakage else "PASS",
        "detail": "检测到渲染层泄漏：渲染词+设计改变词同时出现" if leakage else "设计/渲染层分离合规",
        "evidence": {"has_render": has_render, "has_design_change": has_design_change}
    }

def check_20_no_absolute_claims(text: str) -> dict:
    """⑳ 无绝对承诺词"""
    found = [w for w in ABSOLUTE_CLAIMS if w in text]
    # 也检查假质感词
    fake_found = [w for w in FAKE_TEXTURE_WORDS if w.lower() in text.lower()]
    all_found = found + fake_found
    passed = len(all_found) == 0
    return {
        "id": 20, "name": "无绝对承诺词",
        "passed": passed,
        "severity": "FAIL" if not passed else "PASS",
        "detail": f"检测到绝对承诺/假质感词：{', '.join(all_found)}" if all_found else "无绝对承诺词",
        "evidence": all_found
    }

# 额外检查：完成协议存在性
def check_21_completion_protocol(text: str) -> dict:
    """㉑ 完成协议（STATUS/REASON/RECOMMENDATION）"""
    found = [w for w in COMPLETION_PROTOCOL if w in text]
    passed = len(found) == 3
    return {
        "id": 21, "name": "完成协议",
        "passed": passed,
        "severity": "WARN" if not passed else "PASS",
        "detail": f"检测到：{', '.join(found)}（需3项齐全）" ,
        "evidence": found
    }


# ============================================================
# 主审计函数
# ============================================================

ALL_CHECKS = [
    check_1_style_keywords, check_2_color_ratio, check_3_lighting_color_temp,
    check_4_light_source_traceable, check_5_material_formula, check_6_material_three_elements,
    check_7_no_abstract_words, check_8_floorplan_flow, check_9_load_bearing,
    check_10_size_verification, check_11_aisle_width, check_12_five_piece_set,
    check_13_negative_words, check_14_kujiale_formula, check_15_brand_words_only_search,
    check_16_hard_rules_compliance, check_17_consistency_matrix, check_18_style_drift,
    check_19_design_render_separation, check_20_no_absolute_claims, check_21_completion_protocol
]


def run_audit(text: str, strict: bool = False) -> dict:
    """执行全部审查，返回完整报告。"""
    results = [check(text) for check in ALL_CHECKS]

    # 统计
    # N/A 项自身 passed=True，此前被同时计入 pass 与 na
    # → 实测 pass+fail+warn+na = 25 > total 21，报告口径自相矛盾。
    pass_count = sum(1 for r in results if r["passed"] and r["severity"] != "N/A")
    fail_count = sum(1 for r in results if r["severity"] == "FAIL")
    warn_count = sum(1 for r in results if r["severity"] == "WARN")
    na_count = sum(1 for r in results if r["severity"] == "N/A")

    # 整体判定
    if strict:
        overall = "PASS" if fail_count == 0 and warn_count == 0 else "FAIL"
    else:
        overall = "PASS" if fail_count == 0 else "FAIL"

    return {
        "tool": "output_audit.py",
        "version": "1.0.0",
        "strict_mode": strict,
        "summary": {
            "total": len(results),
            "pass": pass_count,
            "fail": fail_count,
            "warn": warn_count,
            "na": na_count,
        },
        "overall": overall,
        "checks": results,
    }


def render_text_report(report: dict, filename: str) -> str:
    """渲染人类可读报告。"""
    lines = [
        "=" * 60,
        "  interior-design 输出审查报告",
        f"  文件：{filename}",
        "=" * 60,
        "",
        f"  整体结果：{'✅ PASS' if report['overall'] == 'PASS' else '❌ FAIL'}",
        f"  严格模式：{'开启' if report['strict_mode'] else '关闭'}",
        f"  统计：通过 {report['summary']['pass']} / 失败 {report['summary']['fail']} / 警告 {report['summary']['warn']} / 不适用 {report['summary']['na']}（共{report['summary']['total']}项）",
        "",
        "-" * 60,
        "  各项明细",
        "-" * 60,
    ]

    for r in report["checks"]:
        mark = {"PASS": "✅", "FAIL": "❌", "WARN": "⚠️", "N/A": "⚪"}.get(r["severity"], "❓")
        lines.append(f"  {mark} [{r['id']:>2}] {r['name']}")
        lines.append(f"      {r['detail']}")

    lines.append("")
    lines.append("=" * 60)
    lines.append("  代码唯一治权：本报告由 output_audit.py 确定性生成，")
    lines.append("  LLM不能修改审查结论。不通过项必须修复后重新审查。")
    lines.append("=" * 60)

    return "\n".join(lines)


def list_checks() -> str:
    """列出全部审查项。"""
    lines = [
        "=" * 60,
        "  output_audit.py · 审查项清单（21项）",
        "=" * 60,
        "",
    ]
    for check in ALL_CHECKS:
        # 用空文本获取元信息
        meta = check("")
        lines.append(f"  [{meta['id']:>2}] {meta['name']}")
    lines.append("")
    lines.append("  严重度：FAIL=必须修复 / WARN=建议修复 / N/A=不适用")
    lines.append("=" * 60)
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="interior-design 输出审查：21项确定性检查，把SKILL.md审查清单代码化"
    )
    ap.add_argument("--input", "-i", type=str, help="待审查的设计方案/提示词文本文件")
    ap.add_argument("--json", action="store_true", help="JSON格式输出")
    ap.add_argument("--strict", action="store_true", help="严格模式（WARN也算不通过）")
    ap.add_argument("--report", type=str, default=None, help="保存JSON报告到指定路径")
    ap.add_argument("--list-checks", action="store_true", help="列出全部审查项")
    args = ap.parse_args()

    if args.list_checks:
        print(list_checks())
        return 0

    if not args.input:
        ap.print_help()
        print("\n❌ 错误：必须指定 --input 文件路径，或使用 --list-checks")
        return 1

    input_path = Path(args.input)
    if not input_path.is_file():
        print(f"❌ 文件不存在：{input_path}")
        return 1

    try:
        text = input_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = input_path.read_text(encoding="gbk", errors="replace")

    report = run_audit(text, args.strict)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text_report(report, input_path.name))

    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"\n📄 JSON报告已保存：{report_path.resolve()}", file=sys.stderr)

    return 0 if report["overall"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
