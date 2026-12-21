#!/usr/bin/env python3
"""校验转录产物（Markdown）是否合规。只报问题，不改文件。

用法:
    python check_output.py --out <输出目录> --format pdf --total-pages 214 \
        [--attachments <附件目录>] [--version V1.0] [--date 261221] \
        [--name-pattern "<正则>"] [--json 报告.json]

校验项:
    1. 文件命名：<材料名>-<章节>-<版本号>-<YYMMDD>.md（Excel 可省章节段）
    2. YAML frontmatter 必填字段（按格式区分）
    3. [[双链]] 是否可解析（同目录 .md 或附件目录内文件）
    4. Markdown 表格列数是否一致（跳过代码块，识别转义竖线）
    5. PDF 页覆盖：page_range 相对总页数的缺口与重复
    6. 占位符残留：{{...}}、TODO、<材料名> 等，以及 pdf_extract.py 底稿注释标记
    7. 页码引用：Word / Excel 产物中出现 P<数字> 或"第 N 页"需人工确认

退出码: 0 无错误（可能有警告），1 存在错误，2 参数或路径错误。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

BASE_FIELDS = ['title', 'doc_type', 'version', 'date', 'source', 'tags', 'related']
FORMAT_FIELDS = {'pdf': ['page_range'], 'docx': ['section_range'], 'xlsx': ['source_sheets']}

WIKILINK = re.compile(r'!?\[\[([^\]\|#]+)(?:#[^\]\|]*)?(?:\|[^\]]*)?\]\]')
PLACEHOLDER = re.compile(r'\{\{[^}\n]{1,60}\}\}|\bTODO\b|<材料名>|<章节>|<版本号>|<YYMMDD>')
DRAFT_MARKER = re.compile(r'<!--\s*(?:page\s+\d+|table\s+p\d+|底稿由)')
PAGE_RANGE = re.compile(r'P?(\d{1,5})\s*(?:[–—\-~至]\s*P?(\d{1,5}))?')
PAGE_REF = re.compile(r'(?<![\w])P\d{1,4}(?![\w])|第\s*\d{1,4}\s*页')
SEPARATOR = re.compile(r'^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$')


class Report:
    def __init__(self) -> None:
        self.items: list[dict] = []

    def add(self, severity: str, path: Path, line: int | None, code: str, message: str) -> None:
        self.items.append({'severity': severity, 'file': path.name, 'line': line,
                           'code': code, 'message': message})

    @property
    def errors(self) -> list[dict]:
        return [item for item in self.items if item['severity'] == 'error']

    @property
    def warnings(self) -> list[dict]:
        return [item for item in self.items if item['severity'] == 'warn']


def parse_frontmatter(lines: list[str]) -> tuple[dict[str, str] | None, int]:
    """返回 (字段字典, frontmatter 结束行号)。缺失时返回 (None, 0)。"""
    if not lines or lines[0].strip() != '---':
        return None, 0
    fields: dict[str, str] = {}
    for index in range(1, len(lines)):
        line = lines[index]
        if line.strip() == '---':
            return fields, index + 1
        match = re.match(r'^([A-Za-z_][\w\-]*)\s*:\s*(.*)$', line)
        if match:
            fields[match.group(1)] = match.group(2).strip().strip('"\'')
    return None, 0


def count_columns(line: str) -> int:
    stripped = line.strip()
    if stripped.startswith('|'):
        stripped = stripped[1:]
    if stripped.endswith('|') and not stripped.endswith('\\|'):
        stripped = stripped[:-1]
    cells = re.split(r'(?<!\\)\|', stripped)
    return len(cells)


def check_tables(lines: list[str], path: Path, report: Report) -> None:
    in_fence = False
    index = 0
    while index < len(lines) - 1:
        line = lines[index]
        if line.strip().startswith('```'):
            in_fence = not in_fence
            index += 1
            continue
        following = lines[index + 1]
        if not in_fence and '|' in line and '|' in following and SEPARATOR.match(following):
            header_cols = count_columns(line)
            row = index + 2
            while row < len(lines) and lines[row].strip() and '|' in lines[row]:
                cells = count_columns(lines[row])
                if cells != header_cols:
                    report.add('error', path, row + 1, 'table-columns',
                               f'表格列数不一致：表头 {header_cols} 列，本行 {cells} 列')
                row += 1
            index = row
            continue
        index += 1


def check_links(lines: list[str], path: Path, out_dir: Path, attachments: Path | None,
                report: Report) -> None:
    in_fence = False
    for number, line in enumerate(lines, start=1):
        if line.strip().startswith('```'):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        for match in WIKILINK.finditer(line):
            target = match.group(1).strip()
            if not target:
                continue
            candidates = [out_dir / target, out_dir / f'{target}.md']
            if attachments:
                candidates.append(attachments / target)
            if not any(candidate.exists() for candidate in candidates):
                report.add('error', path, number, 'broken-link',
                           f'双链无法解析：[[{target}]]（同目录与附件目录均未找到）')


def parse_pages(value: str) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for match in PAGE_RANGE.finditer(value):
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else start
        if end < start:
            start, end = end, start
        ranges.append((start, end))
    return ranges


def check_file(path: Path, out_dir: Path, attachments: Path | None, fmt: str,
               args: argparse.Namespace, report: Report,
               coverage: dict[int, list[str]], declared: list[str]) -> None:
    text = path.read_text(encoding='utf-8', errors='replace')
    lines = text.splitlines()

    # 1. 命名
    if not re.match(r'^.+-\d{6}\.md$', path.name):
        report.add('warn', path, None, 'naming',
                   '文件名不符合 <材料名>-<章节>-<版本号>-<YYMMDD>.md')
    if args.version and args.version not in path.name:
        report.add('warn', path, None, 'naming-version', f'文件名缺少版本号 {args.version}')
    if args.date and not path.stem.endswith(args.date):
        report.add('warn', path, None, 'naming-date', f'文件名日期不是 {args.date}')

    # 2. frontmatter
    fields, fm_end = parse_frontmatter(lines)
    if fields is None:
        report.add('error', path, 1, 'frontmatter', '缺少 YAML frontmatter（文件须以 --- 开头）')
    else:
        required = BASE_FIELDS + FORMAT_FIELDS.get(fmt, [])
        missing = [name for name in required if not fields.get(name)]
        if missing:
            report.add('error', path, 1, 'frontmatter-fields',
                       f'frontmatter 缺字段：{"、".join(missing)}')
        if fmt == 'xlsx' and fields.get('page_range'):
            report.add('error', path, 1, 'fabricated-pages', 'Excel 转录稿不应出现 page_range')
        if fmt == 'docx' and fields.get('page_range'):
            report.add('error', path, 1, 'fabricated-pages',
                       'Word 无稳定页码，不得写 page_range')
        if fmt == 'pdf' and fields.get('page_range'):
            declared.append(fields['page_range'])
            for start, end in parse_pages(fields['page_range']):
                for page in range(start, end + 1):
                    coverage.setdefault(page, []).append(path.name)
        if args.version and fields.get('version') and fields['version'] != args.version:
            report.add('warn', path, 1, 'version-mismatch',
                       f'frontmatter version={fields["version"]} 与期望 {args.version} 不一致')

    # 3. 双链
    check_links(lines, path, out_dir, attachments, report)

    # 4. 表格
    check_tables(lines, path, report)

    # 6. 占位符
    for number, line in enumerate(lines, start=1):
        for match in PLACEHOLDER.finditer(line):
            report.add('error', path, number, 'placeholder',
                       f'占位符未替换：{match.group(0)}')

    # 6b. pdf_extract.py 底稿注释标记残留（<!-- page N --> / <!-- table pN ... -->）
    for number, line in enumerate(lines, start=1):
        for match in DRAFT_MARKER.finditer(line):
            report.add('error', path, number, 'draft-marker',
                       f'底稿注释标记未清理：{match.group(0)}')

    # 7. 页码引用（Word / Excel）；frontmatter 的 page_range 由第 2 项单独判定
    if fmt in ('docx', 'xlsx'):
        for number, line in enumerate(lines, start=1):
            if fm_end and number <= fm_end:
                continue
            for match in PAGE_REF.finditer(line):
                report.add('warn', path, number, 'page-ref',
                           f'出现页码引用「{match.group(0)}」：确认是原文自带，否则删除')

    if len(text.strip()) < 200:
        report.add('warn', path, None, 'too-short', '文件内容过短，确认是否遗漏正文')


def main() -> int:
    parser = argparse.ArgumentParser(description='校验转录产物 Markdown 是否合规')
    parser.add_argument('--out', required=True, help='Markdown 输出目录')
    parser.add_argument('--format', default='generic', choices=['pdf', 'docx', 'xlsx', 'generic'],
                        help='源格式，决定额外必填字段与页码规则')
    parser.add_argument('--total-pages', type=int, help='源 PDF 总页数（取自 source_profile.py）')
    parser.add_argument('--attachments', help='附件目录，用于解析图片双链')
    parser.add_argument('--version', help='期望版本号，如 V1.0')
    parser.add_argument('--date', help='期望日期戳，如 261221（YYMMDD）')
    parser.add_argument('--json', dest='json_path', help='把问题清单写成 JSON')
    args = parser.parse_args()

    out_dir = Path(args.out).expanduser()
    if not out_dir.is_dir():
        print(f'输出目录不存在: {out_dir}')
        return 2
    attachments = Path(args.attachments).expanduser() if args.attachments else None

    files = sorted(out_dir.glob('*.md'))
    if not files:
        print(f'目录下没有 .md 文件: {out_dir}')
        return 2

    report = Report()
    coverage: dict[int, list[str]] = {}
    declared: list[str] = []

    for path in files:
        check_file(path, out_dir, attachments, args.format, args, report, coverage, declared)

    # 5. 页覆盖
    if args.format == 'pdf' and args.total_pages:
        missing = [page for page in range(1, args.total_pages + 1) if page not in coverage]
        duplicated = {page: names for page, names in coverage.items() if len(names) > 1}
        if missing:
            preview = '、'.join(f'P{page}' for page in missing[:20])
            more = '' if len(missing) <= 20 else f' 等 {len(missing)} 页'
            report.add('error', out_dir / 'page_range', None, 'page-gap',
                       f'页覆盖有缺口：{preview}{more}')
        if duplicated:
            samples = '；'.join(f'P{page}（{len(duplicated[page])} 处）'
                                for page in sorted(duplicated)[:10])
            report.add('warn', out_dir / 'page_range', None, 'page-overlap',
                       f'页范围重复覆盖：{samples}')
        if not declared:
            report.add('warn', out_dir / 'page_range', None, 'page-none',
                       '没有任何文件声明 page_range，无法核对页覆盖')
    elif args.format == 'pdf':
        report.add('warn', out_dir / 'page_range', None, 'page-unknown',
                   '未传 --total-pages，跳过页覆盖核对')

    # 输出
    print(f'检查 {len(files)} 个文件: {out_dir}')
    for item in report.items:
        location = f'{item["file"]}:{item["line"]}' if item['line'] else item['file']
        tag = '错误' if item['severity'] == 'error' else '警告'
        print(f'  [{tag}] {location}  {item["message"]}')

    print('\n' + '-' * 48)
    print(f'结果: {len(report.errors)} 个错误, {len(report.warnings)} 个警告')
    if not report.items:
        print('未发现问题')

    if args.json_path:
        target = Path(args.json_path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({'out': str(out_dir), 'format': args.format,
                                      'files': [path.name for path in files],
                                      'issues': report.items},
                                     ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'报告已写入: {target}')

    return 1 if report.errors else 0


if __name__ == '__main__':
    sys.exit(main())