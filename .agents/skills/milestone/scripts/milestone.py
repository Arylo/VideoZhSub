#!/usr/bin/env python3
"""Create, update, and validate VideoZhSub release milestones."""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR.parents[1]))

from ticket_core import (  # noqa: E402
    MILESTONE_SECTIONS,
    MILESTONE_STATUSES,
    PLAN_RE,
    PLAN_SECTIONS,
    VERSION_RE,
    TicketError,
    _append_section_entry,
    _clean_agent,
    _clean_source,
    _clean_title,
    _clean_version,
    _comment_markdown,
    _current_plan,
    _has_comment_header,
    _locked,
    _metadata,
    _milestone_dir,
    _milestone_path,
    _milestone_rel,
    _parse_sections,
    _plan_sections,
    _read,
    _reject_placeholder_tokens,
    _render_template,
    _replace_metadata,
    _replace_section_body,
    _refresh_ticket_list,
    _require_text,
    _restore_ticket_list,
    _ticket_list_snapshot,
    _ticket_numbers,
    _ticket_path,
    _validate_plan_document,
    _validate_ticket,
    _version_link,
    _version_name,
    _with_status_transition,
    _write_atomic,
    git_context,
)

ROOT = Path(__file__).resolve().parents[4]

def _milestone_versions(root: Path) -> list[str]:
    base = root / "docs" / "milestones"
    if not base.is_dir():
        return []
    versions: list[str] = []
    for entry in base.iterdir():
        if entry.is_dir() and VERSION_RE.fullmatch(entry.name):
            versions.append(entry.name)

    def sort_key(value: str) -> tuple[int, ...]:
        return tuple(int(part) for part in value[1:].split("."))

    return sorted(versions, key=sort_key)


def _milestone_entries(root: Path, version: str) -> list[tuple[int, str]]:
    entries: list[tuple[int, str]] = []
    for number in _ticket_numbers(root):
        text = _read(_ticket_path(root, number))
        if _version_name(_metadata(text, "目标版本")) != version:
            continue
        first = text.splitlines()[0] if text else ""
        match = re.match(r"^# VZS-[1-9]\d* (.+)$", first)
        if not match:
            raise TicketError(f"VZS-{number}: 无法读取工单标题")
        entries.append((number, match.group(1).strip()))
    return entries


def _milestone_table(entries: list[tuple[int, str]]) -> str:
    if not entries:
        return "无。"
    return "\n".join(
        f"- [VZS-{number}](../../tickets/VZS-{number}/TICKET.md)：{title}"
        for number, title in entries
    )


def _milestone_plan_numbers(directory: Path) -> list[int]:
    plan_dir = directory / "plan"
    if not plan_dir.exists():
        return []
    if not plan_dir.is_dir():
        raise TicketError("plan 必须是目录")
    numbers: list[int] = []
    for entry in sorted(plan_dir.iterdir()):
        match = PLAN_RE.fullmatch(entry.name)
        if not match or not entry.is_file():
            raise TicketError(f"plan 目录有不允许的文件：{entry.name}")
        numbers.append(int(match.group(1)))
    if not numbers:
        raise TicketError("plan/ 目录为空")
    if numbers != list(range(1, max(numbers) + 1)):
        raise TicketError("计划编号必须从 PLAN-1 起连续递增")
    return numbers


