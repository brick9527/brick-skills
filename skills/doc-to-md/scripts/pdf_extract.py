#!/usr/bin/env python3
"""快速抽取 PDF 文本层、表格与图片为 Markdown 底稿（PyMuPDF 驱动）。

用法:
    python pdf_extract.py <源PDF> --out <输出目录> [--attachments <附件目录>] \
        [--draft-dir <底稿目录>] [--json <报告.json>]

产出:
    <底稿目录>/draft.md            全书合并底稿（<!-- page N --> 分页标记）
    <底稿目录>/pages/pNNNN.md      逐页底稿
    <底稿目录>/extract.json        抽取清单（页数、标题、表格、图片、警告、耗时）
    <附件目录>/图P<页>-<序号>.*     原始分辨率导出的图片

设计目标：把"逐页读图转写"的机械搬运交给脚本，模型只做章节归并、
frontmatter、双链、不确定项与抽检。脚本只做确定性抽取，不改写原文；
识别不准的地方用 HTML 注释标记并写入清单，由模型归并时核对登记。

依赖：PyMuPDF（pip install pymupdf）。未安装时直接报错退出。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

# 中文字符与全角标点（用于断行拼接时不加空格）
CJK = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]')
SENTENCE_END = tuple('。！？!?；;：:.…')
NUMBERED_HEADING = re.compile(r'^\s*(?P<num>\d+(?:\.\d+)*)\s*[、.．]?\s+\S')
CN_CHAPTER = re.compile(r'^\s*第\s*[一二三四五六七八九十百千零〇\d]+\s*[章节部分篇卷]')
CN_ITEM = re.compile(r'^\s*[一二三四五六七八九十]+\s*[、.．]')
CAPTION = re.compile(r'^\s*(图|表|Figure|Fig\.|Table)\s*[\d一二三四五六七八九十]+(?:[-.．]\d+)*')
PAGE_NUMBER_ONLY = re.compile(
    r'^(?:#+|第\s*#+\s*页(?:\s*[，,/]?\s*共\s*#+\s*页)?|[-—–]?\s*#+\s*[-—–]?|#+\s*/\s*#+)$'
)

IMG_EXTS = {'png': 'png', 'jpeg': 'jpg', 'jpg': 'jpg', 'gif': 'gif', 'bmp': 'bmp',
            'tiff': 'tif', 'tif': 'tif', 'webp': 'webp'}
RASTER_AS_IS = {'png', 'jpg', 'jpeg', 'gif', 'bmp', 'tif', 'tiff', 'webp'}


def import_pymupdf():
    """导入 PyMuPDF（兼容 pymupdf / fitz 两种模块名）。

    PyMuPDF 2.x 默认启用 ML 版面分析（onnxruntime 推理），单页找表可达秒级；
    这里显式关闭，回到纯规则抽取（毫秒级/页），表格识别结果不受影响。
    """
    try:
        import pymupdf  # type: ignore
    except ImportError:
        try:
            import fitz as pymupdf  # type: ignore
        except ImportError:
            print('未安装 PyMuPDF。请先执行：pip install pymupdf', file=sys.stderr)
            sys.exit(1)
    if hasattr(pymupdf, '_layout_enabled'):
        try:
            pymupdf._layout_enabled = False
        except Exception:  # noqa: BLE001
            pass
    return pymupdf


# --------------------------------------------------------------------------- #
# 文本工具
# --------------------------------------------------------------------------- #
def norm_key(text: str) -> str:
    """归一化重复行比对键：压缩空白、数字替换为 #。"""
    s = re.sub(r'\s+', ' ', text).strip()
    return re.sub(r'\d+', '#', s)


def is_cjk_char(ch: str) -> bool:
    return bool(ch) and bool(CJK.match(ch))


def join_lines(texts: list[str]) -> str:
    """把 PDF 内因折行拆开的文本行拼回一段：中文直接相连，英文补空格。"""
    out = ''
    for raw in texts:
        piece = raw.strip()
        if not piece:
            continue
        if not out:
            out = piece
            continue
        prev_ch, next_ch = out[-1], piece[0]
        if prev_ch == '-' and (prev_ch.isascii() or next_ch.isascii()):
            # 英文行末连字符断词：直接拼接
            out = out[:-1] + piece
        elif is_cjk_char(prev_ch) or is_cjk_char(next_ch):
            out += piece
        else:
            out += ' ' + piece
    return out


