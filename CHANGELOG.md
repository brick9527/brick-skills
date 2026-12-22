# Changelog

本仓库所有重要变更记录于此，格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/)，
版本号遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

`0.1.x` 为单技能仓库 `doc_governance` 时期，版本号即 doc-governance 技能版本；
`0.2.0` 起升级为多技能合集 `brick-skills`，条目按技能标注。

---

## [Unreleased]

### Added
- 

### Changed
- 

### Fixed
- 

### Removed
- 

---

## [0.9.0] - 2026-12-22

### Added
- `doc-to-md` 图片索引按需生成：`pdf_extract.py` 在 `extract.json` 新增 `stats.has_images` / `image_index_needed` / `image_index_skip_reason`；全书 0 张图或疑似图片型 PDF（扫描件）时跳过图片索引步骤、不生成索引文件，交付说明写明跳过原因；docx / xlsx 模板同步「无图表 / 图片时跳过索引」
- 新增「标题标号规范」：转换稿保留原书已有编号，原书标题没有编号时按 一级 `1.概述` / 二级 `1.1 产业概述` / 三级 `1.1.1 产业结构` / 四级 `1.1.1.1` 依次补编号（只补编号、不改标题文字）；不确定项清单 / 图片索引 / 自检表等辅助文件自拟的标题层级同样遵循该规范
- `pdf_extract.py` 区分空白页与疑似扫描页：`stats.blank_pages`（无文字、无表格、无图片）与 `stats.image_only_pages`（无文字但含图片）；空白页不在正文中出现，底稿标记 `(blank page, omit from manuscript)`，只在不确定项清单「低风险推断」区逐页登记（如 `P8 空白页（无文字、表格、图片），已省略`）

### Changed
- `doc-to-md` 版本升至 0.4.0，仓库版本升至 0.9.0

---

## [0.8.1] - 2026-12-21

### Added
- `pdf_extract.py` 并行安全上限：硬上限 4 个进程；多核机器始终留 1 核给系统；按当前可用内存与 PDF 体积估算进程数（每进程预算 0.4GB + min(PDF体积GB, 1.5GB)，至少给系统留 1.5GB），内存紧张时自动降档直至串行；读不到内存信息时保守取 2；手动传入更大的 `--workers` 会被压回安全上限并在终端与 `extract.json` 的 `workers_notes` 中说明
- 抽取结果逐页落盘、`draft.md` 最后逐页读盘拼接，不再把整本底稿常驻内存；子进程漏页会写入 `warnings`
- `SKILL.md` 与 `references/pdf-to-md.md` 收紧子代理并发：K = min(4, ⌈章节数/2⌉, 客户端并发上限 − 1)，同一时刻最多 K 个在跑，完成一批再补一批（滑动窗口），不一次性全量派发

### Changed
- `doc-to-md` 版本升至 0.3.1，仓库版本升至 0.8.1

---

## [0.8.0] - 2026-12-21

### Added
- `doc-to-md` 的 `pdf_extract.py` 新增 `--workers` 多进程并行抽取：默认 `0` 自动（页数 ≥ 40 时取 min(CPU 核数, 4)，小文档自动串行），按页号轮转分片平衡复杂页；200 页样本单核 3.9s → 4 进程 2.1s，输出与串行完全一致（子进程异常按页捕获并写入 warnings）
- `SKILL.md` 与 `references/pdf-to-md.md` 新增「并行归并（subagent）」编排：≥ 4 个章节文件时主流程先定死章节清单（文件名 / 页码范围 / 底稿页文件），并行派发 2–4 个子代理各写自己批次的成稿，共享汇总文件（不确定项清单、图片索引表、自检表）只由主流程汇总写入，并提供提示词模板与不支持 subagent 时的串行回退

### Changed
- `doc-to-md` 版本升至 0.3.0，仓库版本升至 0.8.0

---

## [0.7.0] - 2026-12-21