def _validate_milestone(root: Path, version: str) -> None:
    version = _clean_version(version)
    directory = _milestone_dir(root, version)
    if not directory.is_dir():
        raise TicketError(f"里程碑目录不存在：{_milestone_rel(version)}")
    names = {entry.name for entry in directory.iterdir()}
    if "MILESTONE.md" not in names or not (directory / "MILESTONE.md").is_file():
        raise TicketError("缺少 MILESTONE.md")
    text = _read(directory / "MILESTONE.md")
    _reject_placeholder_tokens(text, "MILESTONE.md", skill="milestone")
    lines = text.splitlines()
    if not lines or lines[0] != f"# {version} 里程碑":
        raise TicketError(f"里程碑标题必须是 # {version} 里程碑")
    status = _metadata(text, "状态")
    if status not in MILESTONE_STATUSES:
        raise TicketError(f"未知里程碑状态：{status}")
    current_number = _current_plan(_metadata(text, "当前计划"))
    if "CHANGELOG.md" in names and not (directory / "CHANGELOG.md").is_file():
        raise TicketError("CHANGELOG.md 必须是文件")
    unexpected = names - {"MILESTONE.md", "CHANGELOG.md", "plan"}
    if unexpected:
        raise TicketError(
            "里程碑目录只允许 MILESTONE.md、CHANGELOG.md 与 plan/：" + "、".join(sorted(unexpected))
        )
    plan_numbers = _milestone_plan_numbers(directory)
    plan_dir = directory / "plan"
    for plan_number in plan_numbers:
        plan_text = _read(plan_dir / f"PLAN-{plan_number}.md")
        # 已发布版本的历史计划保留原文，不追改旧格式。
        if status == "Released" and not plan_text.startswith("# PLAN-"):
            continue
        _validate_plan_document(plan_dir, plan_number, plan_text)
    if current_number is None:
        if plan_numbers:
            raise TicketError("已有计划但「当前计划」仍是 无")
        if status != "ToDo":
            raise TicketError(f"状态 {status} 需要当前计划")
    else:
        if current_number not in plan_numbers:
            raise TicketError(f"当前计划 PLAN-{current_number} 不存在")
        if current_number != max(plan_numbers):
            raise TicketError("「当前计划」必须指向最新计划")
    sections = _parse_sections(text, MILESTONE_SECTIONS, stop_at_comments=False)
    entries = _milestone_entries(root, version)
    expected = _milestone_table(entries)
    if sections["工单"] != expected:
        raise TicketError(
            f"「工单」清单与目标版本不一致；运行 milestone.py sync {version}"
        )
    if status == "Released":
        unfinished = []
        for number, _title in entries:
            ticket_status = _metadata(_read(_ticket_path(root, number)), "状态")
            if ticket_status != "Done":
                unfinished.append(f"VZS-{number}（{ticket_status}）")
        if unfinished:
            raise TicketError("Released 里程碑的工单必须全部为 Done：" + "、".join(unfinished))
    comments = sections["Comments"]
    if not _has_comment_header(comments):
        raise TicketError("Comments 缺少标准评论头")


def check_milestones(root: Path) -> list[str]:
    errors: list[str] = []
    base = root / "docs" / "milestones"
    if not base.is_dir():
        return ["docs/milestones: 目录不存在"]
    if not (base / "AGENTS.md").is_file():
        errors.append("docs/milestones/AGENTS.md: 文件不存在")
    versions: list[str] = []
    for entry in sorted(base.iterdir(), key=lambda item: item.name):
        if entry.name == "AGENTS.md":
            if not entry.is_file():
                errors.append("docs/milestones/AGENTS.md: 必须是文件")
            continue
        if not VERSION_RE.fullmatch(entry.name) or not entry.is_dir():
            errors.append(
                f"docs/milestones/{entry.name}: 只允许 AGENTS.md 与 vX.Y.Z/ 目录"
            )
            continue
        versions.append(entry.name)
    for version in versions:
        try:
            _validate_milestone(root, version)
        except (TicketError, OSError, ValueError) as exc:
            errors.append(f"{_milestone_rel(version)}: {exc}")
    return errors


def _refresh_milestone_tickets(root: Path, version: str) -> Path:
    path = _milestone_path(root, version)
    old_text = _read(path)
    new_text = _replace_section_body(
        old_text, "工单", _milestone_table(_milestone_entries(root, version))
    )
    if new_text == old_text:
        _validate_milestone(root, version)
        return path
    _write_atomic(path, new_text)
    try:
        _validate_milestone(root, version)
    except BaseException:
        _write_atomic(path, old_text)
        raise
    return path


def _commit_milestone(root: Path, version: str, path: Path, old_text: str, new_text: str) -> None:
    list_snapshot = _ticket_list_snapshot(root)
    try:
        _write_atomic(path, new_text)
        _validate_milestone(root, version)
        _refresh_ticket_list(root)
    except BaseException:
        _write_atomic(path, old_text)
        _restore_ticket_list(root, list_snapshot)
        raise


