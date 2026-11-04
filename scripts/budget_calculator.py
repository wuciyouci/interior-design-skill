#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""interior-design 预算比例拆分计算器（budget_calculator.py）

硬规则2：预算禁止输出品牌和价格，只做比例拆分+档位+引导话术。
本脚本把比例拆分代码化：输入总预算，输出四大类比例区间+金额区间+档位判断+预算紧张预警+妥协项建议。

用法：
    python budget_calculator.py --total 150000              # 总预算15万，按默认比例拆分
    python budget_calculator.py --total 15万 --area 89      # 总预算15万，建筑面积89平米
    python budget_calculator.py --total 150000 --tier 舒适型  # 指定档位
    python budget_calculator.py --total 150000 --json        # JSON格式输出
    python budget_calculator.py --total 150000 --report report.json  # 保存JSON报告
    python budget_calculator.py --list-tiers                   # 列出所有档位配置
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
# 档位配置（比例区间+每平米预算基准+特征）
# ============================================================

TIERS = {
    "经济型": {
        "description": "基础装修，满足基本居住需求，主材选国产性价比品牌",
        "hard_fit": (0.50, 0.55),      # 硬装 50-55%（契约 45-55% 内）
        "custom": (0.15, 0.16),         # 定制 15-16%（原 12-15% 越出契约下限）
        "furniture": (0.15, 0.18),      # 家具 15-18%（契约 15-20% 内）
        "appliance_soft": (0.15, 0.18), # 家电软装 15-18%（契约 15-20% 内）
        "per_sqm_min": 800,             # 每平米最低预算（元/㎡，建筑面积）
        "per_sqm_max": 1500,            # 每平米最高预算
        "compromise_items": [
            "瓷砖选广东砖替代进口砖",
            "橱柜选国产板材替代爱格/克诺斯邦",
            "卫浴选国产品牌替代TOTO/科勒",
            "灯具选1688/拼多多替代设计师品牌",
            "窗帘选国产面料替代进口面料",
            "先不做背景墙/造型顶，留白后期再补"
        ]
    },
    "舒适型": {
        "description": "主流装修，主材选一线国产或入门进口，注重实用性与舒适度平衡",
        "hard_fit": (0.45, 0.50),
        "custom": (0.15, 0.18),
        "furniture": (0.16, 0.20),
        "appliance_soft": (0.16, 0.20),
        "per_sqm_min": 1500,
        "per_sqm_max": 2500,
        "compromise_items": [
            "部分空间选国产砖，重点空间（客厅/主卧）选进口砖",
            "橱柜门板选国产，柜体选爱格",
            "卫浴五金选国产，洁具选入门进口",
            "主灯选设计师品牌，辅助灯选性价比品牌"
        ]
    },
    "品质型": {
        "description": "中高端装修，主材选进口或高端国产，注重设计感与材质细节",
        "hard_fit": (0.46, 0.50),       # 原 42-48% 越出契约下限 45%
        "custom": (0.18, 0.20),         # 原 18-22% 越出契约上限 20%
        "furniture": (0.18, 0.20),      # 原 17-21% 越界
        "appliance_soft": (0.18, 0.20), # 原 17-21% 越界
        "per_sqm_min": 2500,
        "per_sqm_max": 4000,
        "compromise_items": [
            "非重点空间选国产替代，重点空间坚持进口",
            "软装分批采购，先买必需品，装饰类后期慢慢补",
            "家电选国产品牌高端线替代进口品牌"
        ]
    },
    "豪华型": {
        "description": "高端装修，主材选进口高端品牌，全屋定制+设计师家具",
        "hard_fit": (0.45, 0.48),       # 原 40-45% 越出契约下限 45%
        "custom": (0.19, 0.20),         # 原 20-25% 越出契约上限 20%
        "furniture": (0.19, 0.20),      # 原 18-22% 越界
        "appliance_soft": (0.19, 0.20), # 原 18-22% 越界
        "per_sqm_min": 4000,
        "per_sqm_max": 999999,
        "compromise_items": [
            "通常不需要妥协，如预算紧张建议降低面积而非降低品质"
        ]
    }
}

