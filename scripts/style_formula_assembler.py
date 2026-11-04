#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""interior-design 风格配方自动拼装器（style_formula_assembler.py）

从 interior-styles 和 interior-materials 的配方表中自动解析并拼装风格四件套：
关键词 + 配色(60/30/10) + 灯光(色温K/主光/补光) + 材质(建筑+家具)。
减少LLM检索负担，保证风格触发时四件套一次给全。

用法：
    python style_formula_assembler.py --list                    # 列出全部28种风格
    python style_formula_assembler.py --style 现代简约           # 拼装指定风格四件套
    python style_formula_assembler.py --style 现代简约 --json    # JSON格式输出
    python style_formula_assembler.py --search 奶油               # 模糊搜索风格
    python style_formula_assembler.py --style 现代简约 --space 客厅  # 指定空间类型
    python style_formula_assembler.py --style 现代简约 --report formula.json  # 保存JSON报告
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

# 脚本所在目录的上两级 = interior-design 根目录
SKILL_ROOT = Path(__file__).resolve().parent.parent
STYLES_FILE = SKILL_ROOT / "skills" / "interior-styles" / "SKILL.md"
MATERIALS_FILE = SKILL_ROOT / "skills" / "interior-materials" / "SKILL.md"


def parse_markdown_table(text: str, header_keywords: list[str]) -> list[dict]:
    """解析Markdown表格，返回字典列表。

    找到包含header_keywords中任意关键词的表头行，然后解析后续数据行。
    表格格式：| 列1 | 列2 | 列3 |
    """
    lines = text.split("\n")
    headers = None
    data = []
    in_table = False

    for i, line in enumerate(lines):
        line = line.strip()
        # 检测表头行（包含指定关键词且以|开头）
        if not in_table and line.startswith("|") and any(kw in line for kw in header_keywords):
            # 解析表头
            headers = [h.strip() for h in line.split("|")[1:-1]]
            in_table = True
            continue
        # 跳过分隔行（|---|---|）
        if in_table and re.match(r"^\|[\s\-:|]+\|$", line):
            continue
        # 解析数据行
        if in_table and line.startswith("|"):
            cells = [c.strip() for c in line.split("|")[1:-1]]
            if headers and len(cells) == len(headers):
                row = dict(zip(headers, cells))
                data.append(row)
            elif headers and len(cells) > len(headers):
                # 单元格内容包含|导致分割过多，尝试合并多余的
                # 简单处理：只取前len(headers)个，最后一个合并剩余
                cells = cells[:len(headers)-1] + ["|".join(cells[len(headers)-1:])]
                row = dict(zip(headers, cells))
                data.append(row)
        elif in_table and not line.startswith("|") and line:
            # 表格结束
            break

    return data


def load_styles() -> list[dict]:
    """加载风格配方表。"""
    if not STYLES_FILE.is_file():
        return []
    text = STYLES_FILE.read_text(encoding="utf-8")
    # 风格表的表头包含"风格"和"英文关键词"
    table = parse_markdown_table(text, ["风格", "英文关键词", "配色"])
    return table


def load_materials() -> list[dict]:
    """加载材质配方表。"""
    if not MATERIALS_FILE.is_file():
        return []
    text = MATERIALS_FILE.read_text(encoding="utf-8")
    # 材质表的表头包含"风格"和"建筑材料"
    table = parse_markdown_table(text, ["风格", "建筑材料", "家具材料"])
    return table


def resolve_style(styles: list[dict], style_name: str) -> tuple[dict | None, list[str]]:
    """解析风格名。返回 (命中的风格 或 None, 歧义候选名列表)。

    规则（防静默替换用户要的风格）：
      1) 风格名精确相等 → 命中
      2) 英文关键词里有精确 token → 命中
      3) 查询过短（<2 字）→ 视为过泛，不猜
      4) 名字互相包含 → **仅唯一候选**才命中；多候选一律判歧义，交调用方报错
      5) 英文关键词包含 → 同上，且要求查询足够长

    此前是"双向包含 + 表序首个即返回"，实测：
      `--style 极简` → 静默命中 #13 意式极简（而 #18 极简主义 才是对应词条）
      `--style m` / `--style s` → 静默命中 #1 现代简约
      `--style 风` → 静默命中 北欧风
    """
    q = style_name.strip()
    if not q:
        return None, []

    # 1) 风格名精确
    for s in styles:
        if s.get("风格", "").strip() == q:
            return s, []

    # 2) 英文关键词精确 token（按逗号/顿号/括号/斜杠切分）
    ql = q.lower()
    for s in styles:
        kws = [k.strip() for k in re.split(r"[,，、（）()／/]", s.get("英文关键词", "").lower()) if k.strip()]
        if ql in kws:
            return s, []

    # 3) 过短查询不猜
    if len(q) < 2:
        return None, []

    # 4) 名字包含：唯一才命中
    def _pick(names):
        for s in styles:
            if s.get("风格", "") == names[0]:
                return s, []
        return None, names

    cands = [s.get("风格", "") for s in styles
             if q in s.get("风格", "") or s.get("风格", "") in q]
    if len(cands) == 1:
        return _pick(cands)
    if len(cands) > 1:
        return None, cands

    # 5) 英文关键词包含：唯一才命中
    ek = [s.get("风格", "") for s in styles if ql in s.get("英文关键词", "").lower()]
    if len(ek) == 1:
        return _pick(ek)
    if len(ek) > 1:
        return None, ek
    return None, []