def new_milestone(
    root: Path,
    version: str,
    source: str,
    agent: str,
    content: str | None = None,
) -> Path:
    root = Path(root)
    version = _clean_version(version)
    source = _clean_source(source)
    agent = _clean_agent(agent)
    content = _require_text(content if content is not None else "创建里程碑。", "建立说明")
    with _locked(root):
        directory = _milestone_dir(root, version)
        if directory.exists():
            raise TicketError(f"里程碑已存在：{_milestone_rel(version)}/MILESTONE.md")
        ctx = git_context(root)
        entries = _milestone_entries(root, version)
        text = _render_template(
            "MILESTONE.md",
            {
                "<版本>": version,
                "<状态>": "ToDo",
                "<当前计划>": "无",
                "<工单>": _milestone_table(entries),
                "<评论>": _comment_markdown(ctx, source, agent, content).rstrip("\n"),
            },
            skill="milestone",
        )
        _reject_placeholder_tokens(text, "MILESTONE.md", skill="milestone")
        directory.mkdir(parents=True, exist_ok=False)
        list_snapshot = _ticket_list_snapshot(root)
        try:
            _write_atomic(directory / "MILESTONE.md", text)
            _validate_milestone(root, version)
            _refresh_ticket_list(root)
        except BaseException:
            _restore_ticket_list(root, list_snapshot)
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return directory / "MILESTONE.md"


def add_milestone_plan(
    root: Path, version: str, title: str, body: str, source: str, agent: str
) -> Path:
    root = Path(root)
    version = _clean_version(version)
    title = _clean_title(title)
    source = _clean_source(source)
    agent = _clean_agent(agent)
    sections = _plan_sections(body)
    with _locked(root):
        _validate_milestone(root, version)
        directory = _milestone_dir(root, version)
        path = _milestone_path(root, version)
        old_text = _read(path)
        if _metadata(old_text, "状态") == "Released":
            raise TicketError("已 Released 的里程碑不能新增计划")
        plan_dir = directory / "plan"
        had_plan_dir = plan_dir.exists()
        next_number = max(_milestone_plan_numbers(directory), default=0) + 1
        plan_path = plan_dir / f"PLAN-{next_number}.md"
        replaced = (
            "无"
            if next_number == 1
            else f"[PLAN-{next_number - 1}](PLAN-{next_number - 1}.md)"
        )
        ctx = git_context(root)
        values = {
            "<编号>": str(next_number),
            "<标题>": title,
            "<制定时间>": ctx["time"],
            "<Git 基线>": ctx["baseline"],
            "<工作区>": ctx["workspace"],
            "<替代计划>": replaced,
        }
        for heading in PLAN_SECTIONS:
            values[f"<{heading}>"] = sections[heading]
        plan_text = _render_template("PLAN.md", values, skill="ticket")
        _reject_placeholder_tokens(plan_text, "PLAN.md")
        new_current = f"[PLAN-{next_number}](plan/PLAN-{next_number}.md)"
        new_text = _replace_metadata(old_text, "当前计划", new_current)
        if next_number == 1:
            comment = f"新增当前计划：[PLAN-{next_number}](plan/PLAN-{next_number}.md)。"
        else:
            comment = (
                f"新增当前计划：[PLAN-{next_number}](plan/PLAN-{next_number}.md)，"
                f"替代 [PLAN-{next_number - 1}](plan/PLAN-{next_number - 1}.md)。"
                "变化与依据见新计划。"
            )
        new_text = _append_section_entry(
            new_text, "Comments", _comment_markdown(ctx, source, agent, comment)
        )
        _write_atomic(plan_path, plan_text)
        try:
            _commit_milestone(root, version, path, old_text, new_text)
        except BaseException:
            try:
                plan_path.unlink()
            except FileNotFoundError:
                pass
            if not had_plan_dir:
                try:
                    plan_dir.rmdir()
                except OSError:
                    pass
            raise
        return plan_path


