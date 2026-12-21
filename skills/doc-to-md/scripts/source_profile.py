#!/usr/bin/env python3
"""统计源文件画像，供转录前对齐与转录后对账。

用法:
    python source_profile.py <源文件> [--json 输出路径]

支持 .pdf / .docx / .xlsx。

依赖策略（零依赖优先）:
    - .docx：标准库 zip + XML 解析，无需任何第三方库。
    - .xlsx：装了 openpyxl 取完整结构；未装时回退标准库解析，合并/公式/批注
      等项目仍可统计，个别项标记为近似。
    - .pdf ：优先 PyMuPDF（推荐，`pip install pymupdf`，快速且精确）；未装时回退
      pypdf；两者都未装时从原始字节估算页数并提示安装。

输出：人读摘要 + （可选）JSON 画像，供 check_output.py --profile 使用。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
A = 'http://schemas.openxmlformats.org/drawingml/2006/main'
S = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'

HEADING_STYLE = re.compile(r'^(?:heading|标题|Heading)\s*([1-6])$', re.IGNORECASE)


# --------------------------------------------------------------------------- #
# PDF
# --------------------------------------------------------------------------- #
def profile_pdf(path: Path, info: dict, warnings: list[str]) -> None:
    section = {'pages': None, 'pages_approx': False, 'encrypted': None,
               'scanned_suspect': None, 'sample_text_chars': None, 'toc': []}

    # 优先 PyMuPDF（速度快、页数与目录精确；2.x 关闭 ML 版面分析以保持毫秒级）
    try:
        import pymupdf  # type: ignore
    except ImportError:
        pymupdf = None
    if pymupdf is not None:
        if hasattr(pymupdf, '_layout_enabled'):
            try:
                pymupdf._layout_enabled = False
            except Exception:  # noqa: BLE001
                pass
        info['engine'] = 'pymupdf'
        try:
            doc = pymupdf.open(str(path))
            section['encrypted'] = bool(getattr(doc, 'needs_pass', False))
            if section['encrypted']:
                warnings.append('PDF 已加密，可能无法抽取文本；先与用户确认是否解密后再转录。')
            section['pages'] = doc.page_count
            try:
                toc = []
                for item in (doc.get_toc(simple=False) or []):
                    if len(toc) >= 60:
                        break
                    try:
                        level, title, page = int(item[0]), str(item[1])[:80], int(item[2])
                    except Exception:  # noqa: BLE001
                        continue
                    toc.append({'level': level, 'title': title, 'page': page if page >= 1 else None})
                section['toc'] = toc
            except Exception as exc:  # noqa: BLE001
                warnings.append(f'目录读取失败：{exc}')
            chars = 0
            for index in range(min(5, doc.page_count)):
                try:
                    chars += len(doc[index].get_text().strip())
                except Exception:  # noqa: BLE001
                    pass
            section['sample_text_chars'] = chars
            section['scanned_suspect'] = chars < 50
            if section['scanned_suspect']:
                warnings.append('前 5 页文本层几乎为空，疑似扫描件：先 OCR 出文本层，再回来转录。')
            doc.close()
        except Exception as exc:  # noqa: BLE001
            warnings.append(f'PyMuPDF 读取失败：{exc}')
        info['pdf'] = section
        return

    data = path.read_bytes()
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        counts = [int(m) for m in re.findall(rb'/Type\s*/Pages[^>]*?/Count\s+(\d+)', data)]
        counts += [int(m) for m in re.findall(rb'/Count\s+(\d+)', data)]
        if counts:
            section['pages'] = max(counts)
            section['pages_approx'] = True
            warnings.append('未安装 pypdf：页数为近似值，建议 `pip install pypdf` 后重跑。')
        else:
            warnings.append('未安装 pypdf 且无法估算页数，请 `pip install pypdf` 后重跑。')
        info['pdf'] = section
        info['engine'] = 'stdlib-approx'
        return

    info['engine'] = 'pypdf'
    try:
        reader = PdfReader(str(path))
        section['encrypted'] = bool(reader.is_encrypted)
        if section['encrypted']:
            warnings.append('PDF 已加密，可能无法抽取文本；先与用户确认是否解密后再转录。')
        section['pages'] = len(reader.pages)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f'pypdf 读取失败：{exc}')
        info['pdf'] = section
        return

    # 目录 / 书签（取前 60 条，够粗看结构）
    try:
        toc: list[dict] = []

        def walk(items, depth: int = 0) -> None:
            for item in items:
                if isinstance(item, list):
                    walk(item, depth + 1)
                elif len(toc) < 60:
                    try:
                        page = reader.get_destination_page_number(item) + 1
                    except Exception:  # noqa: BLE001
                        page = None
                    toc.append({'level': depth + 1, 'title': str(item.title)[:80], 'page': page})

        walk(reader.outline)
        section['toc'] = toc
    except Exception as exc:  # noqa: BLE001
        warnings.append(f'目录读取失败：{exc}')

    # 疑似扫描件：抽前 5 页看文本层字符数
    chars = 0
    for page in reader.pages[:5]:
        try:
            chars += len((page.extract_text() or '').strip())
        except Exception:  # noqa: BLE001
            pass
    section['sample_text_chars'] = chars
    section['scanned_suspect'] = chars < 50
    if section['scanned_suspect']:
        warnings.append('前 5 页文本层几乎为空，疑似扫描件：先 OCR 出文本层，再回来转录。')

    info['pdf'] = section


# --------------------------------------------------------------------------- #
# DOCX（标准库 zip + XML，无第三方依赖）
# --------------------------------------------------------------------------- #
def profile_docx(path: Path, info: dict, warnings: list[str]) -> None:
    section = {'paragraphs': 0, 'headings': [], 'heading_count': {}, 'tables': [],
               'images': 0, 'footnote_refs': 0, 'endnote_refs': 0,
               'revisions': {'insertions': 0, 'deletions': 0},
               'textboxes': 0, 'hidden_runs': 0, 'comments': 0}
    info['engine'] = 'stdlib-zip'

    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            if 'word/document.xml' not in names:
                warnings.append('缺少 word/document.xml，可能不是有效的 .docx。')
                info['docx'] = section
                return
            root = ET.fromstring(zf.read('word/document.xml'))

            paragraphs = root.findall(f'.//{{{W}}}p')
            section['paragraphs'] = len(paragraphs)

            for table in root.findall(f'.//{{{W}}}tbl'):
                rows = table.findall(f'{{{W}}}tr')
                cols = max((len(tr.findall(f'{{{W}}}tc')) for tr in rows), default=0)
                section['tables'].append({'index': len(section['tables']) + 1,
                                          'rows': len(rows), 'cols': cols})

            section['images'] = len(root.findall(f'.//{{{A}}}blip'))
            section['footnote_refs'] = len(root.findall(f'.//{{{W}}}footnoteReference'))
            section['endnote_refs'] = len(root.findall(f'.//{{{W}}}endnoteReference'))
            section['revisions'] = {
                'insertions': len(root.findall(f'.//{{{W}}}ins')),
                'deletions': len(root.findall(f'.//{{{W}}}del')),
            }
            section['textboxes'] = len(root.findall(f'.//{{{W}}}txbxContent'))
            section['hidden_runs'] = len(root.findall(f'.//{{{W}}}vanish'))

            for paragraph in paragraphs:
                level = _heading_level(paragraph)
                if not level:
                    continue
                text = ''.join(t.text or '' for t in paragraph.findall(f'.//{{{W}}}t')).strip()
                if text:
                    section['headings'].append({'level': level, 'text': text[:80]})

            for name in names:
                if re.match(r'word/comments.*\.xml$', name):
                    try:
                        comment_root = ET.fromstring(zf.read(name))
                    except ET.ParseError:
                        continue
                    section['comments'] += len(comment_root.findall(f'.//{{{W}}}comment'))
    except zipfile.BadZipFile:
        warnings.append('文件不是有效的 zip 包，可能不是 .docx。')
    except ET.ParseError as exc:
        warnings.append(f'XML 解析失败：{exc}')

    for heading in section['headings']:
        key = f'H{heading["level"]}'
        section['heading_count'][key] = section['heading_count'].get(key, 0) + 1

    if section['revisions']['insertions'] or section['revisions']['deletions']:
        warnings.append('文档含修订痕迹：转录前必须与用户确认「接受修订后的文本」还是「保留原稿」，'
                        '两者文字可能相反。')
    if section['textboxes']:
        warnings.append(f'发现 {section["textboxes"]} 处文本框：属于静默丢内容高发区，需单列清单。')
    if section['hidden_runs']:
        warnings.append(f'发现 {section["hidden_runs"]} 处隐藏文字：默认不转入正文，但须列清单。')
    if section['comments']:
        warnings.append(f'发现 {section["comments"]} 条批注：默认单独成表，不混入正文。')

    info['docx'] = section


def _heading_level(paragraph: ET.Element) -> int | None:
    ppr = paragraph.find(f'{{{W}}}pPr')
    if ppr is None:
        return None
    style = ppr.find(f'{{{W}}}pStyle')
    if style is not None:
        val = style.get(f'{{{W}}}val', '')
        match = HEADING_STYLE.match(val.strip())
        if match:
            return int(match.group(1))
    outline = ppr.find(f'{{{W}}}outlineLvl')
    if outline is not None:
        try:
            return int(outline.get(f'{{{W}}}val', '0')) + 1
        except ValueError:
            return None
    return None


# --------------------------------------------------------------------------- #
# XLSX
# --------------------------------------------------------------------------- #
def profile_xlsx(path: Path, info: dict, warnings: list[str]) -> None:
    try:
        import openpyxl  # type: ignore
    except ImportError:
        _profile_xlsx_zip(path, info, warnings)
        warnings.append('未安装 openpyxl：使用标准库解析，隐藏行列数量为近似值；'
                        '需要完整结构清单时 `pip install openpyxl` 后重跑。')
        return

    info['engine'] = 'openpyxl'
    workbook = openpyxl.load_workbook(str(path), data_only=False, read_only=False)
    sheets = []
    for ws in workbook.worksheets:
        formulas = comments = 0
        rows_with_data = 0
        for row in ws.iter_rows():
            non_empty = False
            for cell in row:
                value = cell.value
                if value is None:
                    continue
                non_empty = True
                if cell.data_type == 'f' or (isinstance(value, str) and value.startswith('=')):
                    formulas += 1
                if getattr(cell, 'comment', None) is not None:
                    comments += 1
            if non_empty:
                rows_with_data += 1
        hidden_rows = sum(1 for dim in ws.row_dimensions.values() if dim.hidden)
        hidden_cols = sum(1 for dim in ws.column_dimensions.values() if dim.hidden)
        sheets.append({
            'name': ws.title,
            'state': ws.sheet_state,
            'dimension': ws.dimensions,
            'rows': ws.max_row,
            'cols': ws.max_column,
            'rows_with_data': rows_with_data,
            'merged': len(list(ws.merged_cells.ranges)),
            'formulas': formulas,
            'comments': comments,
            'hidden_rows': hidden_rows,
            'hidden_cols': hidden_cols,
            'charts': len(getattr(ws, '_charts', []) or []),
            'images': len(getattr(ws, '_images', []) or []),
            'pivot_tables': len(getattr(ws, '_pivots', []) or []),
            'conditional_formats': len(list(ws.conditional_formatting)),
            'data_validations': len(getattr(ws.data_validations, 'dataValidation', []) or []),
        })

    info['xlsx'] = {
        'sheets': sheets,
        'defined_names': [str(name) for name in getattr(workbook, 'defined_names', [])][:20],
        'external_links': len(getattr(workbook, '_external_links', []) or []),
        'charts': sum(sheet['charts'] for sheet in sheets),
        'media': sum(sheet['images'] for sheet in sheets),
        'pivot_tables': sum(sheet['pivot_tables'] for sheet in sheets),
    }
    _xlsx_warnings(info['xlsx'], warnings)


def _profile_xlsx_zip(path: Path, info: dict, warnings: list[str]) -> None:
    info['engine'] = 'stdlib-zip'
    result = {'sheets': [], 'defined_names': [], 'external_links': 0,
              'charts': 0, 'media': 0, 'pivot_tables': 0}
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            result['charts'] = len([n for n in names if re.match(r'xl/charts/chart\d+\.xml$', n)])
            result['media'] = len([n for n in names if n.startswith('xl/media/')])
            result['pivot_tables'] = len([n for n in names
                                          if re.match(r'xl/pivotTables/pivotTable\d+\.xml$', n)])
            result['external_links'] = len([n for n in names if n.startswith('xl/externalLinks/')])

            workbook_root = ET.fromstring(zf.read('xl/workbook.xml'))
            rel_map: dict[str, str] = {}
            if 'xl/_rels/workbook.xml.rels' in names:
                rels_root = ET.fromstring(zf.read('xl/_rels/workbook.xml.rels'))
                rel_map = {rel.get('Id', ''): rel.get('Target', '') for rel in rels_root}

            result['defined_names'] = [name.get('name', '')
                                       for name in workbook_root.findall(f'.//{{{S}}}definedName')][:20]

            comment_total = 0
            for name in names:
                if re.match(r'xl/comments\d*\.xml$', name):
                    try:
                        comment_total += len(ET.fromstring(zf.read(name)).findall(f'.//{{{S}}}comment'))
                    except ET.ParseError:
                        pass

            for sheet in workbook_root.findall(f'.//{{{S}}}sheet'):
                rid = sheet.get(f'{{{R}}}id', '')
                target = rel_map.get(rid, '')
                sheet_path = target.lstrip('/')
                if not sheet_path.startswith('xl/'):
                    sheet_path = 'xl/' + sheet_path
                entry = {'name': sheet.get('name', ''), 'state': sheet.get('state', 'visible'),
                         'dimension': '', 'rows': 0, 'cols': 0, 'merged': 0, 'formulas': 0,
                         'comments': 0, 'hidden_rows': 0, 'hidden_cols': 0}
                if sheet_path in names:
                    entry.update(_sheet_xml_stats(zf.read(sheet_path)))
                result['sheets'].append(entry)

            # 批注按 sheet 无法精确归属时，总量挂在第一个 sheet 上仅作提示
            if comment_total and result['sheets']:
                result['comments_total'] = comment_total
    except zipfile.BadZipFile:
        warnings.append('文件不是有效的 zip 包，可能不是 .xlsx。')
    except (KeyError, ET.ParseError) as exc:
        warnings.append(f'解析失败：{exc}')

    info['xlsx'] = result
    info['xlsx'].setdefault('comments_total', 0)
    _xlsx_warnings(info['xlsx'], warnings)


def _sheet_xml_stats(xml_bytes: bytes) -> dict:
    root = ET.fromstring(xml_bytes)
    stats = {'merged': len(root.findall(f'.//{{{S}}}mergeCell')),
             'formulas': len(root.findall(f'.//{{{S}}}f')),
             'hidden_rows': len([row for row in root.findall(f'.//{{{S}}}row')
                                 if row.get('hidden') in ('1', 'true')]),
             'hidden_cols': len([col for col in root.findall(f'.//{{{S}}}col')
                                 if col.get('hidden') in ('1', 'true')]),
             'conditional_formats': len(root.findall(f'.//{{{S}}}conditionalFormatting')),
             'data_validations': len(root.findall(f'.//{{{S}}}dataValidation'))}
    dimension = root.find(f'{{{S}}}dimension')
    if dimension is not None:
        ref = dimension.get('ref', '')
        stats['dimension'] = ref
        match = re.match(r'^[A-Z]+(\d+):[A-Z]+(\d+)$', ref)
        if match:
            stats['rows'] = int(match.group(2))
            stats['cols'] = _col_index(ref.split(':')[1].rstrip('0123456789'))
    return stats


def _col_index(letters: str) -> int:
    index = 0
    for char in letters:
        if char.isalpha():
            index = index * 26 + (ord(char.upper()) - 64)
    return index


def _xlsx_warnings(section: dict, warnings: list[str]) -> None:
    sheets = section.get('sheets', [])
    hidden_sheets = [s['name'] for s in sheets if s.get('state') not in (None, 'visible')]
    if hidden_sheets:
        warnings.append(f'存在隐藏 sheet：{"、".join(hidden_sheets)}；确认口径后仍需转录并标注"隐藏"。')
    total_formulas = sum(s.get('formulas', 0) for s in sheets)
    if total_formulas:
        warnings.append(f'存在 {total_formulas} 个公式单元格：先确认取"显示值"还是"公式原文"，'
                        '默认写显示值并另附公式清单。')
    total_comments = sum(s.get('comments', 0) for s in sheets) or section.get('comments_total', 0)
    if total_comments:
        warnings.append(f'存在 {total_comments} 条批注：单独成表，不混入主表。')
    hidden_rows = sum(s.get('hidden_rows', 0) for s in sheets)
    hidden_cols = sum(s.get('hidden_cols', 0) for s in sheets)
    if hidden_rows or hidden_cols:
        warnings.append(f'存在隐藏行 {hidden_rows} / 隐藏列 {hidden_cols}：需逐项列出并标注"隐藏"。')
    if section.get('charts') or section.get('media') or section.get('pivot_tables'):
        warnings.append('存在图表/图片/透视表：Markdown 无等价表达，需导出图片或列入「不可转清单」。')


# --------------------------------------------------------------------------- #
# 输出
# --------------------------------------------------------------------------- #
def print_summary(info: dict, warnings: list[str]) -> None:
    print(f'源文件: {info["source"]}')
    print(f'格式: {info["format"]}    大小: {info["size_bytes"] / 1024:.1f} KB    '
          f'解析引擎: {info.get("engine", "-")}')

    pdf = info.get('pdf')
    if pdf:
        pages = pdf.get('pages')
        print(f'\n页数: {pages if pages is not None else "unknown"}'
              f'{"（近似）" if pdf.get("pages_approx") else ""}')
        print(f'加密: {"是" if pdf.get("encrypted") else "否" if pdf.get("encrypted") is not None else "unknown"}')
        if pdf.get('toc'):
            print(f'目录条目: {len(pdf["toc"])}（前 12 条）')
            for item in pdf['toc'][:12]:
                indent = '  ' * max(0, item['level'] - 1)
                page = f'P{item["page"]}' if item.get('page') else 'P?'
                print(f'  {indent}- {item["title"]}  {page}')
        chars = pdf.get('sample_text_chars')
        if chars is not None:
            flag = '疑似扫描件' if pdf.get('scanned_suspect') else '有文本层'
            print(f'前 5 页文本层: {chars} 字符  → {flag}')

    docx = info.get('docx')
    if docx:
        print(f'\n段落数: {docx["paragraphs"]}')
        print(f'标题数: {len(docx["headings"])}  分布: {docx["heading_count"] or "无"}')
        for heading in docx['headings'][:15]:
            print(f'  {"  " * (heading["level"] - 1)}H{heading["level"]} {heading["text"]}')
        if len(docx['headings']) > 15:
            print(f'  ……（共 {len(docx["headings"])} 个标题）')
        print(f'表格数: {len(docx["tables"])}  '
              f'图片数: {docx["images"]}  脚注: {docx["footnote_refs"]}  尾注: {docx["endnote_refs"]}')
        for table in docx['tables'][:10]:
            print(f'  表{table["index"]}: {table["rows"]} 行 × {table["cols"]} 列')
        print(f'批注: {docx["comments"]}  修订: 插入 {docx["revisions"]["insertions"]} / '
              f'删除 {docx["revisions"]["deletions"]}  文本框: {docx["textboxes"]}  '
              f'隐藏文字: {docx["hidden_runs"]}')

    xlsx = info.get('xlsx')
    if xlsx:
        print(f'\nsheet 数: {len(xlsx["sheets"])}')
        header = f'  {"名称":<16}{"可见性":<10}{"区域":<14}{"行":>6}{"列":>5}{"合并":>6}{"公式":>6}{"批注":>6}{"隐行":>6}{"隐列":>6}'
        print(header)
        for sheet in xlsx['sheets']:
            print(f'  {sheet["name"]:<16}{str(sheet.get("state")):<10}'
                  f'{str(sheet.get("dimension") or "-"):<14}{sheet.get("rows", 0):>6}'
                  f'{sheet.get("cols", 0):>5}{sheet.get("merged", 0):>6}'
                  f'{sheet.get("formulas", 0):>6}{sheet.get("comments", 0):>6}'
                  f'{sheet.get("hidden_rows", 0):>6}{sheet.get("hidden_cols", 0):>6}')
        extras = []
        for key, label in (('charts', '图表'), ('media', '图片'), ('pivot_tables', '透视表'),
                           ('external_links', '外部链接')):
            if xlsx.get(key):
                extras.append(f'{label} {xlsx[key]}')
        if extras:
            print('  ' + '，'.join(extras))

    if warnings:
        print('\n提示:')
        for warning in warnings:
            print(f'  - {warning}')

    print('\n下一步: 用这些数字做交互对齐（拆分方案、口径），不要用估算值填空。')


def main() -> int:
    parser = argparse.ArgumentParser(description='统计 PDF / DOCX / XLSX 源文件画像')
    parser.add_argument('source', help='源文件路径')
    parser.add_argument('--json', dest='json_path', help='把画像写成 JSON，供 check_output.py 使用')
    args = parser.parse_args()

    path = Path(args.source).expanduser()
    if not path.is_file():
        print(f'源文件不存在: {path}')
        return 2

    suffix = path.suffix.lower()
    if suffix not in ('.pdf', '.docx', '.xlsx', '.xlsm'):
        print(f'不支持的格式: {suffix}（支持 .pdf / .docx / .xlsx）')
        return 2

    info: dict = {
        'source': str(path.resolve()),
        'format': {'xlsm': 'xlsx'}.get(suffix.lstrip('.'), suffix.lstrip('.')),
        'size_bytes': path.stat().st_size,
        'generated_at': datetime.now().isoformat(timespec='seconds'),
    }
    warnings: list[str] = []

    if info['format'] == 'pdf':
        profile_pdf(path, info, warnings)
    elif info['format'] == 'docx':
        profile_docx(path, info, warnings)
    else:
        profile_xlsx(path, info, warnings)

    info['warnings'] = warnings
    print_summary(info, warnings)

    if args.json_path:
        target = Path(args.json_path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'\n画像已写入: {target}')

    return 0


if __name__ == '__main__':
    sys.exit(main())