def find_style(styles: list[dict], style_name: str) -> dict | None:
    """兼容旧调用：只返回唯一命中（有歧义时返回 None）。"""
    hit, _ = resolve_style(styles, style_name)
    return hit


def find_material(materials: list[dict], style_name: str) -> dict | None:
    """根据风格名查找材质配方。"""
    style_name = style_name.strip()
    for m in materials:
        if m.get("风格", "").strip() == style_name:
            return m
    for m in materials:
        if style_name in m.get("风格", "") or m.get("风格", "") in style_name:
            return m
    return None


def assemble_formula(style: dict, material: dict | None, space: str | None = None) -> dict:
    """拼装风格四件套。"""
    style_name = style.get("风格", "未知")

    # 解析配色（尝试提取主色/辅色/点缀色）
    color_raw = style.get("配色（主60/辅30/点10·视觉占比参考）", "") or style.get("配色", "")
    # 解析灯光
    lighting_raw = style.get("灯光（色温K/主光/补光）", "") or style.get("灯光", "")
    # 英文关键词
    keywords = style.get("英文关键词", "")
    # 市场融合形态
    market_form = style.get("市场融合形态（2025-26）", "") or style.get("市场融合形态", "")

    # 材质
    building_materials = ""
    furniture_materials = ""
    material_source = ""
    if material:
        building_materials = material.get("建筑材料（地面/墙面/台面/天花）", "") or material.get("建筑材料", "")
        furniture_materials = material.get("家具材料", "")
        material_source = material.get("来源", "")

    # 空间类型修饰
    space_modifier = ""
    if space:
        space_modifier = f", {space} interior, {space} design"

    formula = {
        "style_name": style_name,
        "style_number": style.get("#", ""),
        "four_piece_set": {
            "keywords_en": keywords + space_modifier,
            "color_scheme": color_raw,
            "lighting": lighting_raw,
            "materials": {
                "building": building_materials,
                "furniture": furniture_materials,
            }
        },
        "market_fusion_form": market_form,
        "material_source": material_source,
        "space_type": space or "未指定",
        "prompt_template": build_prompt_template(style_name, keywords, color_raw, lighting_raw, building_materials, furniture_materials, space),
    }
    return formula


def build_prompt_template(style_name, keywords, color, lighting, building_mat, furniture_mat, space) -> str:
    """构建AI生图提示词模板。"""
    parts = [keywords]
    if space:
        parts.append(f"{space} interior design")
    parts.append(f"color palette: {color}")
    parts.append(f"lighting: {lighting}")
    if building_mat:
        parts.append(f"materials: {building_mat}")
    if furniture_mat:
        parts.append(f"furniture: {furniture_mat}")
    return ", ".join(parts)


def render_formula_report(formula: dict) -> str:
    """渲染人类可读的配方报告。"""
    fps = formula["four_piece_set"]
    lines = [
        "=" * 60,
        f"  风格四件套配方 · {formula['style_name']}",
        "=" * 60,
        "",
        f"  风格编号：{formula['style_number']}",
        f"  空间类型：{formula['space_type']}",
        "",
        "-" * 60,
        "  ① 英文关键词（喂AI生图）",
        "-" * 60,
        f"  {fps['keywords_en']}",
        "",
        "-" * 60,
        "  ② 配色方案（主60/辅30/点10）",
        "-" * 60,
        f"  {fps['color_scheme']}",
        "",
        "-" * 60,
        "  ③ 灯光方案（色温K/主光/补光）",
        "-" * 60,
        f"  {fps['lighting']}",
        "",
        "-" * 60,
        "  ④ 材质配方",
        "-" * 60,
        f"  【建筑材料】{fps['materials']['building']}",
        f"  【家具材料】{fps['materials']['furniture']}",
        "",
    ]
    if formula["market_fusion_form"]:
        lines += [
            "-" * 60,
            "  市场融合形态（2025-26）",
            "-" * 60,
            f"  {formula['market_fusion_form']}",
            "",
        ]
    lines += [
        "-" * 60,
        "  AI生图提示词模板",
        "-" * 60,
        f"  {formula['prompt_template']}",
        "",
        "=" * 60,
        "  代码唯一治权：本配方由 style_formula_assembler.py 从配方表",
        "  确定性解析拼装，保证风格触发时四件套一次给全。",
        "=" * 60,
    ]
    return "\n".join(lines)


