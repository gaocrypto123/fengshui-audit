---
name: fengshui-audit
description: 户型与家具布局的「风水+国标」双重检测规则引擎。输入二维俯视场景 JSON（墙/门/梁/家具矩形/房间），27 条确定性几何规则查出床头不靠墙、门冲床、横梁压顶、灶贴水槽、门宽低于国标下限等问题，输出分级违规清单、根治+缓解两级建议与证据链，支持调整后复检对比与多方案全量评测。当用户说「帮我检查这个户型」「这样摆床/沙发/灶台风水有问题吗」「门对着门怎么化解」或提供 .json 场景文件、提及风水检测/布局审查时使用。不适用：吉凶断言、八字合婚、择日；命卦仅作默认关闭的文化参考模块。
compatibility: 纯 Python 标准库实现，零第三方依赖，无网络需求；Python 3.8+。
metadata:
  version: 1.4.0
  author: DualYun（Immerse·Home）
---

# 风水审查

把"风水禁忌"翻译成可几何判定的空间规则，跑一遍，给出能落地的调整建议。

这套东西的价值不在"算命"，在于**很多传统禁忌恰好与人因约束、国家规范重合**。
所以判完之后既说文化维度，也给国标依据——这是让产品站得住脚的关键。

## 三层分工

| 层 | 做什么 | 在哪 |
|---|---|---|
| **L1 判定** | 纯几何计算，27 条规则出违规清单，并按施工工序组织成交底卡。不做解释，不说人话 | `scripts/check.py` |
| **L2 知识** | 每条规则的依据、阈值来源、文献出处 | `references/rules.md`、`evidence.md`、`parameters.md` |
| **文化参考层** | 鲁班尺核查（`scripts/lumanchi.py`）、地域五行（`scripts/region.py`）、命卦+四吉方（`scripts/minggua.py`）——均默认/按需关闭，只做文化陈述，不进违规 | 随 `--culture` 或独立 CLI 调用 |
| **L3 表达** | 语气分级、长短版、语言红线 | `references/output-style.md` |

判定必须是确定性的：同一套数据跑两次结果必须一样。解释可以发挥，结论不能。

## 工作流

### 1. 拿到户型数据

需要的是一份俯视平面 JSON：墙、门、梁、家具矩形、房间。格式见 `references/scene-schema.md`。

手上有的是图片、还是设计软件导出的数据、还是只有口头描述？

- **已有结构化数据** → 直接映射到 schema
- **只有户型图** → 结合图读出墙/门坐标，按 schema 手写（一个 80 m² 户型约 40 行 JSON）
- **只有文字描述** → 先把描述落成 JSON 再判定。不要跳过这步直接"凭感觉说风水"，
  那样结论无法复现，也说不清依据

不确定某个字段怎么填时，看 `assets/demo_scene.json` —— 它是完整可跑的样板。

图片或文字不能证明的尺寸、朝向、梁位不得猜成确定事实。先列出不确定字段，向用户确认影响结论的尺寸；未知集合省略，只有确认不存在才填空数组。估算结果必须说明依据，不能称为实测或合规认证。

### 2. 跑判定

```bash
python scripts/check.py --scene <你的场景.json>                # JSON 结果
python scripts/check.py --scene <场景.json> --format md        # 人读的报告
python scripts/check.py --scene <场景.json> --only FS-BED-001,FS-KIT-001   # 只跑指定规则
python scripts/check.py --list                                 # 列出 27 条规则
```

先跑 `assets/demo_scene.json` 验证环境正常——它埋了 10 处问题，应命中 10 条
（v1.4 规则集，回归锁）。跑出来不是 10 条，说明脚本被改过或数据格式对不上。

`assets/demo_scene_fixed.json` 是同一套户型的"调整后"版本，应剩 3 条
（入户门对卫生间门 = 建筑门位问题；灶无靠、财位受污 = 家具/房间层面遗留）。
两个文件对比着跑，就是「提示 → 调整 → 复检」的完整闭环，演示和自测都用这一对。

### 3. 读结果

输出里三个数组，**三个都要向用户交代**：

- `violations` —— 需要调整的，已按严重度排序
- `passed_rules` —— 通过的
- `skipped` —— **因数据缺失没判成的**

`skipped` 最容易出事。用户会默认"没报问题 = 没问题"，而实际是"压根没检查"。
必须明说：「另有 N 项因缺少梁数据未能检查」。

`object_labels` 已经是对用户友好的名字（「次卧床」「北墙」），
`suggestion` 里的占位符也已替换好，直接用。

### 4. 组织输出

严格按 `references/output-style.md`：severity 决定语气，四段式卡片，长短两版。