### Added
- `doc-to-md` 新增 `scripts/pdf_extract.py`：PyMuPDF 驱动，一次调用把 PDF 文本层、表格、图片抽成 Markdown 底稿（`_draft/draft.md` + 逐页 `pages/pNNNN.md` + `extract.json` 清单），原图按 `图P<页>-<序号>` 原分辨率导出；自动剔除跨页重复页眉页脚、按编号/字号/目录猜标题层级、表格竖线转义并标记 `merged` 合并单元格数、标记疑似扫描页/双栏页；关闭 PyMuPDF 2.x 默认的 ML 版面分析（onnx 推理），实测约 60 页/秒
- `doc-to-md` PDF 分支改为「脚本抽底稿 → 模型归并校对」：不再用 Read 逐页读图转写，模型只做章节归并、frontmatter/双链、表格核对、不确定项与抽检，仅个别可疑页按页复核
- `references/pdf-to-md.md` 新增第 0 段脚本抽取说明，主提示词改写为基于底稿的归并提示词，占位符新增 `{{底稿目录}}`，PDF 图片命名改为 `图P<页>-<序号>`（由脚本直接导出）
- `source_profile.py` PDF 分支优先使用 PyMuPDF（快速精确），未装时回退 pypdf 或标准库估算
- `check_output.py` 新增底稿注释标记残留检查（`<!-- page N -->`、`<!-- table ... -->`）

### Changed
- `doc-to-md` 版本升至 0.2.0，仓库版本升至 0.7.0

---

## [0.6.0] - 2026-12-21

### Added
- 新增技能 `doc-to-md` v0.1.0：PDF / Word / Excel 原文转录为 Obsidian Markdown。核心流程为「先粗看 → 带选项交互对齐 → 复述对齐结论并经用户确认 → 分批转录 → 不确定项清单 → 图片索引 → 程序化质检」，硬规则为"先转录后理解、只转录不改写、不确定不猜"；定位口径按格式区分（PDF 物理页 / Word 章节段号 / Excel Sheet+单元格），并禁止 Word、Excel 产物出现编造页码
- `references/pdf-to-md.md`、`references/docx-to-md.md`、`references/xlsx-to-md.md`：三份四段式转录模板（主提示词 → 不确定项登记 → 图片索引 → 质量检查），由 `input/` 下的提示词模板整理而来
- `scripts/source_profile.py`：统计源文件画像（PDF 页数与目录、DOCX 标题/段落/表格/图片/脚注/批注/修订/文本框、XLSX 各 sheet 行列与合并/公式/批注/隐藏内容/图表），`--json` 落盘供对账；零第三方依赖即可运行（docx 用标准库 zip+XML，pdf/xlsx 可选 `pypdf`/`openpyxl` 取精确值）
- `scripts/check_output.py`：校验产物命名、frontmatter 必填字段、双链可解析性、Markdown 表格列数、PDF 页覆盖缺口与重复、占位符残留、Word/Excel 页码引用；只报问题不改文件
- `assets/templates/`：frontmatter 样板、对齐结论复述模板、三种格式的不确定项清单表头

### Changed
- 新建技能模板从 `template/` 移至 `docs/skill-template/`：原路径命中 `gh skill publish` 的 `*/SKILL.md` 发现规则，因模板 `name: skill-name` 与目录名不一致导致整仓校验失败
- README 技能清单、安装示例与仓库结构树补充 doc-to-md
- `.claude-plugin/marketplace.json` 登记 doc-to-md，仓库版本升至 0.6.0

---

## [0.5.0] - 2026-12-17

### Added
- 新增 `release` GitHub Actions：推送 `v*` 标签且提交位于 `main` 时，自动校验版本号、分别打包全部技能，同时上传 Actions Artifacts 与 GitHub Release 附件
- `scripts/extract_changelog.py`：从 CHANGELOG 提取指定版本段落作为 Release Notes，缺失时使用兜底说明