def render_style_list(styles: list[dict]) -> str:
    """渲染风格列表。"""
    lines = [
        "=" * 60,
        f"  风格列表（共 {len(styles)} 种）",
        "=" * 60,
        "",
    ]
    for s in styles:
        num = s.get("#", "")
        name = s.get("风格", "")
        # 提取市场融合形态的前30字
        market = s.get("市场融合形态（2025-26）", "") or s.get("市场融合形态", "")
        market_short = market[:40] + "..." if len(market) > 40 else market
        lines.append(f"  {num:>2}. {name:<10} | {market_short}")
    lines.append("")
    lines.append("=" * 60)
    return "\n".join(lines)


def search_styles(styles: list[dict], keyword: str) -> list[dict]:
    """模糊搜索风格。"""
    keyword = keyword.lower()
    results = []
    for s in styles:
        name = s.get("风格", "").lower()
        keywords = s.get("英文关键词", "").lower()
        market = (s.get("市场融合形态（2025-26）", "") or s.get("市场融合形态", "")).lower()
        if keyword in name or keyword in keywords or keyword in market:
            results.append(s)
    return results


def main() -> int:
    ap = argparse.ArgumentParser(
        description="interior-design 风格配方自动拼装器：从配方表确定性解析并拼装四件套"
    )
    ap.add_argument("--style", "-s", type=str, help="风格名（支持模糊匹配）")
    ap.add_argument("--list", action="store_true", help="列出全部风格")
    ap.add_argument("--search", type=str, help="模糊搜索风格")
    ap.add_argument("--space", type=str, default=None, help="空间类型（客厅/卧室/厨房等，用于提示词修饰）")
    ap.add_argument("--json", action="store_true", help="JSON格式输出")
    ap.add_argument("--report", type=str, default=None, help="保存JSON报告到指定路径")
    args = ap.parse_args()

    styles = load_styles()
    materials = load_materials()

    if not styles:
        print(f"❌ 无法加载风格配方表：{STYLES_FILE}")
        return 1

    if args.list:
        if args.json:
            print(json.dumps([{"number": s.get("#"), "name": s.get("风格"), "market": s.get("市场融合形态（2025-26）", "")} for s in styles], ensure_ascii=False, indent=2))
        else:
            print(render_style_list(styles))
        return 0

    if args.search:
        results = search_styles(styles, args.search)
        if args.json:
            print(json.dumps([{"number": s.get("#"), "name": s.get("风格")} for s in results], ensure_ascii=False, indent=2))
        else:
            print(f"搜索关键词：{args.search}")
            print(f"找到 {len(results)} 个匹配风格：")
            for s in results:
                print(f"  {s.get('#')}. {s.get('风格')}")
        return 0

    if not args.style:
        ap.print_help()
        print("\n❌ 错误：必须指定 --style 风格名，或使用 --list/--search")
        return 1

    style, candidates = resolve_style(styles, args.style)
    if not style:
        if candidates:
            print(f"❌ 风格名「{args.style}」有歧义，命中 {len(candidates)} 个：{'、'.join(candidates)}")
            print("   请用完整风格名重试——脚本不替你猜，以免静默替换成另一套配方。")
        else:
            print(f"❌ 未找到风格：{args.style}")
            print(f"可用风格：{', '.join(s.get('风格', '') for s in styles[:10])}...")
        return 1

    material = find_material(materials, style.get("风格", ""))

    formula = assemble_formula(style, material, args.space)

    if args.json:
        print(json.dumps(formula, ensure_ascii=False, indent=2))
    else:
        print(render_formula_report(formula))

    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(formula, f, ensure_ascii=False, indent=2)
        print(f"\n📄 JSON报告已保存：{report_path.resolve()}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
