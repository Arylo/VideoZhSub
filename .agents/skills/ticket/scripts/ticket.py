#!/usr/bin/env python3
"""Create, update, and validate VideoZhSub tickets."""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR.parents[1]))
sys.path.insert(0, str(SCRIPTS_DIR.parents[1] / "milestone" / "scripts"))

from milestone import _refresh_milestone_tickets  # noqa: E402
from ticket_core import (  # noqa: E402
    PLAN_SECTIONS,
    STATUSES,
    TICKET_LIST_NAME,
    TICKET_RE,
    TICKET_SECTIONS,
    TicketError,
    _append_comment,
    _clean_agent,
    _clean_source,
    _clean_title,
    _comment_markdown,
    _current_plan,
    _locked,
    _metadata,
    _milestone_path,
    _normalize_ref,
    _plan_numbers,
    _plan_sections,
    _read,
    _render_template,
    _reject_placeholder_tokens,
    _replace_metadata,
    _refresh_ticket_list,
    _require_text,
    _restore_ticket_list,
    _split_scope,
    _ticket_dir,
    _ticket_list_markdown,
    _ticket_list_snapshot,
    _ticket_numbers,
    _ticket_path,
    _ticket_rel,
    _ticket_sections,
    _validate_ticket,
    _version_display,
    _version_field,
    _version_name,
    _with_status_transition,
    _write_atomic,
    git_context,
)

ROOT = Path(__file__).resolve().parents[4]

def check_tree(root: Path) -> list[str]:
    """Return every structural problem in docs/tickets without mutating it."""
    errors: list[str] = []
    base = root / "docs" / "tickets"
    if not base.is_dir():
        return ["docs/tickets: 目录不存在"]
    if not (base / "AGENTS.md").is_file():
        errors.append("docs/tickets/AGENTS.md: 文件不存在")
    list_path = base / TICKET_LIST_NAME
    if not list_path.is_file():
        errors.append(f"docs/tickets/{TICKET_LIST_NAME}: 文件不存在")
    numbers: list[int] = []
    for entry in sorted(base.iterdir()):
        if entry.name in {"AGENTS.md", TICKET_LIST_NAME}:
            if not entry.is_file():
                errors.append(f"docs/tickets/{entry.name}: 必须是文件")
            continue
        match = TICKET_RE.fullmatch(entry.name)
        if not match or not entry.is_dir():
            errors.append(
                f"docs/tickets/{entry.name}: 只允许 AGENTS.md、{TICKET_LIST_NAME} 与 VZS-N/ 目录"
            )
            continue
        numbers.append(int(match.group(1)))
    numbers.sort()
    if numbers and numbers != list(range(1, max(numbers) + 1)):
        errors.append("docs/tickets: 工单编号必须从 VZS-1 起连续递增")
    for number in sorted(set(numbers)):
        try:
            _validate_ticket(root, number)
        except TicketError as exc:
            errors.append(f"{_ticket_rel(number)}: {exc}")
        except (OSError, ValueError) as exc:
            errors.append(f"{_ticket_rel(number)}: {exc}")
    if list_path.is_file():
        try:
            expected = _ticket_list_markdown(root)
        except (TicketError, OSError, ValueError):
            expected = None
        if expected is not None and _read(list_path) != expected:
            errors.append(
                f"docs/tickets/{TICKET_LIST_NAME}: 工单列表与工单不一致，请运行 ticket.py sync 重建"
            )
    return errors


def _commit_ticket(root: Path, number: int, path: Path, old_text: str, new_text: str) -> None:
    list_snapshot = _ticket_list_snapshot(root)
    _write_atomic(path, new_text)
    try:
        _validate_ticket(root, number)
        _refresh_ticket_list(root)
    except BaseException:
        _write_atomic(path, old_text)
        _restore_ticket_list(root, list_snapshot)
        raise


def _ticket_body(sections: dict[str, str]) -> str:
    include, exclude = _split_scope(sections["预期范围"])
    blocks = [
        ("背景", sections["背景"]),
        ("目标", sections["目标"]),
        ("预期范围", f"### 包含\n\n{include}\n\n### 不包含\n\n{exclude}"),
        ("验收标准", sections["验收标准"]),
        ("关联", sections["关联"]),
    ]
    return "\n\n".join(f"## {heading}\n\n{content}" for heading, content in blocks)