def escape_cell(text: str) -> str:
    """Markdown 表格单元格转义：竖线转义、换行转 <br>。"""
    s = str(text).replace('\r\n', '\n').replace('\r', '\n').strip()
    s = re.sub(r'\n+', '<br>', s)
    return s.replace('|', '\\|')


# --------------------------------------------------------------------------- #
# 第一遍：跨页重复行（页眉页脚 / 水印 logo）统计
# --------------------------------------------------------------------------- #
def scan_repeated(pymupdf, doc) -> tuple[set[str], set[int], list[str]]:
    """扫描全书的页眉页脚重复文本与高频复用图片 xref。"""
    warnings: list[str] = []
    total = doc.page_count
    band_patterns: Counter = Counter()
    xref_pages: Counter = Counter()

    for page in doc:
        height = page.rect.height or 1.0
        try:
            for b in page.get_text('blocks'):
                x0, y0, x1, y1, text = b[0], b[1], b[2], b[3], b[4]
                if not str(text).strip() or len(str(text).strip()) > 80:
                    continue
                in_top = y1 <= height * 0.12
                in_bottom = y0 >= height * 0.88
                if in_top or in_bottom:
                    band_patterns[norm_key(str(text))] += 1
        except Exception:  # noqa: BLE001
            continue
        try:
            for item in page.get_images(full=True):
                xref_pages[item[0]] += 1
        except Exception:  # noqa: BLE001
            continue

    threshold = max(3, int(total * 0.3 + 0.999))
    repeated_text = {k for k, v in band_patterns.items() if v >= threshold and k}
    shared_xrefs = {x for x, v in xref_pages.items() if x > 0 and v >= max(3, int(total * 0.4 + 0.999))}
    if repeated_text:
        warnings.append(f'检测到跨页重复的页眉/页脚文本 {len(repeated_text)} 种，已从底稿剔除（清单见 extract.json）。')
    if shared_xrefs:
        warnings.append(f'检测到跨页复用的图片对象 {len(shared_xrefs)} 个（疑似 logo/水印），已跳过导出。')
    return repeated_text, shared_xrefs, warnings


