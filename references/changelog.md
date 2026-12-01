# 变更史

SKILL.md 只保留当前能力快照；完整的版本演进记录在这里。
上游基线与推送记录见仓库根 `UPSTREAM.txt` 与 `修改日志.md`。

> **📖 历史版本阅读提示**：本文件各版本条目**保留当时的历史数字**（如 18/20/21 条规则、
> demo 9 / fixed 1、59 项测试），反映的是**该版本当时的状态**，与当前版本（27 条规则、
> demo 10 / fixed 3、75 项测试）不同属正常演进。检索到旧数字时请以**最新版本条目**与
> `SKILL.md` 当前快照为准，不要把历史数字当作当前缺陷。历史记录不改写。

## v1.4.1 · 二次复检修订（对应《二次审查问题清单与修订报告》25 项）

依据外部复检报告修正，**零判定阈值与空间判定函数改动**（回归锁 demo 10 / fixed 3 不变）：

- **N1 命卦坐向 180° 硬 bug 修复**：`minggua.py` 原把 scene-schema 规定的内法线直接当
  minggua.md 定义的外法线「向」，坐向整体颠倒。改为「向 = normal+180°、坐 = normal」，
  LIMITS 扩为 6 条（宅向口径、北向未校准）。
- **功效断言清除**（check.py REMEDIES / evidence-registry IC 条目 / rules.md）：
  葫芦、五帝钱、发财树、聚宝盆、绿萝虎尾兰吸湿、以木调和水火等 → 实体隔断、
  稳固矮柜、排风除湿设备等措施；excerpt 保留资料原文不篡改，remedies 为项目执行口径。
- **视觉缓解 ≠ 验收**：3 条 RULE_ACCEPT 与 rule-chain 的 FS-KIT-005 从「磨砂玻璃/吊顶
  遮蔽完成」改为「以实墙/投影带几何复测为准」。
- **文档一致性**：E7/E8 重号→E11/E12；FS-BED-007 归类回卧室章；README 回归锁
  10/3、10 份资料、75 项测试、Python 3.8+；「每条都有第二条腿」统一为「依据性质分层
  登记、并非每条都有独立支持」；冰箱五行归属标注现代说法差异；鲁班尺输入校验
  （拒 bool/非数值/≤0/非有限值）+ 吉格中央 docstring；evaluate 排序改严重度优先
  （high/medium/low/总数/新增数）并同步测试回归锁。
- **诚实口径**：README 不再声称「10 份资料全部核对完成」（6 份扫描版无文字层，
  无 verification 字段，claims 8 条全 pending）；rule-chain 完整链覆盖核心 17 条如实声明。

## v1.4 · 行业共识层与分层化解方法库

依据《居家住宅风水禁忌及化解方法》PDF（铭创设计研发中心 2026-02，61 页全量文字提取，
SHA-256 指纹已登记）扩充——该书是行业内知名机构的系统性整理，登记为 evidence-registry
**第四层证据 `industry_consensus`**（IC-001~IC-020）：性质介于已核验设计依据与典籍背景
之间的**现代转述层**，可信赖其行业共识地位，但不得作为典籍原文引用、不进 claims 核验、
不提升任何风水规则的 citation_status。引用时表述为「据行业共识资料（现代整理）」。

**新增 6 条规则（21 → 27）**，全部为行业共识选题的几何转译：

- `FS-LIV-003` 横梁压沙发、`FS-DIN-002` 横梁压餐桌：FS-BED-004 判定逻辑的对象扩展（投影类，不受比例影响）
- `FS-DIN-001` 餐桌对门（直冲煞）：入户门/厨房门视线锥判定；茶几类 table 不误判
- `FS-STU-001` 书桌背后有靠：与 FS-LIV-001 沙发靠山同构
- `FS-KIT-005` 炉灶背后有靠：heading 反方向净空判定
- `FS-LIV-004` 明财位受污：入户门对角线 ±45° 财位核心区与厨卫房间重叠（杂物状态几何不可判，由网站 3D 视图目视核对）
- `FS-KIT-001` 扩展：冰箱计入水系，灶-冰箱间距与灶-水槽同阈值（IC-009）

**分层化解方法库（REMEDIES）**：`check.py` 的 REMEDIES 表为每条命中的违规附加
`remedies = {primary（根治）, fallback（缓解列表）, source（IC 编号）}`——用户挪不了
承重门、做不了吊顶时的低成本 Plan B（过膝门帘常闭 / 高背床头板 / 磨砂玻璃 / 人造靠山
矮柜……）。原 `suggestion` 字段保留向后兼容。测试固化：REMEDIES 键必须指向真实规则、
IC 引用必须指向登记表真实条目（tests/test_check.py TestV14IndustryConsensus）。

阈值来源标注随之扩为五层：national_standard / **industry_consensus**（v1.4 新增）/
book_ergonomics_referenced / project_convention / geometry_consistency。

