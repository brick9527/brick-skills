#!/usr/bin/env python3
"""把单个技能（或全部技能）打包为可分发 zip。

用法:
    python scripts/package_skill.py doc-governance
    python scripts/package_skill.py --all

输出:
    output/<技能名>-v<版本号>.zip
    压缩包内以技能目录名作为根目录，解压后可直接放入客户端技能目录。

版本号取自 SKILL.md 的 metadata.version。发布前建议先运行 validate_skills.py。
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

from skill_utils import REPO_ROOT, SKILLS_DIR, find_skill_dirs, get_version

OUTPUT_DIR = REPO_ROOT / 'output'
EXCLUDE_DIRS = {'__pycache__', '.pytest_cache', '.mypy_cache', 'node_modules', '.venv'}
EXCLUDE_NAMES = {'.DS_Store', 'Thumbs.db'}
EXCLUDE_SUFFIXES = {'.pyc', '.pyo', '.pyd'}
EXCLUDE_EXTENSIONS = {'.zip'}


def should_exclude(path: Path) -> bool:
    if any(part in EXCLUDE_DIRS for part in path.parts):
        return True
    if path.name in EXCLUDE_NAMES:
        return True
    if path.suffix.lower() in EXCLUDE_SUFFIXES | EXCLUDE_EXTENSIONS:
        return True
    return False


def collect_files(skill_dir: Path) -> list[Path]:
    return [
        path for path in sorted(skill_dir.rglob('*'))
        if path.is_file() and not should_exclude(path.relative_to(skill_dir))
    ]


def package(skill_dir: Path) -> Path:
    version = get_version(skill_dir)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = OUTPUT_DIR / f'{skill_dir.name}-v{version}.zip'
    files = collect_files(skill_dir)

    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for file_path in files:
            archive.write(file_path, Path(skill_dir.name) / file_path.relative_to(skill_dir))

    print(f'  + {zip_path.name}  ({len(files)} 个文件, {zip_path.stat().st_size / 1024:.1f} KB)')
    return zip_path


def main() -> int:
    parser = argparse.ArgumentParser(description='打包技能为 zip')
    parser.add_argument('skill', nargs='?', help='技能目录名，例如 doc-governance')
    parser.add_argument('--all', action='store_true', help='打包 skills/ 下全部技能')
    args = parser.parse_args()

    if not args.all and not args.skill:
        parser.print_help()
        return 1

    if args.all:
        targets = find_skill_dirs()
    else:
        target = SKILLS_DIR / args.skill
        if not target.is_dir():
            print(f'技能不存在: {target}')
            return 1
        targets = [target]

    if not targets:
        print(f'未在 {SKILLS_DIR} 下找到任何技能')
        return 1

    print(f'打包 {len(targets)} 个技能 -> {OUTPUT_DIR}')
    for skill_dir in targets:
        package(skill_dir)
    print('完成')
    return 0


if __name__ == '__main__':
    sys.exit(main())
