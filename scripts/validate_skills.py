#!/usr/bin/env python3
"""校验 skills/ 下的技能包是否符合 Agent Skills 规范与本仓库约定。

用法:
    python scripts/validate_skills.py

校验项:
    1. 技能目录包含 SKILL.md
    2. SKILL.md 以 YAML frontmatter 开头，含 name 与 description
    3. name 与目录同名，且为小写 kebab-case（不超过 64 字符）
    4. description 非空且不超过 1024 字符
    5. metadata.version（可选）符合 SemVer
    6. SKILL.md 引用的 scripts/、assets/ 相对路径真实存在（警告级）
    7. .claude-plugin/marketplace.json 覆盖全部技能且路径有效

退出码: 0 通过，1 存在错误。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from skill_utils import (
    NAME_PATTERN,
    REPO_ROOT,
    SKILLS_DIR,
    VERSION_PATTERN,
    find_skill_dirs,
    parse_frontmatter,
)

DESCRIPTION_LIMIT = 1024
NAME_LIMIT = 64
REFERENCE_PATTERN = re.compile(r'(?<![\w/-])((?:scripts|assets)/[\w./\-]+)')
MARKETPLACE_PATH = REPO_ROOT / '.claude-plugin' / 'marketplace.json'


def validate_skill(skill_dir: Path) -> tuple[list[str], list[str], dict]:
    """返回 (错误列表, 警告列表, 技能元信息)。"""
    errors: list[str] = []
    warnings: list[str] = []
    info: dict = {'name': skill_dir.name, 'version': '0.0.0'}

    skill_md = skill_dir / 'SKILL.md'
    if not skill_md.exists():
        return [f'{skill_dir.name}: 缺少 SKILL.md'], warnings, info

    text = skill_md.read_text(encoding='utf-8')
    meta = parse_frontmatter(text)
    if meta is None:
        return [f'{skill_dir.name}: SKILL.md 缺少 YAML frontmatter（文件须以 --- 开头）'], warnings, info

    name = str(meta.get('name') or '').strip()
    description = str(meta.get('description') or '').strip()

    if not name:
        errors.append(f'{skill_dir.name}: frontmatter 缺少 name')
    elif not NAME_PATTERN.match(name):
        errors.append(f'{skill_dir.name}: name "{name}" 不是合法的小写 kebab-case')
    elif name != skill_dir.name:
        errors.append(f'{skill_dir.name}: name "{name}" 与目录名不一致')
    elif len(name) > NAME_LIMIT:
        errors.append(f'{skill_dir.name}: name 超过 {NAME_LIMIT} 字符')

    if not description:
        errors.append(f'{skill_dir.name}: frontmatter 缺少 description')
    elif len(description) > DESCRIPTION_LIMIT:
        errors.append(
            f'{skill_dir.name}: description 长度 {len(description)} 超过 {DESCRIPTION_LIMIT} 字符'
        )

    metadata = meta.get('metadata')
    if isinstance(metadata, dict):
        version = str(metadata.get('version') or '').strip()
        if version:
            if VERSION_PATTERN.match(version):
                info['version'] = version
            else:
                errors.append(f'{skill_dir.name}: metadata.version "{version}" 不是 SemVer')

    info['description'] = description

    for reference in sorted(set(REFERENCE_PATTERN.findall(text))):
        target = reference.rstrip('.,;:)')
        if not (skill_dir / target).exists():
            warnings.append(f'{skill_dir.name}: 引用的路径不存在 -> {target}')

    return errors, warnings, info


def validate_marketplace(skill_names: list[str]) -> list[str]:
    """校验插件市场清单是否覆盖全部技能。"""
    if not MARKETPLACE_PATH.exists():
        return ['.claude-plugin/marketplace.json 不存在']

    try:
        data = json.loads(MARKETPLACE_PATH.read_text(encoding='utf-8'))
    except json.JSONDecodeError as exc:
        return [f'.claude-plugin/marketplace.json 不是合法 JSON: {exc}']

    errors: list[str] = []
    listed: set[str] = set()
    seen_plugins: set[str] = set()

    for plugin in data.get('plugins', []):
        plugin_name = plugin.get('name', '')
        if plugin_name in seen_plugins:
            errors.append(f'marketplace.json: 插件名 "{plugin_name}" 重复')
        seen_plugins.add(plugin_name)
        for entry in plugin.get('skills', []):
            target = (REPO_ROOT / entry).resolve()
            if not target.is_dir():
                errors.append(f'marketplace.json: 技能路径不存在 -> {entry}')
                continue
            listed.add(target.name)

    for missing in sorted(set(skill_names) - listed):
        errors.append(f'marketplace.json: 技能 "{missing}" 未登记')
    for extra in sorted(listed - set(skill_names)):
        errors.append(f'marketplace.json: 登记的 "{extra}" 在 skills/ 下不存在')

    return errors


def main() -> int:
    skill_dirs = find_skill_dirs()
    if not skill_dirs:
        print(f'未在 {SKILLS_DIR} 下找到任何技能目录')
        return 1

    print(f'检查 {len(skill_dirs)} 个技能 ...\n')

    all_errors: list[str] = []
    all_warnings: list[str] = []

    for skill_dir in skill_dirs:
        errors, warnings, info = validate_skill(skill_dir)
        status = 'FAIL' if errors else 'PASS'
        version = f" v{info['version']}" if info['version'] != '0.0.0' else ''
        print(f'[{status}] {skill_dir.name}{version}')
        for error in errors:
            print(f'       x {error}')
        for warning in warnings:
            print(f'       ! {warning}')
        all_errors.extend(errors)
        all_warnings.extend(warnings)

    marketplace_errors = validate_marketplace([path.name for path in skill_dirs])
    all_errors.extend(marketplace_errors)

    print('\n' + '-' * 48)
    if marketplace_errors:
        for error in marketplace_errors:
            print(f'       x {error}')
    print(f'结果: {len(skill_dirs)} 个技能, {len(all_errors)} 个错误, {len(all_warnings)} 个警告')

    if all_errors:
        return 1
    print('全部检查通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