### Changed
- README 版本管理补充「自动发布」流程说明
- `.claude-plugin/marketplace.json` 仓库版本升至 0.5.0

---

## [0.4.0] - 2026-12-17

### Added
- 新增技能 `project-archive-audit` v0.1.0：豆包项目归档梳理。按本地会话轨迹建立项目文件夹与主会话的映射，调用 `im_mget_conversation` 核对项目状态，交叉验证后对已归档文件夹追加 `[已归档]` 标注，只改名不改动内部文件；兼容识别旧版 `（已归档）` 标注但不自动迁移
- `scripts/scan_sessions.py`：只读扫描总目录与会话轨迹，输出主/次会话映射、空壳标记与同编号/近义目录关联；总目录通过 `--root` 传入（不写死盘符/目录），会话目录自动探测（`--sessions` / `DOUBAO_SESSIONS_DIR` 可覆盖），探测失败时提示向用户询问
- `scripts/apply_archive.py`：按决策文件幂等改名，支持 `--dry-run` 演练、`--report` 输出报告与改名后文件数校验；总目录取 `--root` 或决策文件 `root`，均缺失时报错提示，不使用默认目录
- `assets/templates/decisions-template.json`：决策文件模板

### Changed
- README 技能清单与 Claude Code 安装示例补充 project-archive-audit
- `.claude-plugin/marketplace.json` 登记 project-archive-audit，仓库版本升至 0.4.0

---

## [0.3.2] - 2026-12-15

### Added
- `de-ai-rewrite` 第 6 节新增 6.1 落盘规则：默认不写文件；仅在用户要求留档或材料需评审追溯时落盘
- 对照表命名去掉源文档版本号，改为 `<源文档名>-表述改造对照表-V1.0-YYMMDD.md`，源版本由头部 `target`/`base` 字段记录
- 明确对照表自走版本链、与源文档同目录、一份材料只留最新一版
- 明确对照表不重复存改后全文，正文由源文档新版本承载
- 第 9 节新增失败模式“顺手落盘”

### Changed
- `de-ai-rewrite` 版本升至 1.2.2，仓库版本升至 0.3.2

---

## [0.3.1] - 2026-12-14

### Removed
- 移除 `de-ai-rewrite/references/prompt-archive-V1.2.md`：内容已并入 SKILL.md，且保留旧编号（09 类）与 `[[examples]]` 双链，会与现行规则冲突

### Changed
- `de-ai-rewrite` 版本升至 1.2.1，仓库版本升至 0.3.1

---

## [0.3.0] - 2026-12-14

### Added
- 新增技能 `de-ai-rewrite` v1.2.0：去除文本 AI 味的改写规范，含执行顺序、硬边界、禁止项、正向要求、冲突处置、自检、输出格式与文体档位
- `references/examples.md`：按规则编号收录真实改写对照，含“过度改写”护栏条目
- `references/prompt-archive-V1.2.md`：原始提示词归档，便于追溯措辞
- `scripts/check_rewrite.py`：机械核对改动率、禁用词残留与连续等长句

### Changed
- README 技能清单、安装示例与目录树补充 de-ai-rewrite
- `.claude-plugin/marketplace.json` 登记 de-ai-rewrite，仓库版本升至 0.3.0

### Fixed
- 统一例子库编号：抽象判断无具体归为 06 类、过度改写归为 08 类，与规则表一致

---

## [0.2.0] - 2026-12-13

### Changed
- 仓库由单技能 `doc_governance` 升级为多技能合集 `brick-skills`，GitHub 仓库同步改名
- doc-governance 迁移至 `skills/doc-governance/`，仓库根目录只保留仓库级文件
- 打包脚本由 `dev/package_release.py` 重构为 `scripts/package_skill.py`，支持单技能与全量打包，版本号取自 SKILL.md
- CHANGELOG 改为仓库级记录，条目按技能标注