# 硬规则2 契约比例（唯一真源，来自 SKILL.md §硬规则2）。
# 档位区间必须**在这些边界之内细化**，不得另立一套。
# 此前 TIERS 是第二份比例真源：4 档里 3 档越界（经济型定制 12-15%、
# 品质型/豪华型多项越界），而这份唯一合规的表是死代码、从未被引用。
CONTRACT_RATIOS = {
    "hard_fit": (0.45, 0.55),
    "custom": (0.15, 0.20),
    "furniture": (0.15, 0.20),
    "appliance_soft": (0.15, 0.20),
}


def validate_tiers() -> list:
    """校验各档位区间是否落在硬规则2 契约区间内。返回越界说明（空列表=合规）。

    把契约变成机器可查的断言，而不是靠人记住——"第二份真源悄悄越出契约"
    这类漂移不会自己暴露，只有断言会拦住它。
    """
    bad = []
    for name, cfg in TIERS.items():
        for key, (lo, hi) in CONTRACT_RATIOS.items():
            t_lo, t_hi = cfg[key]
            if t_lo < lo or t_hi > hi:
                bad.append(f"{name}.{key}={t_lo:.0%}-{t_hi:.0%} 越出硬规则2 的 {lo:.0%}-{hi:.0%}")
    return bad

# 预算紧张判断阈值（每平米预算低于经济型最低值的1.2倍）
BUDGET_TIGHT_MULTIPLIER = 1.2


def parse_total_budget(total_str: str) -> int:
    """解析总预算字符串，支持'15万'、'150000'、'15.5万'等格式。"""
    s = total_str.strip().replace(",", "").replace("，", "")
    # 数字须是合法形状。原先 `[\d.]+` 放行 "1.5.5"，落到 float() 抛原始
    # "could not convert string to float" 给用户看。
    NUM = r"\d+(?:\.\d+)?"
    m = re.match(rf"^({NUM})\s*万$", s)
    if m:
        return int(float(m.group(1)) * 10000)
    m = re.match(rf"^({NUM})$", s)
    if m:
        return int(float(m.group(1)))
    raise ValueError(f"无法解析预算金额：{total_str}（支持 15万 / 150000 / 15.5万）")


def detect_tier(total: int, area: float | None = None) -> tuple[str, str]:
    """根据总预算和面积自动判断档位。返回(档位, 判断依据)。"""
    if area and area > 0:
        per_sqm = total / area
        for tier_name, tier_cfg in TIERS.items():
            if tier_cfg["per_sqm_min"] <= per_sqm < tier_cfg["per_sqm_max"]:
                return tier_name, f"每平米预算 {per_sqm:.0f}元/㎡，落在{tier_name}区间"
        if per_sqm < TIERS["经济型"]["per_sqm_min"]:
            return "经济型", f"每平米预算 {per_sqm:.0f}元/㎡，低于经济型最低标准，预算偏紧"
        return "豪华型", f"每平米预算 {per_sqm:.0f}元/㎡，超过品质型上限"
    # 无面积时按总预算粗判
    if total < 100000:
        return "经济型", "总预算低于10万，按经济型"
    elif total < 200000:
        return "舒适型", "总预算10-20万，按舒适型"
    elif total < 500000:
        return "品质型", "总预算20-50万，按品质型"
    return "豪华型", "总预算50万以上，按豪华型"


def calculate_breakdown(total: int, tier: str) -> dict:
    """按指定档位计算四大类比例和金额区间。"""
    tier_cfg = TIERS.get(tier, TIERS["舒适型"])
    categories = [
        ("硬装", tier_cfg["hard_fit"]),
        ("定制", tier_cfg["custom"]),
        ("家具", tier_cfg["furniture"]),
        ("家电软装", tier_cfg["appliance_soft"]),
    ]
    breakdown = []
    for name, (ratio_min, ratio_max) in categories:
        amount_min = int(total * ratio_min)
        amount_max = int(total * ratio_max)
        breakdown.append({
            "category": name,
            "ratio_min": ratio_min,
            "ratio_max": ratio_max,
            "ratio_display": f"{int(ratio_min*100)}-{int(ratio_max*100)}%",
            "amount_min": amount_min,
            "amount_max": amount_max,
            "amount_display": f"{amount_min/10000:.1f}-{amount_max/10000:.1f}万",
        })
    return breakdown


