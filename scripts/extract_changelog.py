#!/usr/bin/env python3
"""从 CHANGELOG.md 提取指定版本的条目正文，供 GitHub Release Notes 使用。

用法:
    python scripts/extract_changelog.py v0.4.0 --output release-notes.md
    python scripts/extract_changelog.py 0.4.0 --changelog CHANGELOG.md

找不到对应版本段落时不报错退出，而是写入兜底说明，避免因文档缺段阻断发布。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HEADER_PATTERN = re.compile(r"^##\s+\[?([^\]\s]+)\]?")


def extract_section(changelog_text: str, version: str) -> str | None:
    """返回指定版本标题下、下一个二级标题之前的正文；找不到返回 None。"""
    target = version.strip().lstrip("v")
    collecting = False
    collected: list[str] = []

    for line in changelog_text.splitlines():
        match = HEADER_PATTERN.match(line)
        if match:
            if collecting:
                break
            if match.group(1) == target:
                collecting = True
                continue
        if collecting:
            collected.append(line)

    if not collecting:
        return None

    body = "\n".join(collected).strip()
    # 去掉段落末尾的分隔线，避免 Release Notes 尾部留一条孤立横线
    lines = body.splitlines()
    while lines and lines[-1].strip() in ("---", "***", "___", ""):
        lines.pop()
    body = "\n".join(lines).strip()
    return body or None


def main() -> int:
    parser = argparse.ArgumentParser(description="提取 CHANGELOG 指定版本段落")
    parser.add_argument("version", help="版本号，可带或不带前导 v，例如 v0.4.0 / 0.4.0")
    parser.add_argument("--changelog", default="CHANGELOG.md", help="CHANGELOG 路径")
    parser.add_argument("--output", default="release-notes.md", help="输出 Markdown 文件路径")
    args = parser.parse_args()

    changelog_path = Path(args.changelog)
    if changelog_path.is_file():
        text = changelog_path.read_text(encoding="utf-8")
    else:
        print(f"警告: 未找到 {args.changelog}", file=sys.stderr)
        text = ""

    body = extract_section(text, args.version)
    if body is None:
        print(
            f"警告: CHANGELOG 中未找到 {args.version} 段落，使用兜底 Release Notes",
            file=sys.stderr,
        )
        body = (
            f"发布 {args.version}。\n\n"
            "各技能独立 zip 包见下方 Assets，变更详情可参考仓库 CHANGELOG.md。"
        )

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(body + "\n", encoding="utf-8")
    print(f"已写入 {output_path}（{len(body)} 字符）")
    return 0


if __name__ == "__main__":
    sys.exit(main())