### Added
- `scripts/validate_skills.py`：技能结构、frontmatter、命名与 marketplace 一致性校验
- `scripts/skill_utils.py`：frontmatter 解析与技能定位的公共函数（零第三方依赖）
- `template/`：新建技能模板
- `.claude-plugin/marketplace.json`：Claude Code 插件市场清单
- `.github/workflows/validate.yml`：推送与 PR 自动校验
- `LICENSE`（MIT）
- doc-governance 的 `metadata.version` 与 `license` 字段

### Removed
- `dev/` 目录及旧打包脚本 `dev/package_release.py`

---

<!-- doc-governance 技能历史（单技能仓库时期） -->

## [0.1.6] - 2026-10-27

### Added
- 多格式归档新增"源文件即格式链起点"规则：当源文件格式恰好对应某个格式目录时（如 Word 源文件对应 `_docx/`），该格式版本链以源文件为起点，物理文件不复制、不建快捷方式，版本链完整性由版本日志承载
- 工作流程"格式转换与多格式归档"新增"登记源文件为格式链起点"步骤
- 明确格式目录最新版判定规则：源文件仍为最新时指向源文件，否则指向最新转换产物

---

## [0.1.5] - 2026-10-23

### Changed
- 明确多格式归档为**按需创建、不预建空目录**：格式子目录只在存在对应格式文件时才创建；单一格式文档不建子文件夹
- 工作流程"格式转换与多格式归档"同步更新按需创建规则

---

## [0.1.4] - 2026-10-23

### Changed
- 多格式归档的格式子目录命名从"列举固定几种"改为通用规则：`_` + 小写扩展名，任意格式均可覆盖
- 新增"常见格式子目录参考表"，覆盖文档/表格/演示/图片/音频/视频/其他七类格式标识与典型场景

---

## [0.1.3] - 2026-10-23

### Added
- 分类归档新增"多格式文件归档"规范：同一文档存在多种格式时（如 PDF 源文件 + 解析的 MD + 转出的 DOCX），为该文档建立独立子文件夹，内部按格式分子目录归档
- 新增工作流程"格式转换与多格式归档"，明确 `_source`（源文件）、`_md`、`_docx` 等格式子目录的命名与归位规则
- 明确多格式文件的命名一致性（相同编号/名称/版本号/日期戳，仅扩展名不同）与版本同步要求

---

## [0.1.2] - 2026-10-16

### Fixed
- 明确编号为"文件夹内独立编号"，修复文档归档到新文件夹时出现双重编号（如 `01_03_test.txt`）的问题
- 归档/移动文档时应按目标文件夹内顺序重新编号，并在版本日志"变更"维度记录更名信息

### Added
- validate_project.py 新增双重编号检测
- SKILL.md 新增"归档/移动文档"工作流程
- 版本日志模板补充更名记录示例

---

## [0.1.1] - 2026-10-12

### Fixed
- 移除 skill 对用户项目中 `00_项目版本管理.md` 和 `CHANGELOG.md` 的要求，这两个文件为 skill 项目自身工程文件，不属于用户使用范围

### Removed
- 规则7"项目自身版本与 CHANGELOG"从核心规范中移除
- `changelog-template.md` 模板从发布包中移除
- validate_project.py 不再检查 CHANGELOG.md 是否存在

---

## [0.1.0] - 2026-10-12

### Added
- 初始版本发布
- 文档编号排序规范（NN_ 前缀，行业规范文件例外）
- 文档版本号与日期戳规则（V主.次-YYMMDD）
- 变更留痕机制（禁止原地修改，版本日志含修改时间）
- 分类归档规则
- 根目录索引机制（00_索引.md）
- AGENTS.md 同步检查流程
- 项目级 SemVer 版本管理与 CHANGELOG
- 三个脚本工具：validate_project.py、generate_index.py、create_version.py
- 三个模板：版本日志、索引、CHANGELOG

---

<!-- 分类说明：
### Added     新增的功能或文档
### Changed   对已有功能或文档的变更
### Fixed     问题修复
### Removed   移除的功能或文档
-->