# --------------------------------------------------------------------------- #
# 正文字号估计（抽样若干页，决定标题层级）
# --------------------------------------------------------------------------- #
def estimate_body_size(pymupdf, doc, max_pages: int = 40) -> float:
    total = doc.page_count
    step = max(1, total // max_pages)
    sizes: Counter = Counter()
    for index in range(0, total, step):
        try:
            d = doc[index].get_text('dict')
        except Exception:  # noqa: BLE001
            continue
        for block in d.get('blocks', []):
            if block.get('type') != 0:
                continue
            for line in block.get('lines', []):
                for span in line.get('spans', []):
                    text = span.get('text', '').strip()
                    if text:
                        sizes[round(float(span.get('size', 10.0)) * 2) / 2] += len(text)
    if not sizes:
        return 10.0
    return float(sizes.most_common(1)[0][0])


def heading_level_from_size(size: float, body_size: float) -> int | None:
    delta = size - body_size
    if delta >= 6:
        return 1
    if delta >= 3.5:
        return 2
    if delta >= 2:
        return 3
    if delta >= 1:
        return 4
    return None


# --------------------------------------------------------------------------- #
# 单页解析
# --------------------------------------------------------------------------- #
def parse_table(table) -> dict:
    rows = []
    try:
        raw_rows = table.extract() or []
    except Exception:  # noqa: BLE001
        raw_rows = []
    for row in raw_rows:
        rows.append(['' if c is None else str(c).strip() for c in row])
    merged = 0
    try:
        merged = sum(1 for c in table.cells if c is None)
    except Exception:  # noqa: BLE001
        merged = 0
    return {'bbox': tuple(float(v) for v in table.bbox), 'rows': rows,
            'row_count': getattr(table, 'row_count', len(rows)),
            'col_count': getattr(table, 'col_count', max((len(r) for r in rows), default=0)),
            'merged': merged}


def table_to_markdown(tab: dict, page_no: int) -> str:
    rows = tab['rows']
    if not rows:
        return ''
    ncols = max([tab.get('col_count') or 0] + [len(r) for r in rows])
    if ncols == 0:
        return ''
    header = rows[0] + [''] * (ncols - len(rows[0]))
    body = [r + [''] * (ncols - len(r)) for r in rows[1:]]
    lines = [f'<!-- table p{page_no} rows={len(rows)} cols={ncols} merged={tab["merged"]} -->']
    lines.append('| ' + ' | '.join(escape_cell(c) for c in header) + ' |')
    lines.append('| ' + ' | '.join('---' for _ in range(ncols)) + ' |')
    for row in body:
        lines.append('| ' + ' | '.join(escape_cell(c) for c in row) + ' |')
    return '\n'.join(lines)


def save_image(pymupdf, doc, xref: int, target_stem: str, out_dir: Path) -> str | None:
    """按原始分辨率导出图片，返回文件名；失败返回 None。"""
    try:
        info = doc.extract_image(xref)
    except Exception:  # noqa: BLE001
        return None
    if not info or not info.get('image'):
        return None
    ext = str(info.get('ext', 'png')).lower()
    smask = info.get('smask', 0)
    data: bytes
    if smask:
        try:
            pix = pymupdf.Pixmap(doc, xref)
            mask = pymupdf.Pixmap(doc, smask)
            if pix.alpha:
                pix = pymupdf.Pixmap(pix, 0)
            pix = pymupdf.Pixmap(pix, mask)
            data = pix.tobytes('png')
            ext = 'png'
        except Exception:  # noqa: BLE001
            return None
    elif ext in RASTER_AS_IS:
        data = info['image']
        ext = IMG_EXTS.get(ext, ext)
    else:
        try:
            pix = pymupdf.Pixmap(doc, xref)
            if pix.alpha:
                pix = pymupdf.Pixmap(pix, 0)
            data = pix.tobytes('png')
            ext = 'png'
        except Exception:  # noqa: BLE001
            return None
    filename = f'{target_stem}.{ext}'
    (out_dir / filename).write_bytes(data)
    return filename


def parse_page(pymupdf, doc, page, page_no: int, body_size: float,
               repeated_text: set[str], shared_xrefs: set[int],
               toc_map: dict[tuple[int, str], int], attach_dir: Path) -> dict:
    """解析一页：返回渲染后的 Markdown 行、标题清单、表格提示、图片清单等。"""
    width = page.rect.width or 1.0
    height = page.rect.height or 1.0

    # ---- 文本块 ----
    text_blocks = []
    try:
        d = page.get_text('dict')
    except Exception:  # noqa: BLE001
        d = {}
    for block in d.get('blocks', []):
        if block.get('type') != 0:
            continue
        lines = []
        for line in block.get('lines', []):
            spans = [s for s in line.get('spans', []) if s.get('text', '').strip()]
            if not spans:
                continue
            text = ''.join(s['text'] for s in spans)
            chars = sum(len(s['text'].strip()) for s in spans)
            bold_chars = sum(len(s['text'].strip()) for s in spans
                             if (s.get('flags', 0) & 16) or 'bold' in str(s.get('font', '')).lower())
            size = max(float(s.get('size', body_size)) for s in spans)
            lines.append({'text': text, 'bbox': tuple(line['bbox']),
                          'size': round(size * 2) / 2, 'chars': chars,
                          'bold': chars > 0 and bold_chars >= chars * 0.8})
        if lines:
            bbox = tuple(float(v) for v in block['bbox'])
            # 落入页眉/页脚区域且命中重复模式的整块剔除
            in_band = bbox[3] <= height * 0.12 or bbox[1] >= height * 0.88
            if in_band and all(norm_key(ln['text']) in repeated_text or
                               PAGE_NUMBER_ONLY.match(norm_key(ln['text'])) for ln in lines):
                continue
            text_blocks.append({'bbox': bbox, 'lines': lines})

    # ---- 表格 ----
    tables: list[dict] = []
    try:
        finder = page.find_tables()
        for t in finder.tables:
            tabs = parse_table(t)
            if tabs['rows']:
                tables.append(tabs)
    except Exception:  # noqa: BLE001
        pass
    table_boxes = [t['bbox'] for t in tables]

    def in_table(bbox) -> bool:
        cx, cy = (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2
        for bx in table_boxes:
            if bx[0] - 1 <= cx <= bx[2] + 1 and bx[1] - 1 <= cy <= bx[3] + 1:
                return True
        return False

    text_blocks = [b for b in text_blocks if not in_table(b['bbox'])]

    # ---- 图片 ----
    images = []
    image_xrefs_on_page = set()
    try:
        infos = page.get_image_info(xrefs=True)
    except Exception:  # noqa: BLE001
        infos = []
    seq = 0
    page_has_text = bool(text_blocks) or bool(tables)
    for info in sorted(infos, key=lambda i: (round(i.get('bbox', (0, 0, 0, 0))[1] / 4), i.get('bbox', (0, 0, 0, 0))[0])):
        xref = int(info.get('xref', 0) or 0)
        bbox = tuple(float(v) for v in info.get('bbox', (0, 0, 0, 0)))
        if xref <= 0 or xref in image_xrefs_on_page or xref in shared_xrefs:
            continue
        bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if bw < 16 or bh < 16:
            continue
        area_ratio = (bw * bh) / (width * height)
        if area_ratio < 0.01 and not page_has_text:
            continue
        if area_ratio > 0.9 and page_has_text:
            # 整页背景图 / 装饰底图，正文存在时跳过
            continue
        seq += 1
        image_xrefs_on_page.add(xref)
        stem = f'图P{page_no:03d}-{seq:02d}'
        filename = save_image(pymupdf, doc, xref, stem, attach_dir)
        if filename:
            images.append({'file': filename, 'bbox': bbox,
                           'px': [info.get('width'), info.get('height')],
                           'full_page': area_ratio > 0.9})
        else:
            seq -= 1

    # ---- 组装渲染顺序 ----
    items = []
    for b in text_blocks:
        items.append(('text', b))
    for t in tables:
        items.append(('table', t))
    for img in images:
        items.append(('image', img))
    items.sort(key=lambda it: (round(it[1]['bbox'][1] / 4), it[1]['bbox'][0]))

    # 双栏疑似检测（只给提示，不改变排序）
    two_col_suspect = False
    if len(text_blocks) >= 6:
        narrow = [b for b in text_blocks if (b['bbox'][2] - b['bbox'][0]) < width * 0.5]
        left = [b for b in narrow if (b['bbox'][0] + b['bbox'][2]) / 2 < width * 0.5]
        right = [b for b in narrow if (b['bbox'][0] + b['bbox'][2]) / 2 >= width * 0.5]
        if len(narrow) >= 0.6 * len(text_blocks) and len(left) >= 3 and len(right) >= 3:
            two_col_suspect = True

    md_lines: list[str] = []
    headings: list[dict] = []
    captions: list[dict] = []
    body_chars = 0

    def emit_heading(level: int, text: str) -> None:
        level = max(1, min(6, level))
        md_lines.append('')
        md_lines.append('#' * level + ' ' + text)
        md_lines.append('')
        headings.append({'level': level, 'text': text[:120]})

    def emit_paragraph(para_lines: list[dict]) -> None:
        nonlocal body_chars
        text = join_lines([ln['text'] for ln in para_lines]).strip()
        if not text:
            return
        body_chars += len(text)
        size = max(ln['size'] for ln in para_lines)
        bold = all(ln['bold'] for ln in para_lines)
        line_count = len(para_lines)
        short = len(text) <= 60

        # 1) 目录页匹配
        level = toc_map.get((page_no, re.sub(r'\s+', '', text)[:80]))
        # 2) 编号式标题
        if level is None and short and line_count <= 2:
            m = NUMBERED_HEADING.match(text)
            if m and not text.endswith(SENTENCE_END):
                level = min(6, m.group('num').count('.') + 1)
            elif CN_CHAPTER.match(text) and len(text) <= 40 and not text.endswith(SENTENCE_END):
                level = 1
            elif CN_ITEM.match(text) and len(text) <= 40 and not text.endswith(SENTENCE_END):
                level = 2
        # 3) 字号式标题
        if level is None and line_count <= 3 and short:
            by_size = heading_level_from_size(size, body_size)
            if by_size is not None and not text.endswith(('。', '.', '；', ';', '，', ',')):
                level = by_size
        # 4) 加粗短行兜底
        if level is None and bold and line_count <= 2 and len(text) <= 28 \
                and not text.endswith(SENTENCE_END + ('，', ',', '、')):
            level = 4

        if level is not None:
            emit_heading(level, text)
            return

        if CAPTION.match(text) and len(text) <= 80:
            captions.append({'text': text[:120]})
        md_lines.append(text)
        md_lines.append('')

    for kind, obj in items:
        if kind == 'text':
            lines = obj['lines']
            if len(lines) == 1:
                emit_paragraph(lines)
                continue
            # 以行距（相邻行 y0 间距）判段：行距突增说明另起一段
            pitches = [max(1.0, lines[i + 1]['bbox'][1] - lines[i]['bbox'][1])
                       for i in range(len(lines) - 1)]
            med_pitch = sorted(pitches)[len(pitches) // 2]
            paras: list[list[dict]] = [[lines[0]]]
            prev = lines[0]
            for ln in lines[1:]:
                pitch = ln['bbox'][1] - prev['bbox'][1]
                if pitch > med_pitch * 1.4 or abs(ln['size'] - prev['size']) >= 1.0:
                    paras.append([ln])
                else:
                    paras[-1].append(ln)
                prev = ln
            for para in paras:
                emit_paragraph(para)
        elif kind == 'table':
            md = table_to_markdown(obj, page_no)
            if md:
                md_lines.append('')
                md_lines.append(md)
                md_lines.append('')
        else:  # image
            md_lines.append('')
            md_lines.append(f'![[{obj["file"]}]]')
            md_lines.append('')

    md = '\n'.join(md_lines)
    md = re.sub(r'\n{3,}', '\n\n', md).strip()
    return {
        'markdown': md,
        'chars': body_chars,
        'headings': headings,
        'tables': [{'rows': t['row_count'], 'cols': t['col_count'], 'merged': t['merged']} for t in tables],
        'images': [{'file': i['file'], 'px': i['px'], 'full_page': i['full_page']} for i in images],
        'captions': captions,
        'two_col_suspect': two_col_suspect,
    }


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def build_toc_map(doc) -> tuple[list[dict], dict[tuple[int, str], int]]:
    toc: list[dict] = []
    toc_map: dict[tuple[int, str], int] = {}
    try:
        raw = doc.get_toc(simple=False) or []
    except Exception:  # noqa: BLE001
        raw = []
    for item in raw[:300]:
        try:
            level, title, page_no = int(item[0]), str(item[1]).strip(), int(item[2])
        except Exception:  # noqa: BLE001
            continue
        if page_no >= 1:
            toc.append({'level': level, 'title': title[:100], 'page': page_no})
            toc_map[(page_no, re.sub(r'\s+', '', title)[:80])] = level
    return toc, toc_map


def split_chunks(total: int, workers: int) -> list[list[int]]:
    """按页号轮转分片，让复杂页（表格/图片多）均匀摊到各进程。"""
    if workers <= 1:
        return [list(range(1, total + 1))]
    chunks: list[list[int]] = []
    for offset in range(workers):
        pages = list(range(1 + offset, total + 1, workers))
        if pages:
            chunks.append(pages)
    return chunks


HARD_MAX_WORKERS = 4           # 硬上限：任何情况下不超过 4 个抽取进程
AUTO_WORKERS_MIN_PAGES = 40    # 小于该页数直接串行（起进程开销大于收益）
WORKER_BASE_MEMORY_GB = 0.4    # 每个进程的基础内存预算（PyMuPDF + 页缓冲）
PDF_MEMORY_SCALE_MAX_GB = 1.5  # 随 PDF 体积增加的每进程内存预算上限
RESERVED_MEMORY_GB = 1.5       # 给系统与前台应用预留的内存
UNKNOWN_MEMORY_CAP = 2         # 读不到内存信息时的保守进程上限


def available_memory_gb() -> float | None:
    """返回当前可用物理内存（GB）；探测失败返回 None。"""
    try:
        import psutil  # type: ignore
        return float(psutil.virtual_memory().available) / (1024 ** 3)
    except Exception:  # noqa: BLE001
        pass
    try:
        if sys.platform.startswith('win'):
            import ctypes

            class _MemStatus(ctypes.Structure):
                _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                            ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                            ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                            ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                            ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]

            stat = _MemStatus()
            stat.dwLength = ctypes.sizeof(_MemStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return float(stat.ullAvailPhys) / (1024 ** 3)
        elif sys.platform == 'darwin':
            import subprocess
            done = subprocess.run(['sysctl', '-n', 'hw.memsize'], capture_output=True, text=True, timeout=3)
            if done.returncode == 0:
                return float(done.stdout.strip()) / (1024 ** 3) * 0.5  # 无可用量接口，按一半保守估计
        else:
            with open('/proc/meminfo', encoding='utf-8', errors='ignore') as fh:
                for line in fh:
                    if line.startswith('MemAvailable:'):
                        return float(line.split()[1]) / (1024 ** 2)
    except Exception:  # noqa: BLE001
        pass
    return None


def resolve_workers(requested: int, total_pages: int, pdf_bytes: int = 0) -> tuple[int, list[str]]:
    """解析并行进程数并返回 (进程数, 说明列表)。

    安全上限（避免把电脑干崩）：
      - 硬上限 HARD_MAX_WORKERS=4，多核机器始终留 1 核给系统与前台应用；
      - 按当前可用内存估算：每进程预算 = 0.4GB + min(PDF 体积 GB, 1.5GB)，
        至少给系统预留 1.5GB；内存越紧进程越少，极端情况退化为 1；
      - 读不到内存信息时保守取 2；手动传入的 --workers 也会被压到上述上限内。
    """
    cpu = os.cpu_count() or 1
    notes: list[str] = []
    cpu_cap = max(1, cpu - 1) if cpu > 1 else 1
    avail = available_memory_gb()
    if avail is None:
        mem_cap = UNKNOWN_MEMORY_CAP
        mem_note = f'可用内存探测失败，按保守上限 {mem_cap} 处理'
    else:
        per_worker = WORKER_BASE_MEMORY_GB + min(max(pdf_bytes, 0) / (1024 ** 3), PDF_MEMORY_SCALE_MAX_GB)
        usable = avail - RESERVED_MEMORY_GB
        mem_cap = max(1, int(usable // per_worker)) if usable > 0 else 1
        mem_note = (f'可用内存 {avail:.1f}GB，每进程预算 {per_worker:.1f}GB，'
                    f'留 {RESERVED_MEMORY_GB:.1f}GB 给系统 → 内存允许 {mem_cap} 进程')
    cap = max(1, min(HARD_MAX_WORKERS, cpu_cap, mem_cap))

    if requested <= 0:
        if cap <= 1:
            notes.append(f'安全上限为 1（CPU {cpu} 核，{mem_note}），采用串行抽取')
            return 1, notes
        if total_pages < AUTO_WORKERS_MIN_PAGES:
            notes.append(f'页数 {total_pages} < {AUTO_WORKERS_MIN_PAGES}，采用串行抽取（小文档起进程不划算）')
            return 1, notes
        notes.append(f'自动并行：上限 {cap}（硬上限 {HARD_MAX_WORKERS}，CPU {cpu} 核留 1 核，{mem_note}）')
        return cap, notes

    workers = max(1, requested)
    if workers > cap:
        notes.append(f'--workers {requested} 超过安全上限 {cap}，已压到 {cap}'
                     f'（硬上限 {HARD_MAX_WORKERS}，CPU {cpu} 核留 1 核，{mem_note}）')
        workers = cap
    else:
        notes.append(f'手动并行 {workers} 进程（安全上限 {cap}：硬上限 {HARD_MAX_WORKERS}，'
                     f'CPU {cpu} 核留 1 核，{mem_note}）')
    return workers, notes


def _extract_chunk(job: dict) -> list[dict]:
    """子进程入口：独立打开 PDF，抽取指定页，返回可序列化的结果列表。"""
    pymupdf = import_pymupdf()
    doc = pymupdf.open(job['pdf'])
    attach_dir = Path(job['attach_dir'])
    repeated_text = set(job['repeated_text'])
    shared_xrefs = set(job['shared_xrefs'])
    toc_map = {(int(p), str(t)): int(lv) for p, t, lv in job['toc_map']}
    results: list[dict] = []
    try:
        for page_no in job['pages']:
            try:
                info = parse_page(pymupdf, doc, doc[page_no - 1], page_no, job['body_size'],
                                  repeated_text, shared_xrefs, toc_map, attach_dir)
            except Exception as exc:  # noqa: BLE001
                info = {'markdown': '', 'chars': 0, 'headings': [], 'tables': [],
                        'images': [], 'captions': [], 'two_col_suspect': False,
                        'error': f'{type(exc).__name__}: {exc}'}
            info['page'] = page_no
            results.append(info)
    finally:
        doc.close()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(
        description='抽取 PDF 文本层、表格与图片为 Markdown 底稿（PyMuPDF 驱动）。')
    parser.add_argument('pdf', help='源 PDF 路径')
    parser.add_argument('--out', required=True, help='输出目录（Md 产物将写到这里）')
    parser.add_argument('--attachments', default=None,
                        help='附件目录（默认 <输出目录>/attachments），图片按原始分辨率导出为 图P<页>-<序号>.<扩展名>')
    parser.add_argument('--draft-dir', default=None,
                        help='底稿目录（默认 <输出目录>/_draft）')
    parser.add_argument('--workers', type=int, default=0,
                        help='并行进程数：0=自动（页数≥40 且内存/CPU 允许时并行，上限 4 且留 1 核给系统），1=关闭并行')
    parser.add_argument('--json', dest='json_out', default=None,
                        help='另存一份抽取清单 JSON 的路径（默认已写入 <底稿目录>/extract.json）')
    args = parser.parse_args()

    pymupdf = import_pymupdf()
    pdf_path = Path(args.pdf).expanduser().resolve()
    if not pdf_path.is_file():
        print(f'源文件不存在：{pdf_path}', file=sys.stderr)
        return 1

    out_dir = Path(args.out).expanduser().resolve()
    attach_dir = Path(args.attachments).expanduser().resolve() if args.attachments else out_dir / 'attachments'
    draft_dir = Path(args.draft_dir).expanduser().resolve() if args.draft_dir else out_dir / '_draft'
    pages_dir = draft_dir / 'pages'
    for d in (out_dir, attach_dir, pages_dir):
        d.mkdir(parents=True, exist_ok=True)

    started = time.perf_counter()
    try:
        doc = pymupdf.open(str(pdf_path))
    except Exception as exc:  # noqa: BLE001
        print(f'PyMuPDF 打开失败：{exc}', file=sys.stderr)
        return 1

    warnings: list[str] = []
    if getattr(doc, 'needs_pass', False):
        print('PDF 已加密，无法抽取文本。请先解密后再运行。', file=sys.stderr)
        return 1

    total_pages = doc.page_count
    repeated_text, shared_xrefs, repeat_warnings = scan_repeated(pymupdf, doc)
    warnings.extend(repeat_warnings)
    body_size = estimate_body_size(pymupdf, doc)
    toc, toc_map = build_toc_map(doc)
    doc.close()

    workers, worker_notes = resolve_workers(args.workers, total_pages, pdf_path.stat().st_size)
    chunks = split_chunks(total_pages, workers)
    jobs = [{
        'pdf': str(pdf_path),
        'pages': chunk,
        'attach_dir': str(attach_dir),
        'body_size': body_size,
        'repeated_text': sorted(repeated_text),
        'shared_xrefs': sorted(shared_xrefs),
        'toc_map': [[p, t, lv] for (p, t), lv in toc_map.items()],
    } for chunk in chunks]

    pages_detail: list[dict] = []
    seen_pages: set[int] = set()
    blank_pages: list[int] = []
    image_only_pages: list[int] = []
    two_col_pages: list[int] = []
    total_chars = total_tables = total_images = total_headings = 0

    def consume(part: list[dict]) -> None:
        """逐页落盘并累计统计，避免整本底稿常驻内存。"""
        nonlocal total_chars, total_tables, total_images, total_headings
        for info in part:
            index = int(info['page'])
            seen_pages.add(index)
            if info.get('error'):
                warnings.append(f'P{index} 抽取失败：{info["error"]}，该页底稿留空，请人工核对。')
            markdown = info.pop('markdown', '')
            (pages_dir / f'p{index:04d}.md').write_text(markdown + '\n', encoding='utf-8')
            total_chars += info['chars']
            total_tables += len(info['tables'])
            total_images += len(info['images'])
            total_headings += len(info['headings'])
            # 空白页：彻底无文字（标题页只有一行标题不算空白）、无表格、无图片；
            # 图片页：无文字但含图片（疑似扫描页）
            if info['chars'] == 0 and not info['tables']:
                if info['images']:
                    image_only_pages.append(index)
                else:
                    blank_pages.append(index)
            if info['two_col_suspect']:
                two_col_pages.append(index)
            pages_detail.append({
                'page': index,
                'chars': info['chars'],
                'headings': info['headings'],
                'tables': info['tables'],
                'images': info['images'],
                'captions': info['captions'],
            })

    if len(jobs) <= 1:
        for job in jobs:
            consume(_extract_chunk(job))
    else:
        with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as pool:
            for part in pool.map(_extract_chunk, jobs):
                consume(part)

    pages_detail.sort(key=lambda item: item['page'])
    blank_pages.sort()
    image_only_pages.sort()
    two_col_pages.sort()
    missing_pages = [p for p in range(1, total_pages + 1) if p not in seen_pages]
    if missing_pages:
        preview = ', '.join(f'P{n}' for n in missing_pages[:20])
        warnings.append(f'以下页未产出抽取结果（进程可能异常退出）：{preview}，请重跑或人工核对。')

    if blank_pages:
        preview = ', '.join(f'P{n}' for n in blank_pages[:20])
        more = f' 等共 {len(blank_pages)} 页' if len(blank_pages) > 20 else ''
        warnings.append(f'空白页（无文字、表格与图片）：{preview}{more}。空白页不写入正文，'
                        '请在不确定项清单「低风险推断」区逐页记一条（如 P8 空白页已省略）。')
    if image_only_pages:
        preview = ', '.join(f'P{n}' for n in image_only_pages[:20])
        more = f' 等共 {len(image_only_pages)} 页' if len(image_only_pages) > 20 else ''
        warnings.append(f'疑似扫描页 / 整页图片页（文本层几乎为空）：{preview}{more}。'
                        '扫描页需先 OCR 出文本层再转录；仅含图片的页请人工确认处理方式。')
    if two_col_pages:
        warnings.append(f'疑似双栏排版页：{", ".join(f"P{n}" for n in two_col_pages[:20])}，'
                        '脚本按单栏顺序抽取，阅读顺序可能串行，归并时请核对。')

    # 图片索引是否值得生成：全书 0 图，或疑似图片型 PDF（绝大多数页无文本、只剩图片）
    image_only_pdf = (total_pages > 0 and total_images > 0
                      and (len(image_only_pages) + len(blank_pages)) >= max(1, int(total_pages * 0.8)))
    if total_images == 0:
        image_index_needed, image_index_skip_reason = False, '全书无图片'
    elif image_only_pdf:
        image_index_needed, image_index_skip_reason = False, '疑似图片型 PDF（扫描件），需先 OCR'
        warnings.append('疑似图片型 PDF（绝大多数页无文本层）：不生成图片索引，应先 OCR 出文本层再回来转录。')
    else:
        image_index_needed, image_index_skip_reason = True, ''

    draft_header = (
        '<!-- 底稿由 scripts/pdf_extract.py 自动抽取，供章节归并校对使用；'
        '正式产物中删除本注释及所有 <!-- ... --> 标记 -->\n'
        f'<!-- source: {pdf_path.name} | pages: {total_pages} | '
        f'generated: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")} -->\n\n'
    )
    blank_set = set(blank_pages)
    # 逐页读盘拼 draft.md，峰值内存只占一页底稿；空白页只留省略标记，不产生正文
    with open(draft_dir / 'draft.md', 'w', encoding='utf-8') as fh:
        fh.write(draft_header)
        for index in range(1, total_pages + 1):
            if index in blank_set:
                fh.write(f'<!-- page {index} (blank page, omit from manuscript) -->\n\n')
                continue
            page_file = pages_dir / f'p{index:04d}.md'
            content = page_file.read_text(encoding='utf-8').rstrip('\n') if page_file.exists() else ''
            fh.write(f'<!-- page {index} -->\n\n{content}\n')

    elapsed = time.perf_counter() - started
    manifest = {
        'source': str(pdf_path),
        'engine': f'pymupdf {pymupdf.__version__}',
        'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'pages': total_pages,
        'body_font_size': body_size,
        'draft_md': str(draft_dir / 'draft.md'),
        'pages_dir': str(pages_dir),
        'attachments_dir': str(attach_dir),
        'workers': workers,
        'workers_notes': worker_notes,
        'elapsed_seconds': round(elapsed, 2),
        'stats': {
            'chars': total_chars,
            'headings': total_headings,
            'tables': total_tables,
            'images': total_images,
            'blank_pages': blank_pages,
            'image_only_pages': image_only_pages,
            'two_col_pages': two_col_pages,
            'has_images': total_images > 0,
            'image_index_needed': image_index_needed,
            'image_index_skip_reason': image_index_skip_reason,
        },
        'warnings': warnings,
        'removed_repeated_lines': sorted(repeated_text)[:50],
        'skipped_shared_images': len(shared_xrefs),
        'toc': toc,
        'pages_detail': pages_detail,
    }
    manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2)
    (draft_dir / 'extract.json').write_text(manifest_text, encoding='utf-8')
    if args.json_out:
        json_path = Path(args.json_out).expanduser().resolve()
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(manifest_text, encoding='utf-8')

    print(f'已抽取 {total_pages} 页 -> {draft_dir / "draft.md"}')
    print(f'  标题 {total_headings} 个 | 表格 {total_tables} 张 | 图片 {total_images} 张 | 字符 {total_chars}')
    print(f'  图片目录：{attach_dir}')
    print(f'  耗时 {elapsed:.2f}s（{total_pages / elapsed:.1f} 页/秒，并行进程 {workers}）')
    print(f'  图片索引：{"需要" if image_index_needed else "跳过（" + image_index_skip_reason + "）"}'
          f' | 空白页 {len(blank_pages)} 页')
    for note in worker_notes:
        print(f'  · {note}')
    for w in warnings:
        print(f'  ! {w}')
    return 0


if __name__ == '__main__':
    sys.exit(main())