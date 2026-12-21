# frontmatter 样板

三种格式的共同字段相同，差异只在定位字段。`source` 写源文件的相对路径或文件名（便于换机器后仍能追溯），不要写绝对路径。

## 共同字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `title` | 是 | 本篇标题，取章节标题或"材料名 + sheet 名"，不要自拟概括 |
| `doc_type` | 是 | 固定写 `原文转录`；不要写"笔记""总结" |
| `version` | 是 | 本批转录版本，与文件名里的版本号一致 |
| `date` | 是 | 转录日期 `YYYY-MM-DD` |
| `source` | 是 | 源文件名或相对路径 |
| `tags` | 是 | 至少含 `原文转录` 与材料主题标签 |
| `related` | 是 | 相关笔记的双链数组；无则写 `[]` |
| 定位字段 | 是 | PDF `page_range`；Word `section_range`；Excel `source_sheets` |

## PDF

```yaml
---
title: "3.4 投资估算"
doc_type: 原文转录
version: "V1.0"
date: 2026-12-21
source: 方案-最终版.pdf
page_range: "P96–P118"
tags:
  - 原文转录
  - 方案
related: ["[[方案-第2章-V1.0-261221]]"]
---
```

- `page_range` 只写 PDF 物理页，格式 `P96–P118` 或 `P96`；不写书内页、不做双标注。
- 全书目录页与封面页也要分配进某个文件的 `page_range`，避免页覆盖出现缺口。

## Word

```yaml
---
title: "3.2 建设内容"
doc_type: 原文转录
version: "V1.0"
date: 2026-12-21
source: 方案-V2.docx
section_range: "3.2–3.2.4"
tags:
  - 原文转录
  - 方案
related: ["[[方案-第3章-V1.0-261221]]"]
---
```

- `section_range` 写章节号区间；整篇一个文件时写 `全文`。
- **不要**为了"看起来完整"而加 `page_range`：DOCX 页码不稳定，写了就是编造。

## Excel

```yaml
---
title: "投资明细"
doc_type: 原文转录
version: "V1.0"
date: 2026-12-21
source: 投资明细.xlsx
source_sheets: ["投资明细", "汇总 (隐藏)"]
tags:
  - 原文转录
  - 投资明细
related: ["[[投资明细-不确定项清单-V1.0-261221]]"]
---
```

- `source_sheets` 列全本篇覆盖的 sheet，名称与源文件完全一致（含空格、括号）；隐藏 sheet 在名称后注明"（隐藏）"。
- 不要加 `page_range`：Excel 无页概念。

## 文件名与 frontmatter 的对应

- 文件名：`<材料名>-<章节>-<版本号>-<YYMMDD>.md`；Excel 无章节时省去章节段。
- `version` 与文件名中的版本号必须一致；`date` 与文件名中的日期必须是同一天。
- 用 `python scripts/source_profile.py` 与 `python scripts/check_output.py` 校验，不靠肉眼比对。