def new_ticket(
    root: Path,
    title: str,
    body: str,
    source: str,
    agent: str,
    target_version: str | None = None,
    comment: str | None = None,
) -> Path:
    root = Path(root)
    title = _clean_title(title)
    source = _clean_source(source)
    agent = _clean_agent(agent)
    sections = _ticket_sections(body)
    version_field = _version_field(root, target_version)
    if comment is None:
        comment = "创建工单。"
        if version_field != "未排期":
            comment += f"目标版本：{_version_display(version_field)}。"
    comment = _require_text(comment, "评论")
    with _locked(root):
        if version_field != "未排期":
            version_name = _version_name(version_field)
            if _metadata(_read(_milestone_path(root, version_name)), "状态") == "Released":
                raise TicketError(f"里程碑 {version_name} 已 Released，不能向已发布版本新建工单")
        base = root / "docs" / "tickets"
        if not base.exists():
            base.mkdir(parents=True)
        number = max(_ticket_numbers(root), default=0) + 1
        directory = _ticket_dir(root, number)
        if directory.exists():
            raise TicketError(f"工单目录已存在：{_ticket_rel(number)}")
        ctx = git_context(root)
        include, exclude = _split_scope(sections["预期范围"])
        text = _render_template(
            "TICKET.md",
            {
                "<编号>": f"VZS-{number}",
                "<标题>": title,
                "<状态>": "ToDo",
                "<目标版本>": version_field,
                "<当前计划>": "无",
                "<背景>": sections["背景"],
                "<目标>": sections["目标"],
                "<包含>": include,
                "<不包含>": exclude,
                "<验收标准>": sections["验收标准"],
                "<关联>": sections["关联"],
                "<评论>": _comment_markdown(ctx, source, agent, comment).rstrip("\n"),
            },
        )
        _reject_placeholder_tokens(text, "TICKET.md")
        version_name = _version_name(version_field)
        milestone_path = _milestone_path(root, version_name) if version_name is not None else None
        milestone_snapshot = _read(milestone_path) if milestone_path is not None else None
        list_snapshot = _ticket_list_snapshot(root)
        directory.mkdir(parents=False, exist_ok=False)
        try:
            _write_atomic(directory / "TICKET.md", text)
            _validate_ticket(root, number)
            if version_name is not None:
                _refresh_milestone_tickets(root, version_name)
            _refresh_ticket_list(root)
        except BaseException:
            if milestone_path is not None and milestone_snapshot is not None:
                _write_atomic(milestone_path, milestone_snapshot)
            _restore_ticket_list(root, list_snapshot)
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return directory / "TICKET.md"


def add_plan(
    root: Path, ref: str | int, title: str, body: str, source: str, agent: str
) -> Path:
    root = Path(root)
    number = _normalize_ref(str(ref))
    title = _clean_title(title)
    source = _clean_source(source)
    agent = _clean_agent(agent)
    sections = _plan_sections(body)
    with _locked(root):
        _validate_ticket(root, number)
        directory = _ticket_dir(root, number)
        ticket_path = directory / "TICKET.md"
        old_text = _read(ticket_path)
        plan_dir = directory / "plan"
        had_plan_dir = plan_dir.exists()
        next_number = max(_plan_numbers(root, number), default=0) + 1
        plan_path = plan_dir / f"PLAN-{next_number}.md"
        replaced = "无" if next_number == 1 else f"[PLAN-{next_number - 1}](PLAN-{next_number - 1}.md)"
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
        plan_text = _render_template("PLAN.md", values)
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
        new_text = _append_comment(new_text, _comment_markdown(ctx, source, agent, comment))
        _write_atomic(plan_path, plan_text)
        try:
            _commit_ticket(root, number, ticket_path, old_text, new_text)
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


def append_comment(
    root: Path, ref: str | int, content: str, source: str, agent: str
) -> Path:
    root = Path(root)
    number = _normalize_ref(str(ref))
    source = _clean_source(source)
    agent = _clean_agent(agent)
    content = _require_text(content, "评论")
    with _locked(root):
        _validate_ticket(root, number)
        path = _ticket_path(root, number)
        old_text = _read(path)
        ctx = git_context(root)
        new_text = _append_comment(old_text, _comment_markdown(ctx, source, agent, content))
        _commit_ticket(root, number, path, old_text, new_text)
        return path


def change_status(
    root: Path, ref: str | int, target: str, content: str, source: str, agent: str
) -> Path:
    root = Path(root)
    number = _normalize_ref(str(ref))
    if target not in STATUSES:
        raise TicketError("状态必须是：" + "、".join(STATUSES))
    source = _clean_source(source)
    agent = _clean_agent(agent)
    content = _require_text(content, "状态说明")
    with _locked(root):
        _validate_ticket(root, number)
        path = _ticket_path(root, number)
        old_text = _read(path)
        current = _metadata(old_text, "状态")
        if target == current:
            raise TicketError(f"状态已经是 {target}，不能原地流转")
        old_index = STATUSES.index(current)
        new_index = STATUSES.index(target)
        if new_index > old_index + 1:
            raise TicketError(f"状态不能从 {current} 跳到 {target}，应先进入 {STATUSES[old_index + 1]}")
        if target != "ToDo" and _current_plan(_metadata(old_text, "当前计划")) is None:
            raise TicketError(f"进入 {target} 前必须有当前计划")
        if current == "Done":
            milestone_version = _version_name(_metadata(old_text, "目标版本"))
            if milestone_version is not None and _metadata(
                _read(_milestone_path(root, milestone_version)), "状态"
            ) == "Released":
                raise TicketError(
                    f"里程碑 {milestone_version} 已 Released，"
                    f"不能把 Done 工单退回 {target}；请先回退里程碑状态"
                )
        new_text = _with_status_transition(
            old_text, target, content, source, agent, git_context(root)
        )
        _commit_ticket(root, number, path, old_text, new_text)
        return path