demo 回归锁随规则集变化：`demo_scene.json` 应命中 **10 条**（新增 FS-LIV-004 财位受污，
demo 对角线恰为厨房——合法新命中）；`demo_scene_fixed.json` 应剩 **3 条**
（FS-ENT-001 建筑门位 + FS-KIT-005 灶无靠 + FS-LIV-004，均为场景真实存在、旧规则未覆盖的问题）。

## v1.3 · 证据链、复检与阈值国标化（首批核心规则）

针对床头、门床关系、厨房关系 8 条核心规则 + 通道/门宽类 3 条，把「原页 → 主张 → 阈值 → 判定 → 建议 → 复检」链路落到机器可读数据：

- `references/rule-chain.json`：每条登记主张文本、候选出处（candidate_unverified）、阈值来源（四层标注：national_standard / book_ergonomics_referenced / project_convention / geometry_consistency，见 threshold_source_legend）、适用条件与复检验收标准。
- `reasoning.attach_chains(result)`：给 violations / passed_rules / skipped 中的核心规则项附加 `chain` 字段（含 citation_status）。判定结果本身不变。
- `reasoning.compare_results(baseline, current)`：复检对比，输出 resolved / remaining / new 与 skipped 变化；同规则对象组合变化保守计为「一解决一新增」，不假装知道是修好了。网站端为 `POST /api/recheck`。
- `references/classic-disagreements.json` + `reasoning.conflicts_for(rule_id)`：经典流派分歧按登记表**并列呈现**（如床位吉方的八宅与玄空两派说法），每方标注出处状态（secondary_unverified = 二手通行说法未核原书），不裁决、不调和出新规则。conflict_detection 状态为 `registry_based_listing`——按登记表呈现已实现，**自动发现登记表之外的新冲突仍未实现**。
- `scripts/evaluate.py` + `POST /api/evaluate-options`：候选布局方案**全量复检**——每个方案在完整规则集上重跑，输出复检违规数、与基线对比的 resolved/remaining/new，按复检结果排序；用户需求（needs）原样透传、只用于在可行方案之间选择，不豁免复检。

**阈值来源升级（v1.3 后期）**：能对上国标的阈值从 project_convention 升为 national_standard 并携带条文级证据引用（reference_id → evidence-registry 已核验条目，含条文号/页码/书籍 SHA-256 指纹）：

- 新增 **FS-GEN-005 门通行净宽分级**（规则 20 → 21，claim_type=regulatory）：户门 ≥0.90 / 卧室门 ≥0.80 / 厨卫门 ≥0.70，直接采用 GB 55038-2025 4.1.14（已核验 DB-GB38-004）。门必须显式声明 width，任一门缺失整条记 skipped。
- FS-GEN-003 主通道净宽 0.90：来源升级为 GB 55038-2025 4.1.13（DB-GB38-003），档位取舍如实标注（项目取最低档，复检按实际用途档）。
- FS-BED-006 床侧通道 0.60：项目自定值，标注已核参考值（解剖书 MIN.450 / 人机 914，双档报告）。
- FS-KIT-002 灶-门距离 0.90：与 GB 50096 5.3.5 设备净距**数值巧合但语义不同**，已显式标注不得冒充引用。
- 隔离红线不变：国标依据只声明阈值出处，**不提升风水主张的 citation_status**；
  regulatory 规则不挂风水主张（claims 无对应条目），测试固化见 tests/test_reasoning.py ThresholdSourceTests。

边界不变：citation_status 为 unverified 时仍不得生成原书引文或精确页码；chain 里的主张候选出处只是逐页核对的方向，不是已核实证据。

## v1.2 · 规则扩充、交底卡与文化模块

- **规则 18 → 20**：FS-KIT-004（灶台邻近卫生间门）、FS-BED-007（卫生间门冲床），均属水电阶段硬约束。
- **交底卡**：输出新增 `handover_cards`，按动工前/水电/泥木/竣工四阶段组织，每条带验收标准。
- **鲁班尺模块**：门光尺八格 + 吉四字（财义官本），依据 E8 p.109（✅）；逐格星名释义 🔶 待核。
- **地域模块**：省份/大区 → 方位五行 → 色彩/意象提示（只到色彩层，实体化建议一律降级）；依据 E7 p.134（✅）+ p.115（⚠️），推演段标 🔶。**不做地域排名、不做迁居建议、不实施财位类内容（两书核对 0 命中）。**
- **命卦四吉方**：查 E7 p.96 大游年表（✅），只做方位陈述，不生成布局建议。

## v1.1 · 参数集中化

阈值全部集中到 `scripts/check.py` 顶部 `PARAMS` 字典，规则函数内不再散落魔法数字；`references/parameters.md` 参数表同步。

## v1.0 · 初始规则集

18 条规则（BED/ENT/GEN/KIT/LIV 五类）、二维俯视场景 schema、JSON/MD 双输出、demo 场景回归锁。