用户问"凭什么"时再去 `references/evidence.md` 查出处的**核对状态**——
标 ⚠️ 的不能断言"该书有载"，只能说"项目记录归于该书，原文尚待核对"，不能报页码；标 🔶 的必须说明是二手转引。

## 典型对话示例

**例 1 · 用户给了场景 JSON**
> "帮我检查一下这个户型有什么问题"

拿到 JSON → 对照 `references/scene-schema.md` 校验字段完整 → 跑
`python scripts/check.py --scene scene.json --format md` → 向用户交代
violations（按严重度）+ passed + skipped，并明说"N 项因缺 X 数据未检查"。

**例 2 · 用户只有户型图**
> "这是我家户型图，帮我看看风水"

先读图提取墙/门/家具坐标写成 schema JSON（80 m² 约 40 行）→ 列出图中
无法确认的尺寸（比例、门宽、梁位）向用户逐项确认 → 再跑判定。**不得跳过
落 JSON 直接凭感觉说**——结论必须可复现。

**例 3 · 用户改完布局要求复检**
> "我把床挪走了，你再看看"

跑 `scripts/reasoning.py` 的 `compare_results(baseline, current)`——先确认
手上有调整前的基线输出（没有就先跑当前版当新基线），汇报
resolved / remaining / new 三组，不打"全部通过"的包票，new 违规要主动报。

**例 4 · 用户要在两个摆法之间选**
> "床靠东墙还是靠北墙好？"

用 `scripts/evaluate.py` 对两个方案**全量复检**（完整 27 条规则，不是只跑
相关规则），按复检违规数排序汇报；用户偏好只用于在都可行的方案间选择，
不豁免复检。

## 三条不能破的线

**不做吉凶断言。** 不说「大凶」「破财」「影响运势」。规则库的 `violation_text`
已经是「传统观念认为……；从环境心理/国标角度看……」的双解释写法，照抄，别加强。

**不承诺功效。** 风水在这里是文化参考 + 空间约束，不是"调完就顺"的功能承诺。

**跳过不等于通过。** 见上。

## 当前版本能力（v1.4）

27 条规则 = 风水典籍/行业共识的几何转译 + 国标强制条文（已核验到页码）。
每条违规附**根治 + 缓解两级建议**（`remedies`：挪不动承重件时的低成本 Plan B）
与机器可读证据链（`chain`：主张出处 / 阈值五层来源 / 复检标准）。
支持复检对比（`compare_results`）与多方案全量评测（`scripts/evaluate.py`）。
阈值来源五层标注：national_standard / industry_consensus / book_ergonomics_referenced /
project_convention / geometry_consistency。
隔离红线：国标与行业共识只声明阈值出处，不提升风水主张的验证状态（citation_status）。

版本演进与各轮细节见 `references/changelog.md`。

## 可选的第四层：文化参考（默认关闭）

`scripts/minggua.py` 按**八宅派**约定，用出生年份算居住者命卦，再与宅向比对。

**它不在 27 条判定里，也不该往里挤。** 结果只出现在输出的 `culture_reference` 字段：
不进入 `violations`、不计入 severity 统计、不生成任何改动建议。

```bash
python scripts/check.py --scene scene.json --culture
```

启用条件：场景 `meta.owner` 里有 `birth_year` 和 `gender`；缺了就如实说缺什么。

为什么单独拎出来——这 27 条的依据性质各不相同（国标、人体工程学、行业共识、项目转译），**并非每条都有独立支持，但每条的依据性质都在证据链中如实分层登记**；命卦没有任何可验证依据，撑不起来。
掺进判定层，被问"这不就是算命吗"的时候，前面 27 条的论证会被一起拖下水。
分开摆，反而能主动说："我们区分了可验证的空间约束与不可验证的文化解释。"

算法表、流派局限、5 黄寄宫处理见 `references/minggua.md`。
出处状态：🔶 **二手转引，原书未核**，引用时只说"据八宅派通行说法"，不要报书名页码。

## 文件导航

| 文件 | 什么时候读 |
|---|---|
| `references/rules.md` | 要解释某条规则、或用户问"为什么这条算问题" |
| `references/parameters.md` | 要调阈值、或用户质疑判定松紧 |
| `references/evidence.md` | 用户问出处、或需要应对"这是不是迷信"的质疑 |
| `references/output-style.md` | 每次组织输出前 |
| `references/scene-schema.md` | 要把数据转成输入格式 |
| `references/interview.md` | 要给 severity 找真实用户依据（访谈用） |
| `references/minggua.md` | 用户要求结合生辰八字、或问命卦怎么算 |
| `scripts/lumanchi.py` | 用户报门窗/家具尺寸要查鲁班尺吉凶（`python scripts/lumanchi.py 810 880`）|
| `scripts/region.py` | 用户提供省份/大区要地域文化参考（输出仅色彩/意象层）|
| `references/rule-chain.json` | 需要向用户解释核心规则的依据链、阈值来源或复检标准时 |
| `references/changelog.md` | 用户问「这个 skill 更新了什么」或排查历史行为差异时 |
| `assets/demo_scene.json` | 自检 / 演示：埋了 10 处问题，应命中 10 条（v1.4 回归锁） |
| `assets/demo_scene_fixed.json` | 闭环演示：把 demo 的问题逐项改掉后的结果，应剩 3 条 |

