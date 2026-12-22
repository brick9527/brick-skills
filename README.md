# brick-skills

> 我的 Agent Skills 合集：每个技能一个自包含目录，按 [Agent Skills 规范](https://github.com/anthropics/skills) 组织，可直接用于 Claude Code、豆包办公等支持 SKILL.md 的客户端。

## 技能清单

| 技能 | 说明 | 版本 |
|------|------|------|
| [doc-governance](skills/doc-governance) | 项目文档全生命周期治理：编号排序、版本留痕、多格式归档、根目录索引、AGENTS.md 同步检查 | 0.1.6 |
| [de-ai-rewrite](skills/de-ai-rewrite) | 去除文本 AI 味：只改说法不改事实，删套话、补细节，按三列对照输出；含例子库与机械核对脚本 | 1.2.2 |
| [project-archive-audit](skills/project-archive-audit) | 豆包项目归档梳理：按会话与项目状态核对归档，给已归档文件夹追加 `[已归档]` 标注；只改名不动内部文件 | 0.1.0 |
| [doc-to-md](skills/doc-to-md) | PDF / Word / Excel 原文转录为 Obsidian Markdown：PDF 多进程抽底稿（带 CPU/内存安全上限）+ 多章节并行归并加速，只转录不改写、定位口径分格式、不确定项单独成清单；含源文件画像与产物校验脚本 | 0.4.0 |

## 快速开始

### 方式一：Claude Code 插件

```text
/plugin marketplace add brick9527/brick-skills
/plugin install doc-governance@brick-skills
/plugin install de-ai-rewrite@brick-skills
/plugin install project-archive-audit@brick-skills
/plugin install doc-to-md@brick-skills
```

### 方式二：复制目录安装

技能之间互不依赖，复制需要的单个技能目录即可。常见客户端技能目录：

| 客户端 | 技能目录 |
|--------|----------|
| 豆包办公（Windows） | `%LOCALAPPDATA%\Doubao\User Data\Default\.doubao\agent_mode\workspace\.user_skills\` |
| Claude Code | `~/.claude/skills/` |
| 其他支持 Agent Skills 的客户端 | 按客户端文档指定的 skills 目录 |

```powershell
# 例：安装 doc-governance 到豆包办公
Copy-Item -Recurse skills\doc-governance "$env:LOCALAPPDATA\Doubao\User Data\Default\.doubao\agent_mode\workspace\.user_skills\"
```

### 方式三：打包分发

```bash
python scripts/package_skill.py doc-governance   # 单个技能
python scripts/package_skill.py --all            # 全部技能
```

压缩包输出到 `output/<技能名>-v<版本号>.zip`，解压后可直接放入客户端技能目录。

## 仓库结构

```
brick-skills/
├── skills/                     # 技能集合，一个目录一个技能
│   ├── doc-governance/         # 技能目录名 = frontmatter name
│   │   ├── SKILL.md            # 技能入口：何时用 + 怎么做
│   │   ├── scripts/            # 运行时脚本
│   │   └── assets/             # 模板等静态资源
│   ├── de-ai-rewrite/
│   │   ├── SKILL.md
│   │   ├── references/         # 例子库、原始提示词归档
│   │   └── scripts/
│   ├── project-archive-audit/
│   │   ├── SKILL.md            # 归档判定规则与执行流程
│   │   ├── scripts/            # 会话扫描、幂等改名与报告脚本
│   │   └── assets/             # 决策文件模板
│   └── doc-to-md/
│       ├── SKILL.md            # 转录流程与各格式硬规则对照
│       ├── references/         # PDF / Word / Excel 三份四段式转录模板
│       ├── scripts/            # 源文件画像、PDF 快速抽底稿、产物校验
│       └── assets/             # frontmatter、对齐结论、不确定项清单模板
├── scripts/                    # 仓库级工具（不随技能分发）
│   ├── validate_skills.py      # 结构、frontmatter、marketplace 一致性校验
│   ├── package_skill.py        # 打包技能
│   └── skill_utils.py          # 公共解析函数
├── docs/                       # 仓库自身文档
│   ├── 00_项目版本管理.md
│   └── skill-template/         # 新建技能模板（放 docs 下，避免被当作技能扫描）
├── .claude-plugin/
│   └── marketplace.json        # Claude Code 插件市场清单
├── .github/workflows/          # 推送与 PR 自动校验
├── CHANGELOG.md
└── LICENSE
```

`skills/` 只放一层技能目录，不再按主题分组：技能数量增长后依然能靠 `name` 和 `description` 直接检索，避免多一层无意义的分类。

## 新增技能

1. 复制 `docs/skill-template/` 为 `skills/<技能名>/`，目录名用小写 kebab-case。
2. 填写 `SKILL.md` 的 frontmatter：`name` 必须与目录名一致，`description` 写清触发场景。
3. 脚本放 `scripts/`，模板放 `assets/`，在 `SKILL.md` 中用相对路径引用。
4. 运行校验：

```bash
python scripts/validate_skills.py
```

5. 同步更新三处：本文件「技能清单」、`.claude-plugin/marketplace.json`、`CHANGELOG.md`。
6. 提交后按仓库版本打 tag（`vX.Y.Z`）。

## 编写约定

- **description 决定路由**：写「做什么 + 什么时候用」，带上用户可能说出的关键词；不要写成功能介绍。
- **SKILL.md 只保主干**：核心流程写在主文件，长资料拆到 `references/`，并在主文件说明何时读取。
- **脚本零依赖优先**：必须依赖第三方库时，在 `SKILL.md` 写清安装命令。
- **技能自包含**：不跨技能引用文件，复制单个目录即可独立工作。
- **一个技能一件事**：职责过宽时拆成多个技能，让路由更准。

## 版本管理

- 仓库整体遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)，发布打 tag `vX.Y.Z`。
- 单个技能版本写在 `SKILL.md` 的 `metadata.version`，并同步到 README 技能清单。
- 所有变更记录在 [CHANGELOG.md](CHANGELOG.md)，条目按技能标注。

### 自动发布

推送 `vX.Y.Z` 标签后会触发 [`.github/workflows/release.yml`](.github/workflows/release.yml)：

1. 校验技能结构与 Python 脚本编译；
2. 确认标签指向 `main` 上的提交，且 `.claude-plugin/marketplace.json` 的仓库版本号与标签一致；
3. 用 `scripts/package_skill.py --all` 分别打包全部技能 zip；
4. 同时上传为 Actions Artifacts 和 GitHub Release 附件；
5. Release Notes 由 `scripts/extract_changelog.py` 从 CHANGELOG 对应版本段落提取。

标签推送前需先把版本号、CHANGELOG、README 与 marketplace 清单更新到对应版本。

## License

[MIT](LICENSE)
