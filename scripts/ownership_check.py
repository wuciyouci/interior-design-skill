#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""事实归属一致性校验器（ownership_check.py）

把 SKILL.md 的「事实归属表」变成机器可查的规则。
校验八项（C1-C8），任一 FAIL 则退出码 1：

  C1 版本一致性 —— frontmatter.version 必须等于该技能 CHANGELOG 中标"当前版本"的版本
  C2 清单可达性 —— SKILL.md「本套工具包含」列出的路径必须真实存在
  C3 色温复述   —— 具体色温值(NNNNK)只应出现在归属处 skills/interior-styles/SKILL.md；
                   出现在主页或其它子技能即为复述违规（references/ 豁免：提示词示例可用）
  C4 计数声明   —— "N 风格...全部" 类声明必须与该表实际行数一致

用法：python -X utf8 scripts/ownership_check.py <skill根目录>
"""
import re
import sys
from pathlib import Path

# 让 Windows 控制台也能正确输出中文（同包其余脚本都有；本脚本原先缺失
# → 不带 -X utf8 直接调用时中文全部乱码）
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

OWNER_LIGHTING = "skills/interior-styles/SKILL.md"

SUB_SKILLS = [
    "skills/interior-styles/SKILL.md",
    "skills/interior-materials/SKILL.md",
    "skills/interior-floorplan/SKILL.md",
    "skills/interior-kujiale/SKILL.md",
]


def _read(p: Path) -> str:
    """读文本；编码回退 utf-8-sig → gbk。

    原先只试 utf-8 且裸 except 返回空串：GBK 保存的文件读不到 → C3/C4/C6
    在空文本上直接报 [OK]，把"一行都没扫到"当成了"没有违规"。
    """
    try:
        return p.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            return p.read_text(encoding="gbk", errors="replace")
        except Exception:
            return ""
    except Exception:
        return ""


def _fm_version(text: str):
    """读版本号。优先 metadata.version（框架支持的扩展容器）；
    回退顶层 version（兼容旧写法，v7.1.3 前）。"""
    m = re.search(r'^[ \t]+version:\s*["\']?([\d.]+)', text, re.MULTILINE)
    if m:
        return m.group(1)
    m = re.search(r"^version:\s*[\"']?([\d.]+)", text, re.MULTILINE)
    return m.group(1) if m else None


def c1_version_consistency(root: Path):
    """frontmatter.version 是否与 CHANGELOG 标注的'当前版本'一致"""
    fails = []
    targets = [("主技能", root / "SKILL.md", root / "CHANGELOG.md")]
    for s in SUB_SKILLS:
        sp = root / s
        targets.append((s, sp, sp.parent / "CHANGELOG.md"))

    for name, skill_f, change_f in targets:
        if not skill_f.exists():
            continue
        v = _fm_version(_read(skill_f))
        if not v:
            fails.append(f"{name}: frontmatter 缺 version")
            continue
        if not change_f.exists():
            continue  # 无 CHANGELOG 不判
        ct = _read(change_f)
        # 找标"当前版本"的条目版本号
        cur = re.findall(r"###\s*v?([\d.]+)[^\n]*当前版本", ct)
        if not cur:
            continue  # 未标"当前版本"不判（归属表要求：不应再标，此处仅校验标了的必须对上）
        for c in cur:
            if c != v:
                fails.append(
                    f"{name}: frontmatter version={v} 但 CHANGELOG 标'当前版本'的是 {c}"
                )
    return fails


def c2_inventory_reachable(root: Path):
    """SKILL.md「本套工具包含」列出的路径是否都存在"""
    fails = []
    sm = root / "SKILL.md"
    t = _read(sm)
    if "## 本套工具包含" not in t:
        return ["SKILL.md 缺「本套工具包含」章节"]
    seg = t.split("## 本套工具包含", 1)[1]
    # 允许字母后缀编号（11b. / 11c. …）：此前 `^\d+\.` 不认，
    # 导致 SKILL.md:281-284 的四个脚本条目**从未参与可达性校验**（假绿灯）。
    items = re.findall(r"^\d+[a-z]?\.\s+\*\*([^*]+)\*\*", seg, re.MULTILINE)
    for it in items:
        for part in it.split("·"):
            p = part.strip().rstrip("/").strip()
            if p and not (root / p).exists():
                fails.append(f"清单列出但磁盘不存在: {p}")
    # v7.1.5: README 也在扫描范围内（归属表规定 README 不另立清单）
    rd = root / "README.md"
    if rd.exists():
        rt = _read(rd)
        m = re.search(r"^##\s*本包包含[ \t]*\n(.*?)(?=^##|\Z)", rt, re.DOTALL | re.MULTILINE)
        if m:
            for p in re.findall(r"`([^`]+)`", m.group(1)):
                p = p.strip().rstrip("/")
                if p and p != "README.md" and not (root / p).exists():
                    fails.append(f"README 清单列出但磁盘不存在: {p}")
    return fails


def c3_lighting_restated(root: Path):
    """色温值是否被归属处之外的技能**声明性**复述。

    豁免：反例/冲突示例/禁止语境 —— 示例必须带具体数值才有意义，
    不是"复述归属事实"。命中以下标记的行跳过。
    """
    fails = []
    owner = root / OWNER_LIGHTING
    pat = re.compile(r"\b(\d{4})\s*K\b")
    # 示例/反例/冲突语境标记（中英）
    example_ctx = re.compile(
        r"示例|例如|比如|举例|反例|不得为|不得为了|冲突|CONFLICT|WARN|DRIFT|AVOID|禁止|忌|错误示范|e\.g\.",
        re.IGNORECASE,
    )
    scan = [("SKILL.md", root / "SKILL.md")] + [
        (s, root / s) for s in SUB_SKILLS if s != OWNER_LIGHTING
    ]
    for name, p in scan:
        if not p.exists():
            continue
        for i, line in enumerate(_read(p).split("\n"), 1):
            if pat.search(line) and not example_ctx.search(line):
                fails.append(
                    f"{name}:{i} 声明性复述了具体色温（归属 {OWNER_LIGHTING}）: {line.strip()[:70]}"
                )
    return fails


def _count_last_table_rows(seg: str) -> int:
    """数 seg 末尾那张连续 Markdown 表的数据行数（不含表头与分隔行）"""
    rows = 0
    seen_sep = False
    for line in reversed(seg.split("\n")):
        s = line.strip()
        if re.match(r"^\|[\s:|-]+\|$", s):       # 分隔行 |---|---|
            seen_sep = True
            continue
        if s.startswith("|"):
            rows += 1
        elif rows:
            break
    if seen_sep and rows:
        rows -= 1                                # 减去表头
    return max(rows, 0)


def c4_count_claims(root: Path):
    """'N 风格…已全部补齐' 类声明是否与紧邻上方的表格实际行数一致"""
    fails = []
    styles = root / OWNER_LIGHTING
    if not styles.exists():
        return fails
    t = _read(styles)
    for m in re.finditer(r"(\d+)\s*风格[^\n]*已全部补齐", t):
        claimed = int(m.group(1))
        rows = _count_last_table_rows(t[: m.start()])
        if rows and rows != claimed:
            fails.append(
                f"interior-styles: 声明「{claimed} 风格…已全部补齐」，紧邻该表实际 {rows} 行"
            )
    return fails


def c6_duplicate_copies(root: Path):
    """同一事实是否被维护成两份副本、且已漂移（v7.1.5 新增）"""
    fails = []
    sm = root / "SKILL.md"
    if sm.exists():
        t = _read(sm)
        d = re.search(r"Also triggers on:(.*?)(?:\nDo NOT|$)", t, re.DOTALL)
        mt = re.search(r"^  triggers:[ \t]*\n((?:^  - .+\n)+)", t, re.MULTILINE)
        if d and mt:
            desc = set(re.findall(r"'([^']+)'", d.group(1)))
            yaml = {x.strip() for x in re.findall(r"^  - (.+)$", mt.group(1), re.MULTILINE)}
            if desc - yaml or yaml - desc:
                fails.append(
                    "SKILL.md 触发词存在两份副本且已漂移："
                    f"仅 description={'/'.join(sorted(desc - yaml)) or '无'}；"
                    f"仅 metadata.triggers={'/'.join(sorted(yaml - desc)) or '无'}"
                )
    rd, cl = root / "README.md", root / "CHANGELOG.md"
    if rd.exists() and cl.exists():
        # 版本号要求至少两段（\d+\.\d+）。此前用 `v?([\d.]+)`，把 README 里
        # `### 1. output_audit.py` 这类**脚本章节编号**当成版本号 "1."，
        # 于是 README 与 CHANGELOG 的版本集合永远不等 → 干净包上门控恒红，
        # 而 SKILL.md:59 又保证"全过 exit 0"。
        VER_H = r"^###\s*v?(\d+\.\d[\d.]*)"
        rv = set(re.findall(VER_H, _read(rd), re.MULTILINE))
        cv = set(re.findall(VER_H, _read(cl), re.MULTILINE))
        if rv and cv and rv != cv:
            fails.append(
                "README 与 CHANGELOG 各维护一份版本史且不一致："
                f"仅README={sorted(rv - cv)[:6]}；仅CHANGELOG={sorted(cv - rv)[:6]}"
            )
    return fails


def c7_archive_claims(root: Path):
    """CHANGELOG 标「已归档」的版本，versions/ 必须有对应快照（v7.1.5 新增）"""
    fails = []
    cl = root / "CHANGELOG.md"
    if not cl.exists():
        return fails
    vdir = root / "versions"
    for v in re.findall(r"^###\s*v?([\d.]+)[^\n]*已归档", _read(cl), re.MULTILINE):
        if not (vdir / f"SKILL-v{v}.md").exists():
            fails.append(f"CHANGELOG 标 v{v}「已归档」，但 versions/SKILL-v{v}.md 不存在")
    return fails


def c8_version_marks(root: Path):
    """「当前版本」标记必须只出现在与 frontmatter 一致处；README 也在扫描范围内（v7.1.5 新增）"""
    fails = []
    want = _fm_version(_read(root / "SKILL.md")) if (root / "SKILL.md").exists() else None
    targets = [("SKILL.md 所属 CHANGELOG", root / "CHANGELOG.md"), ("README", root / "README.md")]
    for name, p in targets:
        if not p.exists():
            continue
        for i, line in enumerate(_read(p).split("\n"), 1):
            # 只看标题行（### vX.Y.Z … 当前版本）；正文里提到"当前版本"不算标记
            m = re.match(r"^###\s*v?([\d.]+)[^\n]*当前版本", line)
            if m and want and m.group(1) != want:
                fails.append(f"{name}:{i} 标「当前版本」为 v{m.group(1)}，但 frontmatter 是 {want}")
    return fails


ROUTE_HEAD = re.compile(r'^##+\s*[^\n]*(路由表|强制触发规则表|Load ?Map|加载表)[^\n]*$', re.MULTILINE)


def c5_single_route_table(root: Path):
    """路由表唯一性：主 SKILL.md 只允许存在一张「触发→加载」表。

    v7.1.4 前本包同时有「强制触发规则表」与「Load Map」两张，
    且对同一触发给出不同加载指令 —— 路由层自身的归属违规。
    """
    p = root / "SKILL.md"
    if not p.exists():
        return []
    heads = ROUTE_HEAD.findall(_read(p))
    if len(heads) > 1:
        return [f"SKILL.md 存在 {len(heads)} 张路由表（应唯一）: {heads}"]
    return []


def main():
    if len(sys.argv) < 2:
        print("用法: python ownership_check.py <skill根目录>", file=sys.stderr)
        sys.exit(2)
    root = Path(sys.argv[1]).resolve()
    if not (root / "SKILL.md").exists():
        print(f"[ERROR] 不是技能根目录（无 SKILL.md）: {root}", file=sys.stderr)
        sys.exit(2)
    # 目标类型校验：必须是**主技能根**（含 skills/ 子技能目录）。
    # 此前只要求"有 SKILL.md"，于是把子技能目录当根扫描 → C3 会把该子技能
    # 自己的色温全部判成"复述违规"（实测 styles 目录喷 62 项假阳性）。
    if not (root / "skills").is_dir():
        print(f"[ERROR] 该目录不是主技能根（缺 skills/ 子技能目录）: {root}", file=sys.stderr)
        print("        本脚本只在主技能根运行；它按「事实归属表」跨子技能比对，", file=sys.stderr)
        print("        对单个子技能目录执行会产出大量假阳性。请在主根执行。", file=sys.stderr)
        sys.exit(2)

    checks = [
        ("C1 版本一致性", c1_version_consistency),
        ("C2 清单可达性", c2_inventory_reachable),
        ("C3 色温复述", c3_lighting_restated),
        ("C4 计数声明", c4_count_claims),
        ("C5 路由表唯一", c5_single_route_table),
        ("C6 副本漂移", c6_duplicate_copies),
        ("C7 归档声明", c7_archive_claims),
        ("C8 当前版本标记", c8_version_marks),
    ]
    total = 0
    print("=== 事实归属一致性校验 ===")
    for label, fn in checks:
        fails = fn(root)
        total += len(fails)
        if fails:
            print(f"[FAIL] {label} —— {len(fails)} 项")
            for f in fails:
                print(f"    - {f}")
        else:
            print(f"[OK] {label}")
    print("=" * 30)
    if total:
        print(f"[FAIL] 共 {total} 项归属违规 —— 按 SKILL.md「事实归属表」以唯一归属列为准修正")
        sys.exit(1)
    print("[PASS] 全部通过")
    sys.exit(0)


if __name__ == "__main__":
    main()