def check_budget_tight(total: int, area: float | None, tier: str) -> dict:
    """检查预算是否偏紧。"""
    if not area or area <= 0:
        return {"is_tight": False, "reason": "未提供建筑面积，不做预算紧张判断"}
    per_sqm = total / area
    tier_min = TIERS[tier]["per_sqm_min"]
    threshold = tier_min * BUDGET_TIGHT_MULTIPLIER
    is_tight = per_sqm < threshold
    if is_tight:
        return {
            "is_tight": True,
            "per_sqm": round(per_sqm, 0),
            "tier_min": tier_min,
            "threshold": round(threshold, 0),
            "reason": f"每平米预算 {per_sqm:.0f}元/㎡，低于{tier}档位最低标准{tier_min}元/㎡的1.2倍（{threshold:.0f}元/㎡），预算偏紧",
            "compromise_items": TIERS[tier]["compromise_items"]
        }
    return {
        "is_tight": False,
        "per_sqm": round(per_sqm, 0),
        "reason": f"每平米预算 {per_sqm:.0f}元/㎡，在{tier}档位合理区间内"
    }


def generate_guidance(tier: str, is_tight: bool) -> list[str]:
    """生成引导话术（硬规则2：只比例拆分，不报价，引导用户确认）。"""
    guidance = [
        f"以上为{tier}档位的比例拆分区间，实际分配需根据您的具体需求调整。",
        "硬装含：水电改造、瓦工、木工、油漆、主材（瓷砖/地板/门窗/卫浴）。",
        "定制含：橱柜、衣柜、鞋柜、榻榻米等定制柜体。",
        "家具含：沙发、床、餐桌椅、书桌等活动家具。",
        "家电软装含：大家电、小家电、窗帘、灯具、装饰画、绿植等。",
    ]
    if is_tight:
        guidance.append("⚠️ 预算偏紧，建议优先保证硬装基础质量，家具家电可分批采购。")
        guidance.append("建议您确认：哪些空间是重点空间？哪些可以后期再补？")
    else:
        guidance.append("建议您确认：各品类是否有特别偏好的品牌或材质？是否有需要重点投入的空间？")
    return guidance


def render_text_report(report: dict) -> str:
    """渲染人类可读报告。"""
    lines = [
        "=" * 60,
        "  interior-design 预算比例拆分报告",
        "=" * 60,
        "",
        f"  总预算：{report['total_display']}",
        f"  建筑面积：{report['area_display']}",
        f"  每平米预算：{report['per_sqm_display']}",
        f"  档位：{report['tier']}（{report['tier_reason']}）",
        "",
        "-" * 60,
        "  四大类比例拆分",
        "-" * 60,
    ]
    for item in report["breakdown"]:
        lines.append(f"  【{item['category']}】")
        lines.append(f"    比例：{item['ratio_display']}")
        lines.append(f"    金额：{item['amount_display']}")
        lines.append("")

    if report["budget_tight"]["is_tight"]:
        lines.append("-" * 60)
        lines.append("  ⚠️ 预算紧张预警")
        lines.append("-" * 60)
        lines.append(f"  {report['budget_tight']['reason']}")
        lines.append("")
        lines.append("  建议妥协项：")
        for i, item in enumerate(report["budget_tight"]["compromise_items"], 1):
            lines.append(f"  {i}. {item}")
        lines.append("")

    lines.append("-" * 60)
    lines.append("  引导话术")
    lines.append("-" * 60)
    for g in report["guidance"]:
        lines.append(f"  · {g}")
    lines.append("")
    lines.append("=" * 60)
    lines.append("  硬规则2：本报告只做比例拆分，不输出品牌和具体单价。")
    lines.append("  实际价格需以当地市场和您选择的品牌为准。")
    lines.append("=" * 60)
    return "\n".join(lines)