def _prepare_release_ticket_changes(
    root: Path, version: str, content: str, source: str, agent: str, ctx: dict[str, str]
) -> list[tuple[int, Path, str, str]]:
    changes: list[tuple[int, Path, str, str]] = []
    blocked: list[str] = []
    for number, _title in _milestone_entries(root, version):
        _validate_ticket(root, number)
        path = _ticket_path(root, number)
        old_text = _read(path)
        current = _metadata(old_text, "状态")
        if current == "Done":
            continue
        if current != "Ready to Release":
            blocked.append(f"VZS-{number}（{current}）")
            continue
        ticket_content = (
            f"随里程碑 {_version_link(version)} 发布转为 `Done`。\n\n"
            f"发布依据：{content}"
        )
        new_text = _with_status_transition(
            old_text, "Done", ticket_content, source, agent, ctx
        )
        changes.append((number, path, old_text, new_text))
    if blocked:
        raise TicketError(
            "以下工单未达到 Ready to Release，不能发布该版本：" + "、".join(blocked)
        )
    return changes


def _commit_milestone_release(
    root: Path,
    version: str,
    path: Path,
    old_text: str,
    new_text: str,
    changes: list[tuple[int, Path, str, str]],
) -> None:
    snapshots = [(path, old_text)] + [
        (ticket_path, old_ticket_text)
        for _number, ticket_path, old_ticket_text, _new_ticket_text in changes
    ]
    list_snapshot = _ticket_list_snapshot(root)
    try:
        for _number, ticket_path, _old_ticket_text, new_ticket_text in changes:
            _write_atomic(ticket_path, new_ticket_text)
        _write_atomic(path, new_text)
        _validate_milestone(root, version)
        for number, _ticket_path, _old_ticket_text, _new_ticket_text in changes:
            _validate_ticket(root, number)
        _refresh_ticket_list(root)
    except BaseException:
        for snapshot_path, snapshot_text in reversed(snapshots):
            _write_atomic(snapshot_path, snapshot_text)
        _restore_ticket_list(root, list_snapshot)
        raise


def change_milestone_status(
    root: Path, version: str, target: str, content: str, source: str, agent: str
) -> Path:
    root = Path(root)
    version = _clean_version(version)
    if target not in MILESTONE_STATUSES:
        raise TicketError("里程碑状态必须是：" + "、".join(MILESTONE_STATUSES))
    source = _clean_source(source)
    agent = _clean_agent(agent)
    content = _require_text(content, "状态说明")
    with _locked(root):
        _validate_milestone(root, version)
        path = _milestone_path(root, version)
        old_text = _read(path)
        current = _metadata(old_text, "状态")
        if target == current:
            raise TicketError(f"里程碑状态已经是 {target}，不能原地流转")
        old_index = MILESTONE_STATUSES.index(current)
        new_index = MILESTONE_STATUSES.index(target)
        if new_index > old_index + 1:
            raise TicketError(
                f"里程碑状态不能从 {current} 跳到 {target}，"
                f"应先进入 {MILESTONE_STATUSES[old_index + 1]}"
            )
        if target != "ToDo" and _current_plan(_metadata(old_text, "当前计划")) is None:
            raise TicketError(f"进入 {target} 前必须有当前计划")
        ctx = git_context(root)
        ticket_changes: list[tuple[int, Path, str, str]] = []
        comment_content = content
        if target == "Released":
            ticket_changes = _prepare_release_ticket_changes(
                root, version, content, source, agent, ctx
            )
            if ticket_changes:
                numbers = "、".join(
                    f"VZS-{number}"
                    for number, _ticket_path, _old_ticket_text, _new_ticket_text in ticket_changes
                )
                comment_content = f"{content}\n\n发布联动：{numbers} 转为 `Done`。"
        new_text = _replace_metadata(old_text, "状态", target)
        comment_text = f"状态流转：\x60{current}\x60 → \x60{target}\x60。\n\n{comment_content}"
        new_text = _append_section_entry(
            new_text,
            "Comments",
            _comment_markdown(ctx, source, agent, comment_text),
        )
        if target == "Released":
            _commit_milestone_release(
                root, version, path, old_text, new_text, ticket_changes
            )
        else:
            _commit_milestone(root, version, path, old_text, new_text)
        return path


def sync_milestones(root: Path, version: str | None = None) -> list[Path]:
    root = Path(root)
    with _locked(root):
        if version is not None:
            versions = [_clean_version(version)]
            if not _milestone_path(root, versions[0]).is_file():
                raise TicketError(f"里程碑不存在：{_milestone_rel(versions[0])}/MILESTONE.md")
        else:
            versions = _milestone_versions(root)
        snapshots = {item: _read(_milestone_path(root, item)) for item in versions}
        paths: list[Path] = []
        try:
            for item in versions:
                paths.append(_refresh_milestone_tickets(root, item))
        except BaseException:
            for item, old_text in snapshots.items():
                _write_atomic(_milestone_path(root, item), old_text)
            raise
        return paths


