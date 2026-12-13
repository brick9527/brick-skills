#!/usr/bin/env python3
"""技能仓库通用工具：定位技能、解析 SKILL.md frontmatter、读取版本号。

无第三方依赖，供 validate_skills.py 与 package_skill.py 复用。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / 'skills'

NAME_PATTERN = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
VERSION_PATTERN = re.compile(r'^\d+\.\d+\.\d+$')
BLOCK_MARKERS = {'|', '>', '|-', '>-', '|+', '>+'}


def find_skill_dirs() -> list[Path]:
    """返回 skills/ 下的所有技能目录，按名称排序。"""
    if not SKILLS_DIR.is_dir():
        return []
    return sorted(
        path for path in SKILLS_DIR.iterdir()
        if path.is_dir() and not path.name.startswith(('.', '_'))
    )


def split_frontmatter(text: str) -> tuple[list[str] | None, str]:
    """拆分 frontmatter 与正文；无 frontmatter 时返回 (None, 原文)。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        return None, text
    for index in range(1, len(lines)):
        if lines[index].strip() == '---':
            return lines[1:index], '\n'.join(lines[index + 1:])
    return None, text


def parse_frontmatter(text: str) -> dict | None:
    """解析 SKILL.md 的 frontmatter。

    只覆盖技能规范用到的 YAML 子集：顶层 key: value、一层嵌套（如 metadata）、
    引号字符串、| 与 > 块标量。刻意不依赖 PyYAML，保证在任意环境可直接运行。
    """
    lines, _ = split_frontmatter(text)
    if lines is None:
        return None

    data: dict = {}
    index = 0
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        if not stripped or stripped.startswith('#'):
            index += 1
            continue
        indent = len(raw) - len(raw.lstrip(' '))
        key, separator, value = stripped.partition(':')
        if not separator:
            index += 1
            continue

        key, value = key.strip(), value.strip()
        if indent > 0:
            # 顶部已经按嵌套处理，这里只防御性跳过
            index += 1
            continue

        if value in BLOCK_MARKERS:
            data[key], index = _read_block(lines, index + 1)
        elif value:
            data[key] = _parse_scalar(value)
            index += 1
        else:
            data[key], index = _read_nested(lines, index + 1)
    return data


def _read_nested(lines: list[str], start: int) -> tuple[dict, int]:
    """读取一层嵌套映射（缩进 > 0 的 key: value）。"""
    nested: dict = {}
    index = start
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        if not stripped or stripped.startswith('#'):
            index += 1
            continue
        if len(raw) - len(raw.lstrip(' ')) == 0:
            break

        key, separator, value = stripped.partition(':')
        if not separator:
            index += 1
            continue
        key, value = key.strip(), value.strip()
        if value in BLOCK_MARKERS:
            nested[key], index = _read_block(lines, index + 1)
        else:
            nested[key] = _parse_scalar(value) if value else ''
            index += 1
    return nested, index


def _read_block(lines: list[str], start: int) -> tuple[str, int]:
    """读取块标量内容，返回 (文本, 下一行索引)。"""
    collected: list[str] = []
    index = start
    while index < len(lines):
        raw = lines[index]
        if raw.strip() and not raw.startswith((' ', '\t')):
            break
        collected.append(raw.strip())
        index += 1
    while collected and not collected[-1]:
        collected.pop()
    return '\n'.join(collected), index


def _parse_scalar(value: str):
    """去引号并处理转义，其余按普通字符串返回。"""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        if value[0] == '"':
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return value[1:-1]
        return value[1:-1].replace("''", "'")
    return value


def get_version(skill_dir: Path) -> str:
    """读取技能版本号，来源为 frontmatter 的 metadata.version，缺省 0.0.0。"""
    skill_md = skill_dir / 'SKILL.md'
    if not skill_md.exists():
        return '0.0.0'
    meta = parse_frontmatter(skill_md.read_text(encoding='utf-8')) or {}
    metadata = meta.get('metadata')
    if isinstance(metadata, dict):
        version = str(metadata.get('version') or '').strip()
        if VERSION_PATTERN.match(version):
            return version
    return '0.0.0'
