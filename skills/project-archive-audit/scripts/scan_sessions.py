#!/usr/bin/env python3
"""扫描豆包项目总目录与本地会话轨迹，建立「项目文件夹 → 会话 ID」映射。

只读脚本：不重命名、不移动、不修改任何文件。

用法:
    python scripts/scan_sessions.py --root "<项目总目录>" --out scan_result.json
    python scripts/scan_sessions.py --root "<项目总目录>" --sessions "<会话目录>" --out scan_result.json

参数:
    --root      项目总目录，必填；运行开始时向用户确认或使用用户指定的路径，不设默认盘符目录
    --sessions  本地会话目录；省略时按环境变量 DOUBAO_SESSIONS_DIR、skill 安装位置、
                Windows 客户端常见位置依次探测，探测失败会提示由用户提供

说明:
    - 扫描总目录下全部顶层文件夹（含已带归档标注的，新标注为 [已归档]，兼容旧版（已归档））
    - 遍历会话目录下每个会话的 trajectory.jsonl，统计其中出现的 <总目录>\\<文件夹名> 路径次数
    - 一个会话里出现次数最多的文件夹记为该会话的“主归属文件夹”（primary），
      其余只算“次要提及”（secondary），判定时只使用 primary
    - 同时列出同编号、名称相近的关联文件夹，供交叉验证
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ARCHIVED_SUFFIX = "[已归档]"
LEGACY_ARCHIVED_SUFFIXES = ("（已归档）",)
ARCHIVED_SUFFIXES = (ARCHIVED_SUFFIX,) + LEGACY_ARCHIVED_SUFFIXES
PLACEHOLDER_NAMES = {".keep", ".gitkeep", ".gitignore", ".ds_store", "thumbs.db"}
NUMBER_PREFIX = re.compile(r"^(\d+)_")
BACKSLASH_RUN = re.compile(r"\\+")
UNICODE_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")
WORD_CHAR = re.compile(r"\w")
SESSIONS_ENV = "DOUBAO_SESSIONS_DIR"


def candidate_sessions_dirs() -> list[Path]:
    """按优先级列出候选会话目录（只列路径，不保证存在）。"""
    candidates: list[Path] = []
    env_value = os.environ.get(SESSIONS_ENV)
    if env_value:
        candidates.append(Path(env_value))
    # 技能安装在豆包工作区 .user_skills 下时，.sessions 位于工作区同级
    script_dir = Path(__file__).resolve().parent
    for parent in list(script_dir.parents)[:5]:
        candidates.append(parent / ".sessions")
        candidates.append(parent / "workspace" / ".sessions")
    # Windows 豆包客户端常见位置（仅当 LOCALAPPDATA 存在时探测）
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(
            Path(local_app_data) / "Doubao" / "User Data" / "Default" / ".doubao"
            / "agent_mode" / "workspace" / ".sessions"
        )
    unique: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        key = str(path).lower()
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def detect_sessions_dir() -> Path | None:
    for candidate in candidate_sessions_dirs():
        if candidate.is_dir():
            return candidate
    return None


def normalize_text(text: str) -> str:
    """还原 JSON 中的 \\uXXXX 转义，并把双反斜杠、正斜杠统一成单反斜杠，便于路径匹配。"""
    text = UNICODE_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), text)
    unified = text.replace("/", "\\")
    return BACKSLASH_RUN.sub(r"\\", unified)


def match_folders(line: str, prefix_lower: str, names_sorted: list[str]) -> Counter:
    """统计一行文本中各文件夹路径前缀出现的次数。"""
    counts: Counter = Counter()
    low = line.lower()
    start = 0
    while True:
        index = low.find(prefix_lower, start)
        if index < 0:
            break
        start = index + len(prefix_lower)
        after = line[start:]
        for name in names_sorted:
            if after.startswith(name):
                next_char = after[len(name):len(name) + 1]
                if not next_char or not WORD_CHAR.match(next_char):
                    counts[name] += 1
                break
    return counts


def scan_folder_stats(path: Path) -> dict:
    """统计文件夹内文件数量，并判断是否为空壳/仅占位文件。"""
    files = [item for item in path.rglob("*") if item.is_file()]
    file_count = len(files)
    placeholder_only = file_count > 0 and all(
        item.name.lower() in PLACEHOLDER_NAMES for item in files
    )
    return {
        "file_count": file_count,
        "is_shell": file_count == 0 or placeholder_only,
        "placeholder_only": placeholder_only,
    }


def archived_marker(name: str) -> str:
    """返回文件夹名末尾的归档标注（新/旧），没有则返回空字符串。"""
    for suffix in ARCHIVED_SUFFIXES:
        if name.endswith(suffix):
            return suffix
    return ""


def strip_archived(name: str) -> str:
    """去掉归档标注（新 [已归档] 或旧版（已归档））。"""
    marker = archived_marker(name)
    return name[: -len(marker)] if marker else name


def core_name(name: str) -> str:
    """去掉归档标注和 NN_ 编号前缀，用于名称相近判断。"""
    base = strip_archived(name)
    match = NUMBER_PREFIX.match(base)
    return base[match.end():] if match else base


def number_prefix(name: str) -> str:
    match = NUMBER_PREFIX.match(strip_archived(name))
    return match.group(1) if match else ""


def build_related(folders: list[str]) -> dict[str, list[dict]]:
    """列出同编号或名称存在包含关系的其它文件夹。"""
    related: dict[str, list[dict]] = {name: [] for name in folders}
    for i, first in enumerate(folders):
        for second in folders[i + 1:]:
            same_number = bool(number_prefix(first)) and number_prefix(first) == number_prefix(second)
            core_first, core_second = core_name(first), core_name(second)
            similar_name = bool(core_first) and bool(core_second) and (
                core_first in core_second or core_second in core_first
            )
            if not same_number and not similar_name:
                continue
            if same_number and similar_name:
                relation = "同编号+名称相近"
            elif same_number:
                relation = "同编号"
            else:
                relation = "名称相近"
            related[first].append({"name": second, "relation": relation})
            related[second].append({"name": first, "relation": relation})
    return related


def scan(root: Path, sessions_dir: Path) -> dict:
    folder_paths = sorted(
        (item for item in root.iterdir() if item.is_dir()),
        key=lambda item: item.name,
    )
    folder_names = [item.name for item in folder_paths]
    names_sorted = sorted(folder_names, key=len, reverse=True)

    root_norm = str(root).replace("/", "\\").rstrip("\\")
    prefix_lower = (root_norm + "\\").lower()

    # 会话 -> 各文件夹提及次数
    session_counts: dict[str, Counter] = {}
    all_sessions = sorted(
        (item.name for item in sessions_dir.iterdir() if item.is_dir())
    ) if sessions_dir.is_dir() else []
    trajectories_scanned = 0

    for session_id in all_sessions:
        session_dir = sessions_dir / session_id
        counter: Counter = Counter()
        for trajectory in session_dir.rglob("trajectory.jsonl"):
            trajectories_scanned += 1
            try:
                with trajectory.open("r", encoding="utf-8", errors="ignore") as handle:
                    for line in handle:
                        counter.update(match_folders(normalize_text(line), prefix_lower, names_sorted))
            except OSError:
                continue
        if counter:
            session_counts[session_id] = counter

    primary_sessions: dict[str, list[dict]] = {name: [] for name in folder_names}
    secondary_sessions: dict[str, list[dict]] = {name: [] for name in folder_names}
    session_records: list[dict] = []

    for session_id in sorted(session_counts):
        counter = session_counts[session_id]
        ranked = sorted(counter.items(), key=lambda pair: (-pair[1], pair[0]))
        primary_folder = ranked[0][0]
        ambiguous = len(ranked) > 1 and ranked[0][1] == ranked[1][1]
        session_records.append({
            "id": session_id,
            "primary_folder": primary_folder,
            "ambiguous": ambiguous,
            "mentions": {name: count for name, count in ranked},
        })
        for folder, count in ranked:
            if folder == primary_folder:
                primary_sessions[folder].append({"id": session_id, "mentions": count, "ambiguous": ambiguous})
            else:
                secondary_sessions[folder].append({"id": session_id, "mentions": count})

    for name in folder_names:
        primary_sessions[name].sort(key=lambda item: (-item["mentions"], item["id"]))
        secondary_sessions[name].sort(key=lambda item: (-item["mentions"], item["id"]))

    related = build_related(folder_names)

    folders = []
    for path in folder_paths:
        stats = scan_folder_stats(path)
        name = path.name
        marker = archived_marker(name)
        folders.append({
            "name": name,
            "path": str(path),
            "already_archived": bool(marker),
            "archived_marker": marker,
            "file_count": stats["file_count"],
            "is_shell": stats["is_shell"],
            "placeholder_only": stats["placeholder_only"],
            "primary_sessions": primary_sessions[name],
            "secondary_sessions": secondary_sessions[name],
            "related": related[name],
        })

    return {
        "root": str(root),
        "sessions_dir": str(sessions_dir),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "summary": {
            "folders": len(folders),
            "already_archived": sum(1 for item in folders if item["already_archived"]),
            "shell_folders": sum(1 for item in folders if item["is_shell"]),
            "sessions_scanned": len(all_sessions),
            "sessions_mapped": len(session_records),
            "trajectories_scanned": trajectories_scanned,
        },
        "folders": folders,
        "sessions": session_records,
    }


def print_summary(result: dict) -> None:
    summary = result["summary"]
    print(f"项目总目录: {result['root']}")
    print(f"会话目录:   {result['sessions_dir']}")
    print(
        f"扫描完成：{summary['folders']} 个文件夹（已带归档标注 {summary['already_archived']}，"
        f"空壳/占位 {summary['shell_folders']}）；{summary['sessions_scanned']} 个会话 / "
        f"{summary['trajectories_scanned']} 个轨迹文件中 {summary['sessions_mapped']} 个会话有目录映射"
    )
    if summary["trajectories_scanned"] == 0:
        print("警告：未找到任何 trajectory.jsonl，请确认会话目录是否正确；"
              "如目录变体不同，请向用户确认后通过 --sessions 指定。")
    print("-" * 72)
    for item in result["folders"]:
        flags = []
        if item["already_archived"]:
            flags.append("已归档")
        if item["is_shell"]:
            flags.append("仅占位文件" if item["placeholder_only"] else "空目录")
        primary = ",".join(f"{s['id']}({s['mentions']})" for s in item["primary_sessions"]) or "-"
        print(f"{item['name']} | 文件 {item['file_count']} | 主会话 {len(item['primary_sessions'])}: {primary}")
        if flags:
            print(f"    标记: {'、'.join(flags)}")
        if item["related"]:
            text = "、".join(f"{r['name']}（{r['relation']}）" for r in item["related"])
            print(f"    关联: {text}")


def main() -> int:
    parser = argparse.ArgumentParser(description="扫描项目总目录与会话轨迹，输出文件夹到会话的映射（只读）")
    parser.add_argument("--root", required=True, help="项目总目录（必填；由用户指定或在运行开始时向用户确认）")
    parser.add_argument(
        "--sessions",
        help="本地会话目录；省略时自动探测，也可用环境变量 DOUBAO_SESSIONS_DIR 指定",
    )
    parser.add_argument("--out", help="结果 JSON 输出路径；省略则打印到标准输出")
    args = parser.parse_args()

    if not args.root.strip():
        print("未提供项目总目录，请在运行开始时向用户询问后通过 --root 指定。", file=sys.stderr)
        return 1
    root = Path(args.root).expanduser()
    if not root.is_absolute():
        root = root.resolve()

    if args.sessions:
        sessions_dir = Path(args.sessions).expanduser()
    else:
        detected = detect_sessions_dir()
        if detected is None:
            tried = "\n".join(f"  - {path}" for path in candidate_sessions_dirs()) or "  （无候选路径）"
            print(
                "无法自动定位豆包会话目录。请向用户询问本地会话目录后通过 --sessions 指定，"
                "或设置环境变量 DOUBAO_SESSIONS_DIR。\n已尝试：\n" + tried,
                file=sys.stderr,
            )
            return 1
        sessions_dir = detected

    if not root.is_dir():
        print(f"项目总目录不存在: {root}", file=sys.stderr)
        return 1
    if not sessions_dir.is_dir():
        print(f"会话目录不存在: {sessions_dir}", file=sys.stderr)
        return 1

    result = scan(root, sessions_dir)

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print_summary(result)
        print(f"\n已写入: {out_path}")
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())