def change_version(
    root: Path, ref: str | int, target: str, content: str, source: str, agent: str
) -> Path:
    root = Path(root)
    number = _normalize_ref(str(ref))
    source = _clean_source(source)
    agent = _clean_agent(agent)
    content = _require_text(content, "版本说明")
    field = _version_field(root, target)
    with _locked(root):
        _validate_ticket(root, number)
        path = _ticket_path(root, number)
        old_text = _read(path)
        old_field = _metadata(old_text, "目标版本")
        if old_field == field:
            raise TicketError("目标版本没有变化")
        old_version = _version_name(old_field)
        new_version = _version_name(field)
        if old_version is not None and _metadata(
            _read(_milestone_path(root, old_version)), "状态"
        ) == "Released":
            raise TicketError(
                f"里程碑 {old_version} 已 Released，不能移出工单；请先回退里程碑状态"
            )
        if new_version is not None and _metadata(old_text, "状态") != "Done":
            if _metadata(_read(_milestone_path(root, new_version)), "状态") == "Released":
                raise TicketError(
                    f"里程碑 {new_version} 已 Released，不能把非 Done 工单转入"
                )
        milestone_versions: list[str] = []
        for version_name in (old_version, new_version):
            if version_name is not None and version_name not in milestone_versions:
                milestone_versions.append(version_name)
        snapshots = {
            version_name: _read(_milestone_path(root, version_name))
            for version_name in milestone_versions
        }
        list_snapshot = _ticket_list_snapshot(root)
        new_text = _replace_metadata(old_text, "目标版本", field)
        comment_text = (
            f"目标版本：\x60{_version_display(old_field)}\x60 → "
            f"\x60{_version_display(field)}\x60。\n\n{content}"
        )
        ctx = git_context(root)
        new_text = _append_comment(
            new_text, _comment_markdown(ctx, source, agent, comment_text)
        )
        _write_atomic(path, new_text)
        try:
            _validate_ticket(root, number)
            for version_name in milestone_versions:
                _refresh_milestone_tickets(root, version_name)
            _refresh_ticket_list(root)
        except BaseException:
            _write_atomic(path, old_text)
            for version_name, snapshot in snapshots.items():
                _write_atomic(_milestone_path(root, version_name), snapshot)
            _restore_ticket_list(root, list_snapshot)
            raise
        return path


def revise_ticket(
    root: Path, ref: str | int, body: str, content: str, source: str, agent: str
) -> Path:
    root = Path(root)
    number = _normalize_ref(str(ref))
    source = _clean_source(source)
    agent = _clean_agent(agent)
    content = _require_text(content, "修订说明")
    sections = _ticket_sections(body)
    with _locked(root):
        _validate_ticket(root, number)
        path = _ticket_path(root, number)
        old_text = _read(path)
        start = old_text.find("## 背景\n")
        end = old_text.find("## Comments\n", start) if start != -1 else -1
        if start == -1 or end == -1:
            raise TicketError("找不到正文边界，不能修订")
        new_text = old_text[:start] + _ticket_body(sections) + "\n\n" + old_text[end:]
        ctx = git_context(root)
        comment = "更新工单正文。\n\n" + content
        new_text = _append_comment(new_text, _comment_markdown(ctx, source, agent, comment))
        _commit_ticket(root, number, path, old_text, new_text)
        return path


def list_tickets(root: Path) -> str:
    return _ticket_list_markdown(root)


def sync_ticket_list(root: Path) -> Path:
    root = Path(root)
    base = root / "docs" / "tickets"
    if not base.is_dir():
        raise TicketError("docs/tickets: 目录不存在")
    with _locked(root):
        for number in _ticket_numbers(root):
            _validate_ticket(root, number)
        return _refresh_ticket_list(root)