def list_tiers() -> str:
    """列出所有档位配置。"""
    lines = [
        "=" * 60,
        "  预算档位配置",
        "=" * 60,
        "",
    ]
    for name, cfg in TIERS.items():
        lines.append(f"  【{name}】")
        lines.append(f"    描述：{cfg['description']}")
        lines.append(f"    硬装：{int(cfg['hard_fit'][0]*100)}-{int(cfg['hard_fit'][1]*100)}%")
        lines.append(f"    定制：{int(cfg['custom'][0]*100)}-{int(cfg['custom'][1]*100)}%")
        lines.append(f"    家具：{int(cfg['furniture'][0]*100)}-{int(cfg['furniture'][1]*100)}%")
        lines.append(f"    家电软装：{int(cfg['appliance_soft'][0]*100)}-{int(cfg['appliance_soft'][1]*100)}%")
        lines.append(f"    每平米预算：{cfg['per_sqm_min']}-{cfg['per_sqm_max'] if cfg['per_sqm_max'] < 999999 else '∞'}元/㎡")
        lines.append("")
    lines.append("=" * 60)
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="interior-design 预算比例拆分计算器（硬规则2：只比例拆分，不报价）"
    )
    ap.add_argument("--total", "-t", type=str, help="总预算（支持'15万'/'150000'/'15.5万'格式）")
    ap.add_argument("--area", "-a", type=float, default=None, help="建筑面积（平米，用于每平米预算判断和档位检测）")
    ap.add_argument("--tier", type=str, default=None, choices=list(TIERS.keys()), help="指定档位（不指定则自动检测）")
    ap.add_argument("--json", action="store_true", help="JSON格式输出")
    ap.add_argument("--report", type=str, default=None, help="保存JSON报告到指定路径")
    ap.add_argument("--list-tiers", action="store_true", help="列出所有档位配置")
    args = ap.parse_args()

    if args.list_tiers:
        print(list_tiers())
        return 0

    # 档位契约自校验：任何档位区间越出硬规则2 立即拦下，不让漂移悄悄上线
    bad_tiers = validate_tiers()
    if bad_tiers:
        print("❌ 档位比例越出硬规则2 契约，已中止：", file=sys.stderr)
        for b in bad_tiers:
            print(f"   - {b}", file=sys.stderr)
        return 2

    if not args.total:
        ap.print_help()
        print("\n❌ 错误：必须指定 --total 总预算，或使用 --list-tiers")
        return 1

    try:
        total = parse_total_budget(args.total)
    except ValueError as e:
        print(f"❌ {e}")
        return 1
    if total <= 0:
        print(f"❌ 总预算必须 >0（解析得 {total}）")
        return 2

    # 面积必须为正：<=0 时原先静默降级（档位改按总预算粗判、且预算紧张预警被关闭），
    # 用户明明提供了面积却得不到任何提示。
    if args.area is not None and args.area <= 0:
        print(f"❌ 建筑面积必须 >0（收到 {args.area}）；不需要按面积判断请省略 --area")
        return 2

    # 检测档位
    if args.tier:
        tier = args.tier
        tier_reason = "用户指定"
    else:
        tier, tier_reason = detect_tier(total, args.area)

    # 计算拆分
    breakdown = calculate_breakdown(total, tier)

    # 预算紧张检查
    budget_tight = check_budget_tight(total, args.area, tier)

    # 引导话术
    guidance = generate_guidance(tier, budget_tight["is_tight"])

    # 组装报告
    per_sqm = total / args.area if args.area and args.area > 0 else None
    report = {
        "tool": "budget_calculator.py",
        "version": "1.0.0",
        "total": total,
        "total_display": f"{total/10000:.1f}万元（{total}元）",
        "area": args.area,
        "area_display": f"{args.area}㎡" if args.area else "未提供",
        "per_sqm": per_sqm,
        "per_sqm_display": f"{per_sqm:.0f}元/㎡" if per_sqm else "无法计算",
        "tier": tier,
        "tier_reason": tier_reason,
        "tier_description": TIERS[tier]["description"],
        "breakdown": breakdown,
        "budget_tight": budget_tight,
        "guidance": guidance,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text_report(report))

    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"\n📄 JSON报告已保存：{report_path.resolve()}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