def list_milestones(root: Path) -> str:
    root = Path(root)
    lines = ["| 里程碑 | 状态 | 当前计划 | 工单 |", "| --- | --- | --- | --- |"]
    for version in _milestone_versions(root):
        path = _milestone_path(root, version)
        try:
            text = _read(path)
        except OSError as exc:
            raise TicketError(f"无法读取 {_milestone_rel(version)}/MILESTONE.md：{exc}") from exc
        status = _metadata(text, "状态")
        entries = _milestone_entries(root, version)
        plan = _current_plan(_metadata(text, "当前计划"))
        plan_text = "无" if plan is None else f"[PLAN-{plan}]({version}/plan/PLAN-{plan}.md)"
        lines.append(
            f"| [{version}]({version}/MILESTONE.md) | {status} | {plan_text} | {len(entries)} |"
        )
    return "\n".join(lines) + "\n"


def _read_argument(value: str) -> str:
    if value == "-":
        return sys.stdin.read()
    try:
        return Path(value).read_text(encoding="utf-8")
    except OSError as exc:
        raise TicketError(f"无法读取 {value}：{exc}") from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="milestone.py", description="管理 VideoZhSub 版本里程碑")
    commands = parser.add_subparsers(dest="command", required=True)

    new_parser = commands.add_parser("new", help="建立里程碑，初始状态为 ToDo")
    new_parser.add_argument("version")
    new_parser.add_argument("--content", help="建立说明；省略为内置文案")
    new_parser.add_argument("--source", required=True, help="实际模型名或 manual")
    new_parser.add_argument("--agent", required=True, help="当前运行的 Agent 名或 manual")

    status_parser = commands.add_parser("status", help="切换里程碑状态并记录理由")
    status_parser.add_argument("version")
    status_parser.add_argument("--to", required=True, choices=MILESTONE_STATUSES)
    status_parser.add_argument("--content", required=True, help="流转依据")
    status_parser.add_argument("--source", required=True, help="实际模型名或 manual")
    status_parser.add_argument("--agent", required=True, help="当前运行的 Agent 名或 manual")

    plan_parser = commands.add_parser("plan", help="追加当前计划，保留旧版")
    plan_parser.add_argument("version")
    plan_parser.add_argument("--title", required=True)
    plan_parser.add_argument("--body-file", required=True, help="六节正文文件；- 表示标准输入")
    plan_parser.add_argument("--source", required=True, help="实际模型名或 manual")
    plan_parser.add_argument("--agent", required=True, help="当前运行的 Agent 名或 manual")

    sync_parser = commands.add_parser("sync", help="按工单目标版本重建工单清单")
    sync_parser.add_argument("version", nargs="?", help="缺省同步全部里程碑")

    commands.add_parser("list", help="只读列出里程碑")
    commands.add_parser("check", help="只读校验全部里程碑")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "new":
            path = new_milestone(
                ROOT, args.version, args.source, args.agent, args.content
            )
            print(path.relative_to(ROOT))
            return 0
        if args.command == "status":
            path = change_milestone_status(
                ROOT, args.version, args.to, args.content, args.source, args.agent
            )
            print(path.relative_to(ROOT))
            return 0
        if args.command == "plan":
            path = add_milestone_plan(
                ROOT, args.version, args.title, _read_argument(args.body_file),
                args.source, args.agent,
            )
            print(path.relative_to(ROOT))
            return 0
        if args.command == "sync":
            for path in sync_milestones(ROOT, args.version):
                print(path.relative_to(ROOT))
            return 0
        if args.command == "list":
            sys.stdout.write(list_milestones(ROOT))
            return 0
        errors = check_milestones(ROOT)
        if errors:
            for error in errors:
                print(f"milestone: {error}", file=sys.stderr)
            return 1
        print("milestone: OK")
        return 0
    except TicketError as exc:
        print(f"milestone: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