def _read_argument(value: str) -> str:
    if value == "-":
        return sys.stdin.read()
    try:
        return Path(value).read_text(encoding="utf-8")
    except OSError as exc:
        raise TicketError(f"无法读取 {value}：{exc}") from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ticket.py", description="管理 VideoZhSub 工单")
    commands = parser.add_subparsers(dest="command", required=True)

    new_parser = commands.add_parser("new", help="创建工单")
    new_parser.add_argument("--title", required=True)
    new_parser.add_argument("--body-file", required=True, help="五节正文文件；- 表示标准输入")
    new_parser.add_argument("--target-version", help="vX.Y.Z；省略为未排期")
    new_parser.add_argument("--comment", help="首条评论；省略为内置文案")
    new_parser.add_argument("--source", required=True, help="实际模型名或 manual")
    new_parser.add_argument("--agent", required=True, help="当前运行的 Agent 名或 manual")

    plan_parser = commands.add_parser("plan", help="追加当前计划")
    plan_parser.add_argument("ticket")
    plan_parser.add_argument("--title", required=True)
    plan_parser.add_argument("--body-file", required=True, help="六节正文文件；- 表示标准输入")
    plan_parser.add_argument("--source", required=True, help="实际模型名或 manual")
    plan_parser.add_argument("--agent", required=True, help="当前运行的 Agent 名或 manual")

    comment_parser = commands.add_parser("comment", help="追加评论")
    comment_parser.add_argument("ticket")
    comment_group = comment_parser.add_mutually_exclusive_group(required=True)
    comment_group.add_argument("--text", help="评论正文")
    comment_group.add_argument("--file", help="评论正文文件；- 表示标准输入")
    comment_parser.add_argument("--source", required=True, help="实际模型名或 manual")
    comment_parser.add_argument("--agent", required=True, help="当前运行的 Agent 名或 manual")

    status_parser = commands.add_parser("status", help="切换状态并记录理由")
    status_parser.add_argument("ticket")
    status_parser.add_argument("--to", required=True, choices=STATUSES)
    status_parser.add_argument("--content", required=True, help="流转依据")
    status_parser.add_argument("--source", required=True, help="实际模型名或 manual")
    status_parser.add_argument("--agent", required=True, help="当前运行的 Agent 名或 manual")

    version_parser = commands.add_parser("version", help="变更目标版本并记录理由")
    version_parser.add_argument("ticket")
    version_parser.add_argument("target", help="vX.Y.Z 或 未排期")
    version_parser.add_argument("--content", required=True, help="变更依据")
    version_parser.add_argument("--source", required=True, help="实际模型名或 manual")
    version_parser.add_argument("--agent", required=True, help="当前运行的 Agent 名或 manual")

    revise_parser = commands.add_parser("revise", help="修订工单正文")
    revise_parser.add_argument("ticket")
    revise_parser.add_argument("--body-file", required=True, help="五节正文文件；- 表示标准输入")
    revise_parser.add_argument("--content", required=True, help="修订说明")
    revise_parser.add_argument("--source", required=True, help="实际模型名或 manual")
    revise_parser.add_argument("--agent", required=True, help="当前运行的 Agent 名或 manual")


    commands.add_parser("check", help="只读校验全部工单")
    commands.add_parser("list", help="只读列出工单")
    commands.add_parser("sync", help="重建工单列表文件")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "new":
            body = _read_argument(args.body_file)
            path = new_ticket(
                ROOT,
                args.title,
                body,
                args.source,
                args.agent,
                target_version=args.target_version,
                comment=args.comment,
            )
            print(path.relative_to(ROOT))
            return 0
        if args.command == "plan":
            path = add_plan(
                ROOT, args.ticket, args.title, _read_argument(args.body_file),
                args.source, args.agent,
            )
            print(path.relative_to(ROOT))
            return 0
        if args.command == "comment":
            text = args.text if args.text is not None else _read_argument(args.file)
            path = append_comment(ROOT, args.ticket, text, args.source, args.agent)
            print(path.relative_to(ROOT))
            return 0
        if args.command == "status":
            path = change_status(
                ROOT, args.ticket, args.to, args.content, args.source, args.agent
            )
            print(path.relative_to(ROOT))
            return 0
        if args.command == "version":
            path = change_version(
                ROOT, args.ticket, args.target, args.content, args.source, args.agent
            )
            print(path.relative_to(ROOT))
            return 0
        if args.command == "revise":
            path = revise_ticket(
                ROOT, args.ticket, _read_argument(args.body_file), args.content,
                args.source, args.agent,
            )
            print(path.relative_to(ROOT))
            return 0
        if args.command == "list":
            sys.stdout.write(list_tickets(ROOT))
            return 0
        if args.command == "sync":
            print(sync_ticket_list(ROOT).relative_to(ROOT))
            return 0
        errors = check_tree(ROOT)
        if errors:
            for error in errors:
                print(f"ticket: {error}", file=sys.stderr)
            return 1
        print("ticket: OK")
        return 0
    except TicketError as exc:
        print(f"ticket: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
