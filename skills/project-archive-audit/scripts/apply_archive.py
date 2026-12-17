#!/usr/bin/env python3
"""按决策文件执行项目归档改名，并输出核对报告。

只做一件事：把决策为 archive 的文件夹改名为“原名[已归档]”。
不移动、不复制、不修改文件夹内的任何文件，幂等（已带归档标注的跳过；兼容旧版“（已归档）”标注）。

用法:
    python scripts/apply_archive.py decisions.json --dry-run
    python scripts/apply_archive.py decisions.json --report archive-report.md
    python scripts/apply_archive.py decisions.json --root "<项目总目录>"

项目总目录取 --root 参数或决策文件的 root 字段，两者都没有时脚本报错并提示向用户确认，不使用写死的默认目录。

决策文件（JSON，UTF-8）:
    {
      "root": "<项目总目录绝对路径>",
      "decisions": [
        {"folder": "01_示例项目", "action": "archive", "reason": "会话不可用", "evidence": ["384..."]},
        {"folder": "02_示例活跃项目", "action": "keep", "reason": "项目仍活跃"},
        {"folder": "03_示例残留目录", "action": "manual", "reason": "仅剩占位文件，疑似历史残留"}
      ]
    }

action 取值:
    archive  已确认已归档 → 改名为“原名[已归档]”（必须填写 reason 与 evidence）
    keep     保持原名（活跃项目 / 无项目绑定）
    manual   待人工确认，不改名
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ARCHIVED_SUFFIX = "[已归档]"
LEGACY_ARCHIVED_SUFFIXES = ("（已归档）",)
ARCHIVED_SUFFIXES = (ARCHIVED_SUFFIX,) + LEGACY_ARCHIVED_SUFFIXES
PLACEHOLDER_NAMES = {".keep", ".gitkeep", ".gitignore", ".ds_store", "thumbs.db"}
VALID_ACTIONS = {"archive", "keep", "manual"}
PLACEHOLDER_ROOT = "<项目总目录绝对路径>"


def archived_marker(name: str) -> str:
    """返回文件夹名末尾的归档标注（新/旧），没有则返回空字符串。"""
    for suffix in ARCHIVED_SUFFIXES:
        if name.endswith(suffix):
            return suffix
    return ""


def count_files(path: Path) -> int:
    return sum(1 for item in path.rglob("*") if item.is_file())


def placeholder_names(path: Path) -> list[str]:
    return sorted({
        item.name for item in path.rglob("*")
        if item.is_file() and item.name.lower() in PLACEHOLDER_NAMES
    })


def is_placeholder_only(path: Path) -> tuple[bool, int]:
    """返回 (是否仅占位文件, 文件总数)。"""
    files = [item for item in path.rglob("*") if item.is_file()]
    placeholder_only = len(files) > 0 and all(
        item.name.lower() in PLACEHOLDER_NAMES for item in files
    )
    return placeholder_only, len(files)


def normalize_evidence(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value)]


def load_decisions(path: Path) -> tuple[str | None, list[dict]]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("决策文件顶层必须是 JSON 对象")
    raw = data.get("decisions")
    if not isinstance(raw, list):
        raise ValueError("决策文件缺少 decisions 数组")
    return data.get("root"), raw


def validate_entries(raw: list[dict]) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw, start=1):
        if not isinstance(entry, dict):
            errors.append(f"第 {index} 条不是对象")
            continue
        folder = str(entry.get("folder") or "").strip()
        action = str(entry.get("action") or "").strip()
        if not folder:
            errors.append(f"第 {index} 条缺少 folder")
            continue
        if folder in seen:
            errors.append(f"第 {index} 条 folder 重复: {folder}")
        seen.add(folder)
        if action not in VALID_ACTIONS:
            errors.append(f"第 {index} 条 action 非法（只允许 archive/keep/manual）: {action or '(空)'}")
        if action == "archive":
            if not str(entry.get("reason") or "").strip():
                errors.append(f"第 {index} 条 archive 缺少 reason: {folder}")
            if not normalize_evidence(entry.get("evidence")):
                errors.append(f"第 {index} 条 archive 缺少 evidence: {folder}")
    return errors


def escape_cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render_report(result: dict, root: Path, dry_run: bool) -> str:
    lines: list[str] = []
    mode = "演练（未改动任何文件夹）" if dry_run else "正式执行"
    lines.append("# 项目归档梳理报告")
    lines.append("")
    lines.append(f"- 根目录：`{root}`")
    lines.append(f"- 执行时间：{result['executed_at']}")
    lines.append(f"- 执行模式：{mode}")
    lines.append("")

    renamed = result["renamed"]
    renamed_title = "拟改名（演练，未执行）" if dry_run else "已改名"
    lines.append(f"## 一、{renamed_title}（{len(renamed)}）")
    lines.append("")
    if renamed:
        lines.append("| 原文件夹名 | 新文件夹名 | 判定依据 | 证据 |")
        lines.append("|---|---|---|---|")
        for item in renamed:
            lines.append(
                f"| {escape_cell(item['old'])} | {escape_cell(item['new'])} | "
                f"{escape_cell(item['reason'])} | {escape_cell('、'.join(item['evidence']))} |"
            )
    else:
        lines.append("无。")
    lines.append("")

    kept = result["kept"]
    lines.append(f"## 二、未处理（{len(kept)}）")
    lines.append("")
    if kept:
        lines.append("| 文件夹 | 原因 |")
        lines.append("|---|---|")
        for item in kept:
            lines.append(f"| {escape_cell(item['folder'])} | {escape_cell(item['reason'])} |")
    else:
        lines.append("无。")
    lines.append("")

    manual = result["manual"]
    lines.append(f"## 三、待人工确认（{len(manual)}）")
    lines.append("")
    if manual:
        lines.append("| 文件夹 | 原因 |")
        lines.append("|---|---|")
        for item in manual:
            lines.append(f"| {escape_cell(item['folder'])} | {escape_cell(item['reason'])} |")
    else:
        lines.append("无。")
    lines.append("")

    skipped = result["skipped"]
    lines.append(f"## 四、已跳过（{len(skipped)}）")
    lines.append("")
    if skipped:
        for item in skipped:
            lines.append(f"- {item['folder']}：{item['note']}")
    else:
        lines.append("无。")
    lines.append("")

    changed = len(renamed) if not dry_run else 0
    verified = all(item.get("verified", False) for item in renamed) if renamed else True
    lines.append("## 五、改动校验")
    lines.append("")
    lines.append(f"- 改名文件夹数：{changed}")
    lines.append(f"- 全部改名后内部文件数一致：{'是' if verified else '否（见异常清单）'}")
    lines.append("- 未移动、未复制、未修改任何文件内容与位置")
    failures = result.get("failures") or []
    if failures:
        lines.append("")
        lines.append("异常：")
        for item in failures:
            lines.append(f"- {item}")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="按决策文件执行项目归档改名并输出报告")
    parser.add_argument("decisions", help="decisions.json 路径")
    parser.add_argument("--root", help="覆盖决策文件中的项目总目录")
    parser.add_argument("--dry-run", action="store_true", help="只校验和预览，不实际改名")
    parser.add_argument("--report", help="把 Markdown 报告写入指定文件")
    args = parser.parse_args()

    decisions_path = Path(args.decisions)
    if not decisions_path.is_file():
        print(f"决策文件不存在: {decisions_path}", file=sys.stderr)
        return 1

    try:
        root_text, raw_entries = load_decisions(decisions_path)
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"决策文件解析失败: {exc}", file=sys.stderr)
        return 1

    root_text = str(args.root or root_text or "").strip()
    if not root_text or root_text == PLACEHOLDER_ROOT or (root_text.startswith("<") and root_text.endswith(">")):
        print(
            "未提供项目总目录：请通过 --root 指定，或在决策文件的 root 字段填写实际路径"
            "（无法自行获取时，在运行开始时向用户询问）。",
            file=sys.stderr,
        )
        return 1
    root = Path(root_text).expanduser()
    if not root.is_absolute():
        root = root.resolve()
    if not root.is_dir():
        print(f"项目总目录不存在: {root}", file=sys.stderr)
        return 1

    errors = validate_entries(raw_entries)
    if errors:
        print("决策文件校验失败，未执行任何改动：", file=sys.stderr)
        for error in errors:
            print(f"  x {error}", file=sys.stderr)
        return 1

    result: dict = {
        "executed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "renamed": [],
        "kept": [],
        "manual": [],
        "skipped": [],
        "failures": [],
    }
    decided: set[str] = set()

    for entry in raw_entries:
        folder = str(entry.get("folder")).strip()
        action = str(entry.get("action")).strip()
        reason = str(entry.get("reason") or "").strip()
        evidence = normalize_evidence(entry.get("evidence"))
        decided.add(folder)

        source = root / folder
        marker = archived_marker(folder)
        base_name = folder[: -len(marker)] if marker else folder

        # 幂等：决策直接写了带归档标注的现名
        if marker and source.is_dir():
            if marker == ARCHIVED_SUFFIX:
                note = "名称已含 [已归档] 标注，跳过"
            else:
                note = f"名称仍为旧版标注 {marker}，跳过（不自动迁移为新标注）"
            result["skipped"].append({"folder": folder, "note": note})
            continue

        # 幂等：上次已改过名（新标注或旧版标注），本次决策仍写原名
        if not source.exists():
            archived_source = None
            for suffix in ARCHIVED_SUFFIXES:
                candidate = root / (base_name + suffix)
                if candidate.is_dir():
                    archived_source = candidate
                    break
            if action == "archive" and archived_source is not None:
                result["skipped"].append({
                    "folder": folder,
                    "note": f"已存在 {archived_source.name}，视为已改名，跳过",
                })
            else:
                result["manual"].append({
                    "folder": folder,
                    "reason": "总目录下未找到该文件夹（可能已改名或名称有误），未处理",
                })
            continue

        if not source.is_dir():
            result["manual"].append({"folder": folder, "reason": "同名路径不是文件夹，未处理"})
            continue

        if action == "keep":
            result["kept"].append({"folder": folder, "reason": reason or "保持原名"})
            continue

        if action == "manual":
            result["manual"].append({"folder": folder, "reason": reason or "待人工确认"})
            continue

        # action == archive：交叉验证未通过的一律不自动改名
        placeholder_only, file_total = is_placeholder_only(source)
        if file_total == 0 or placeholder_only:
            detail = "空目录" if file_total == 0 else "仅含占位文件（" + "、".join(placeholder_names(source)) + "）"
            result["manual"].append({
                "folder": folder,
                "reason": f"空壳/历史残留：{detail}，不自动改名，请人工确认",
            })
            continue

        target = root / (base_name + ARCHIVED_SUFFIX)
        if target.exists():
            result["manual"].append({
                "folder": folder,
                "reason": f"目标名称已存在（{target.name}），未改名",
            })
            continue
        legacy_target = root / (base_name + LEGACY_ARCHIVED_SUFFIXES[0])
        if legacy_target.exists():
            result["manual"].append({
                "folder": folder,
                "reason": f"已存在旧版归档标注目录（{legacy_target.name}），未改名；如需统一为 [已归档] 请人工处理",
            })
            continue

        files_before = count_files(source)

        if args.dry_run:
            result["renamed"].append({
                "old": folder,
                "new": target.name,
                "reason": reason,
                "evidence": evidence,
                "verified": True,
            })
            continue

        try:
            source.rename(target)
        except OSError as exc:
            result["manual"].append({"folder": folder, "reason": f"重命名失败: {exc}"})
            result["failures"].append(f"{folder}: 重命名失败 {exc}")
            continue

        files_after = count_files(target) if target.is_dir() else -1
        verified = target.is_dir() and not source.exists() and files_before == files_after
        if not verified:
            result["failures"].append(
                f"{folder}: 改名后校验异常（改名前 {files_before} 个文件，改名后 {files_after} 个）"
            )
        result["renamed"].append({
            "old": folder,
            "new": target.name,
            "reason": reason,
            "evidence": evidence,
            "verified": verified,
        })

    # 扫描总目录下未出现在决策文件里的文件夹
    for item in sorted(root.iterdir(), key=lambda p: p.name):
        if not item.is_dir():
            continue
        if item.name in decided or archived_marker(item.name):
            continue
        result["kept"].append({"folder": item.name, "reason": "决策文件未覆盖（未决策，未改动）"})

    report = render_report(result, root, args.dry_run)
    print(report)

    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(report, encoding="utf-8")
        print(f"报告已写入: {report_path}")

    return 1 if result["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())