## 已知局限

这些要主动说，别等被问：

1. **阈值多数是初始假设**，不是从文献量出来的。`DIST_CORRIDOR_MIN = 0.90 m`
   已对齐 GB 55038-2025 的通厨卫强制下限，但通卧室/起居室的通道国标要求 1.00–1.10 m，
   本规则不区分去向——见 `parameters.md`。
2. **只支持矩形家具**。L 形沙发、转角柜需要拆成多个矩形。
3. **二维俯视**，不看层高（除"高家具遮光"用一维高度）。复式、错层判不了。
4. **部分出处仅核到书、未核到具体页码**，《阳宅三要》《鲁班经》是二手转引。`evidence.md` 里标了状态。
5. **严重度未经访谈验证**，目前是团队讨论稿的判断。
6. **命卦模块没有原书依据**。八宅派命卦配宅说通常归于《八宅明镜》，本仓库未收录该书，
   算法依据是通行命卦表（🔶 二手整理）。而且八宅只是流派之一，三合、玄空的判法不同。
   所以它被放在判定层之外，且默认关闭。

局限说清楚，比假装完备更可信——尤其这是要拿去答辩的东西。

## 常见错误排查

| 症状 | 原因 | 解决 |
|---|---|---|
| 跑 demo 命中数 ≠ 10（fixed ≠ 3） | 规则集/数据被改动，或版本混用 | 对照 v1.4 回归锁：demo=10、fixed=3；不符先 `git diff scripts/check.py` |
| 大量规则 skipped（约 24/27） | `meta.scale_estimated=true` 或 `scale.status` 非 confirmed——比例未标定 | 先标定图纸比例再判定；仅 3 条投影类规则（梁压）不受影响 |
| FS-GEN-005 整条 SKIP，提示门未声明 width | `doors` 缺 `width` 字段（缺省兜底 0.9 不算声明值） | 每扇门显式加 `width`；只量洞口也要写，复检再实测净宽 |
| 入户门识别不对 | 未标 `is_entry: true`，退化为 `doors[0]` | 显式标记入户门，输出 warnings 里也有提示 |
| L 形沙发/转角柜不参与判定 | 只支持矩形家具 | 拆成多个矩形分别登记 |
| 复检时报"无基线" | 复检需要调整前的完整输出 JSON | 调整前先保存一次 run 输出作为 baseline |
| `run_data` 抛 ValueError | 场景不合 schema（缺墙/门/必填字段） | 对照 `references/scene-schema.md` 修字段；错误信息会指明缺什么 |
| 输出全是 skipped 且"没报问题" | 缺梁数据/家具数据，"跳过 ≠ 通过" | 必须向用户明说未检查项，见工作流第 3 步 |

## 网站集成

使用 `scripts/check.py` 的 `run_data(scene_dict)` 直接计算，不需要写临时文件；原来的 `run(path)` 与 CLI 保持可用。输入错误抛出 ValueError，接入侧应返回可读的输入错误。`summary.violations` 是问题实例数，`summary.violated_rules` 是命中规则数；后者加 passed 与 skipped 等于本次 rule_count。关闭 low 后 rule_count 只计实际选择的规则。

法规与人因依据须分别核对；几何阈值命中不自动等于违反国家标准，不应将全部文化条目统称为强制规范。


## 引用与推理边界（本地增强）
默认仅形法空间关系，其他体系必须主动启用且分开呈现。读取返回值 reasoning：rule_evidence 未 verified 的，不得生成书籍原话、精确页码或“原书证明”的说法。references/evidence.md 为历史核对记录，不等于本次原页复核。
每条机器引用须在 evidence-registry.json 中登记书籍指纹、版本、PDF物理页、印刷页、摘录、支持的具体主张、直接/间接关系和核对人。项目阈值必须标项目参数，不得冒充古籍原文。
review_order 仅为解释顺序；当前不支持自动判断经典冲突。遇分歧先区分前提与流派；相同前提下仍冲突时并列呈现，不能自行折中生成新规则。候选改法必须在同一输入版本上全量复检；未复检不得声称改善。
