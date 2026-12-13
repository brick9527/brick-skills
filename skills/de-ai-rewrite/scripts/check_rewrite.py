#!/usr/bin/env python3
"""机械核对“去 AI 味”改写结果。

用法:
    python scripts/check_rewrite.py 原文.txt 改后.txt
    python scripts/check_rewrite.py 原文.txt 改后.txt --strict

检查项:
    1. 改动率：按去空白后的字符序列计算，超过 40% 提示停手
    2. 禁用词：第 2 节点名的过渡句、表态语、升华句、评价词是否残留
    3. 句长均匀：连续三句长度接近时提示打散

脚本只做机械核对，不替代 SKILL.md 第 5 节的判断。
退出码：0 正常；--strict 下发现问题返回 1；文件或参数错误返回 2。
"""

from __future__ import annotations

import argparse
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

CHANGE_LIMIT = 0.40
UNIFORM_WINDOW = 3
UNIFORM_TOLERANCE = 2
MIN_SENTENCE_LENGTH = 8
MAX_ITEMS_PER_GROUP = 5

BANNED_GROUPS: dict[str, list[str]] = {
    '空过渡': ['下面就是答案', '这要从', '接下来我想说的是', '下面这些文字'],
    '表态插入语': ['说实话', '坦白讲', '客观地说', '不得不说', '值得一提的是', '某种意义上', '需要指出的是'],
    '段尾升华': ['这背后是', '这不仅仅是', '正是这种'],
    '评价代替事实': ['令人动容', '令人震撼', '意义重大', '影响深远', '令人振奋', '可圈可点'],
}


def normalize(text: str) -> str:
    """去掉空白，只保留有内容的字符。"""
    return re.sub(r'\s+', '', text)


def change_ratio(original: str, rewritten: str) -> float:
    """按字符序列计算改动率，1 表示完全不同。"""
    left, right = normalize(original), normalize(rewritten)
    if not left and not right:
        return 0.0
    similarity = SequenceMatcher(None, left, right, autojunk=False).ratio()
    return 1 - similarity


def find_banned(text: str) -> list[tuple[str, str, int, str]]:
    """返回 (类别, 词, 行号, 上下文) 列表。"""
    hits: list[tuple[str, str, int, str]] = []
    lines = text.splitlines()
    for category, phrases in BANNED_GROUPS.items():
        for phrase in phrases:
            for line_number, line in enumerate(lines, start=1):
                start = line.find(phrase)
                while start != -1:
                    left = max(0, start - 10)
                    right = min(len(line), start + len(phrase) + 10)
                    context = line[left:right].strip()
                    hits.append((category, phrase, line_number, context))
                    start = line.find(phrase, start + len(phrase))
    return hits


def split_sentences(text: str) -> list[str]:
    parts = re.split(r'[。！？!?；;\n]+', text)
    return [part.strip() for part in parts if len(part.strip()) >= MIN_SENTENCE_LENGTH]


def find_uniform_runs(text: str) -> list[str]:
    """找出连续三句长度接近的片段。"""
    sentences = split_sentences(text)
    runs: list[str] = []
    for index in range(len(sentences) - UNIFORM_WINDOW + 1):
        window = sentences[index:index + UNIFORM_WINDOW]
        lengths = [len(item) for item in window]
        if max(lengths) - min(lengths) <= UNIFORM_TOLERANCE:
            snippet = ' / '.join(item[:12] for item in window)
            runs.append(f'第 {index + 1}-{index + UNIFORM_WINDOW} 句：{snippet}')
    return runs


def report(original: str, rewritten: str) -> tuple[list[str], list[str]]:
    """返回 (提示项, 说明项)。"""
    notices: list[str] = []
    facts: list[str] = []

    original_length = len(normalize(original))
    rewritten_length = len(normalize(rewritten))
    ratio = change_ratio(original, rewritten)

    facts.append(f'原文 {original_length} 字，改后 {rewritten_length} 字，改动率 {ratio:.1%}')
    if ratio > CHANGE_LIMIT:
        notices.append(f'改动率 {ratio:.1%} 超过 {CHANGE_LIMIT:.0%}：停手，重读原文，只改确有问题的段')

    if original_length and rewritten_length:
        delta = (rewritten_length - original_length) / original_length
        facts.append(f'字数变化 {delta:+.1%}')
        if delta < -0.30:
            notices.append(f'字数减少 {-delta:.1%}：检查是否删掉了事实性细节')

    hits = find_banned(rewritten)
    if hits:
        notices.append(f'改后仍残留 {len(hits)} 处禁用词：')
        for category, phrase, line_number, context in hits[:MAX_ITEMS_PER_GROUP * len(BANNED_GROUPS)]:
            notices.append(f'    [{category}] 第 {line_number} 行 “{phrase}” —— …{context}…')

    uniform_runs = find_uniform_runs(rewritten)
    if uniform_runs:
        notices.append(f'连续三句长度接近 {len(uniform_runs)} 处：打散句子长短')
        for run in uniform_runs[:MAX_ITEMS_PER_GROUP]:
            notices.append(f'    {run}')

    return notices, facts


def read_text(path: str) -> str:
    return Path(path).read_text(encoding='utf-8')


def main() -> int:
    parser = argparse.ArgumentParser(description='核对去 AI 味改写结果')
    parser.add_argument('original', help='原文文件（UTF-8）')
    parser.add_argument('rewritten', help='改后文件（UTF-8）')
    parser.add_argument('--strict', action='store_true', help='发现问题时返回非零退出码')
    args = parser.parse_args()

    try:
        original = read_text(args.original)
        rewritten = read_text(args.rewritten)
    except OSError as exc:
        print(f'读取失败: {exc}')
        return 2

    notices, facts = report(original, rewritten)

    print('核对结果')
    print('-' * 40)
    for fact in facts:
        print(f'  {fact}')

    if notices:
        print('\n提示')
        print('-' * 40)
        for notice in notices:
            print(f'  {notice}')
    else:
        print('\n未发现机械性问题；仍需按 SKILL.md 第 5 节做人工判断')

    if args.strict and notices:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
