# 室内设计AI工作流 Skill 包 · 安装使用指南

## 本包构成

> **完整交付清单见 `SKILL.md` §本套工具包含（唯一来源）。**
> 本 README 不另立清单——2026-09-12 前此处有一份 5 项清单，已与磁盘实际（16+ 项）漂移，故只留指针。

结构：**1 个根技能 + 4 个子技能（`skills/interior-*/`） + 5 个 references**，另含 `scripts/`、`evals/`、`gotchas/`、`examples/`、`versions/`。

## 适用工具

ChatGPT（GPT-4/4o/5）·Claude（Claude Code/Project）·Kimi·豆包·DeepSeek

## 安装方法

### 在线试用（免本地配置）

无需复制 `SKILL.md` 或在本地配置 Python / ComfyUI 环境，可直接在浏览器中[上传白模或户型图在线生成室内设计方案与效果图](https://socialistic.ai/zh/skill/interior-design-skill-a9ae88?utm_source=github&utm_medium=readme&utm_campaign=20261221-social-image-skills&utm_content=hyperlink)（支持文字描述户型需求或上传图片，内置 28 种风格配方与比例预算拆分）。

### Claude Code

1. 将整个文件夹放到 `~/.claude/skills/interior-design/`
2. 重启 Claude Code·自动识别

### ChatGPT / Kimi / 豆包 / DeepSeek

1. 打开 `SKILL.md`·全选复制
2. 粘贴到**自定义GPT/助手设置**的"系统提示词/Instructions"框中
3. 保存·新建对话即可使用

### 普通聊天窗口

1. 复制 `SKILL.md` 全部内容
2. 粘贴到聊天框·加一句"请按以上规则执行"
3. AI确认后即可开始输入需求

## 快速开始

**主用途：白模出效果图**

> 这张白模（附图）换成奶油风，客厅。
> 备注：窗外要高楼，不是院子。

AI 会先读图，把结构认成一张表给你确认（哪件是什么、在哪），确认后再写提示词、再出图。**这一步不能跳**——不认结构直接写词，电视会被画成挂画、窗会被画成实墙。

**次用途：文字咨询出方案**

> 我家89㎡三室一厅，常住夫妻二人和一个孩子，想装原木风，预算档位偏经济，没有户型图。

新手模板（在 SKILL.md 末尾）：

```
我家是____㎡，____室____厅____卫，常住____人。
想要____风格，重点需求是____。
预算档位：经济 / 舒适 / 高端。
是否有户型图：有 / 没有。
```

## 脚本工具用法（能代码就代码）

本包包含5个Python脚本，把可机械化的操作全部代码化，减少LLM检索负担和幻觉风险。

分工：**出图链路**用 `style_formula_assembler`（拼风格配方）与 `output_audit`（交付前审查）；**开发与自检**用 `audit`、`ownership_check`、`budget_calculator`。

### 1. output_audit.py — 输出审查（交付前必跑）
把SKILL.md §输出审查机制的21项审查清单代码化，对生成的方案/提示词文本做确定性检查。
```bash
python scripts/output_audit.py --input 方案.txt              # 审查设计方案
python scripts/output_audit.py --input 方案.txt --strict     # 严格模式（WARN也算不通过）
python scripts/output_audit.py --input 方案.txt --json       # JSON格式输出
python scripts/output_audit.py --list-checks                  # 列出全部21项审查
```
检查项：风格关键词/配色60-30-10/灯光色温K/光源可追溯/材质配方/材质三要素/无抽象词/户型流程/承重墙/尺寸验证/走道宽度/五件套齐全/负面词/酷家乐公式/品牌词/硬规则合规/一致性矩阵/风格漂移/设计渲染分离/无绝对承诺词/完成协议。

### 2. budget_calculator.py — 预算比例拆分（硬规则2代码化）
输入总预算+面积，自动按四档位比例拆分，只比例不报价。
```bash
python scripts/budget_calculator.py --total 15万 --area 89    # 总预算15万，89平米
python scripts/budget_calculator.py --total 150000 --tier 舒适型  # 指定档位
python scripts/budget_calculator.py --list-tiers                 # 列出四档位配置
python scripts/budget_calculator.py --total 15万 --json         # JSON输出
```
四档位：经济型(800-1500元/㎡)/舒适型(1500-2500)/品质型(2500-4000)/豪华型(4000+)。预算偏紧自动预警并给出妥协项建议。

### 3. style_formula_assembler.py — 风格配方自动拼装
从interior-styles+interior-materials配方表确定性解析，拼装风格四件套（关键词+配色+灯光+材质）+AI生图提示词模板。
```bash
python scripts/style_formula_assembler.py --list                    # 列出全部28种风格
python scripts/style_formula_assembler.py --style 现代简约           # 拼装指定风格
python scripts/style_formula_assembler.py --style 现代简约 --space 客厅  # 指定空间修饰
python scripts/style_formula_assembler.py --search 奶油               # 模糊搜索
python scripts/style_formula_assembler.py --style 法式 --json         # JSON输出
```

### 4. audit.py — 文件级审计（Skill开发用）
```bash
python scripts/audit.py SKILL.md                    # L1文件审计
python scripts/audit.py --prompt 提示词文本          # L2提示词运行时一致性检查
```

### 5. ownership_check.py — 事实归属一致性校验
```bash
python -X utf8 scripts/ownership_check.py .          # 全过exit 0
```
校验：版本一致性/清单可达性/色温复述/计数声明/路由表唯一/副本漂移/归档声明/当前版本标记（C1-C8）。

---

## 生成效果图

1. **读图**（`references/读图协议.md`）：定相机 → 划功能带 → 逐块五问 → 标歧义 → 出空间事实表 → 你确认
2. **出词**：锁定句 → 身份段（逐件点名）→ 形体照抄 → 材质与摆件 → 光
3. **出图**：本地 ComfyUI + Qwen-Image-2.1（主力），或在线 豆包 / 即梦 / Midjourney
4. **验收**：按同一组区域复裁，逐件报「在 / 不在 / 变样」

**两条默认开着，不用开口**

- **窗外景**：默认院子（灌木绿篱、石板小径、矮院墙、树冠，远景带空气透视、越远越淡）；想换城市高楼，备注一句「窗外高楼」即可，光会跟着从有形光切成漫射光加幕墙反射。
- **空位陈设**：开放格、搁板、柜内空位自动配摆件，摆什么材质按该风格的摆件材质族走（例：新中式＝白瓷／铜器／竹木器）。

## 注意事项

- 本工具不替代专业设计师、施工图和现场量房
- 涉及承重墙、燃气、强电、防水必须咨询专业人员
- 方案中预算仅作比例参考·实际花费以当地报价为准
- MIT License · 免费开源 · 可自由使用 / 修改 / 分发（保留署名）


---

# 使用须知与免责声明


1. 本工具为AI辅助方案构思工具，输出内容**不替代**施工图、结构鉴定、水电深化图、消防审查、燃气改造许可和现场量房。
2. 涉及承重结构、燃气、强电、防水、消防、外立面、窗户改造时，**必须由物业或专业人员现场确认**。
3. 方案中的预算内容仅作比例/档位参考；**不输出具体品牌推荐和价格**。实际花费以当地装修公司/施工方/商家报价为准。
4. 本项目为**免费开源**（MIT License）。可自由使用、修改、分发，保留原作者署名即可。
5. 因AI模型输出存在随机性，同一输入可能产生不同结果。使用者应自行判断方案的适用性和安全性。
6. 作者不对因使用本工具产生的任何装修决策、施工事故、财产损失承担法律责任。

---

## 版本

> **完整变更历史见 `CHANGELOG.md`；历史快照见 `versions/VERSIONS.md`。**
> 当前版本以 `SKILL.md` 的 `metadata.version` 为准。
> 本 README 不再维护第二份版本史——2026-09-12 前此处有一份副本，其中 4 条仍错误标着「当前版本」（v7.0.1/v6.11.5/v6.11.2/v6.11.1），与 CHANGELOG 已经漂移，故只留指针。
