---
name: skill-name
description: 一句话说明这个技能做什么，并写清什么时候该用它（触发关键词、输入类型、典型任务）。description 是唯一的路由依据，务必具体，不要写成功能介绍。
license: MIT
metadata:
  version: 0.1.0
---

# 技能名称

## 何时使用

- 场景一：……
- 场景二：……

不适用：……

## 工作流程

1. ……
2. ……

## 资源

- `scripts/`：可执行脚本，优先零第三方依赖
- `assets/`：模板、样例等静态资源

> 使用说明：把本目录复制到 `skills/<技能名>/`，目录名与 frontmatter 的 `name` 保持一致，
> 然后运行 `python scripts/validate_skills.py` 校验。
