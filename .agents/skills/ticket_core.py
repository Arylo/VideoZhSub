#!/usr/bin/env python3
"""Shared validation, template, and atomic-write helpers for VideoZhSub workflows."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from filelock import FileLock, Timeout


SKILLS_DIR = Path(__file__).resolve().parent

STATUSES = ("ToDo", "Ready to Dev", "In-progress", "Ready to Release", "Done")
TICKET_SECTIONS = ("背景", "目标", "预期范围", "验收标准", "关联")
PLAN_SECTIONS = ("目标与依据", "详细方案", "实施步骤", "详细验收标准", "风险与恢复方式", "待确认事项")
MILESTONE_STATUSES = ("ToDo", "In-progress", "Released")
MILESTONE_SECTIONS = ("工单", "Comments")
TICKET_RE = re.compile(r"VZS-([1-9]\d*)$")
PLAN_RE = re.compile(r"PLAN-([1-9]\d*)\.md$")
VERSION_RE = re.compile(r"v\d+\.\d+\.\d+$")
PLACEHOLDER_RE = re.compile(r"<[^<>\n]+>")
CURRENT_PLAN_RE = re.compile(r"\[PLAN-([1-9]\d*)\]\(plan/PLAN-\1\.md\)")
VERSION_LINK_RE = re.compile(
    r"\[(v\d+\.\d+\.\d+)\]\(\.\./\.\./milestones/(v\d+\.\d+\.\d+)/MILESTONE\.md\)"
)
REPLACED_PLAN_RE = re.compile(r"\[PLAN-([1-9]\d*)\]\(PLAN-\1\.md\)")
COMMENT_HEADER_RE = re.compile(
    r"(?m)^### [^\s@]+(?:@[^\s@]+)? \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$"
)
TICKET_LIST_NAME = "README.md"
TICKET_LIST_TITLE = "# 工单列表"


class TicketError(Exception):
    """A ticket operation or validation cannot proceed."""


@contextmanager
def _locked(root: Path):
    key = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:20]
    lock = FileLock(str(Path(tempfile.gettempdir()) / f"videozhsub-ticket-{key}.lock"), timeout=30)
    try:
        lock.acquire()
    except Timeout as exc:
        raise TicketError("等待工单锁超时，请稍后重试") from exc
    try:
        yield
    finally:
        lock.release()


def _git(root: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            encoding="utf-8",
        )
    except FileNotFoundError as exc:
        raise TicketError("找不到 git 命令") from exc
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise TicketError(f"git {' '.join(args)} 失败：{detail}")
    return result.stdout


def git_context(root: Path) -> dict[str, str]:
    """Capture the current branch, commit, tree, worktree warning, and time."""
    branch = _git(root, "branch", "--show-current").strip()
    if not branch:
        raise TicketError("当前处于 detached HEAD，无法记录分支名")
    commit = _git(root, "rev-parse", "--verify", "HEAD").strip()
    tree = _git(root, "rev-parse", "HEAD^{tree}").strip()[:6]
    status = _git(root, "status", "--porcelain=v1", "-z")
    changed = [entry for entry in status.split("\0") if entry]
    workspace = "干净" if not changed else f"未提交修改 {len(changed)} 项（HEAD tree 不包含）"
    return {
        "branch": branch,
        "commit": commit,
        "tree": tree,
        "baseline": f"{branch}@{commit[:6]}（tree {tree}）",
        "workspace": workspace,
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise TicketError(f"无法读取 {path}：{exc}") from exc


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def _template(name: str, skill: str = "ticket") -> str:
    return _read(SKILLS_DIR / skill / "templates" / name)


def _template_tokens(name: str, skill: str = "ticket") -> set[str]:
    return set(PLACEHOLDER_RE.findall(_template(name, skill)))


def _render_template(name: str, values: dict[str, str], *, skill: str = "ticket") -> str:
    def replace(match: re.Match[str]) -> str:
        token = match.group(0)
        if token not in values:
            raise TicketError(f"{name} 中有未填写的占位符：{token}")
        return values[token]

    return PLACEHOLDER_RE.sub(replace, _template(name, skill))


def _reject_placeholder_tokens(text: str, template_name: str, *, skill: str = "ticket") -> None:
    for token in sorted(_template_tokens(template_name, skill)):
        if token in text:
            raise TicketError(f"仍有模板占位符：{token}")


def _clean_title(value: str) -> str:
    value = value.strip()
    if not value or "\n" in value or "\r" in value:
        raise TicketError("标题必须是非空的单行文本")
    return value


def _clean_identifier(value: str, error: str) -> str:
    value = value.strip()
    if not value or any(char.isspace() for char in value) or "@" in value:
        raise TicketError(error)
    return value


def _clean_source(value: str) -> str:
    return _clean_identifier(
        value, "来源必须是非空标识符（实际模型名或 manual）且不含 @"
    )


def _clean_agent(value: str) -> str:
    return _clean_identifier(value, "Agent 必须是非空标识符且不含 @")


def _require_text(value: str, what: str = "内容") -> str:
    value = value.strip()
    if not value:
        raise TicketError(f"{what}不能为空")
    return value


def _normalize_ref(value: str) -> int:
    match = re.fullmatch(r"(?:VZS-)?([1-9]\d*)", str(value).strip())
    if not match:
        raise TicketError("工单号必须是 VZS-N")
    return int(match.group(1))


def _ticket_rel(number: int) -> str:
    return f"docs/tickets/VZS-{number}"


def _ticket_dir(root: Path, number: int) -> Path:
    return root / _ticket_rel(number)


def _ticket_path(root: Path, number: int) -> Path:
    return _ticket_dir(root, number) / "TICKET.md"


def _clean_version(version: str) -> str:
    value = str(version).strip()
    if not VERSION_RE.fullmatch(value):
        raise TicketError("版本必须是 vX.Y.Z")
    return value


def _milestone_rel(version: str) -> str:
    return f"docs/milestones/{version}"


def _milestone_dir(root: Path, version: str) -> Path:
    return root / _milestone_rel(version)


def _milestone_path(root: Path, version: str) -> Path:
    return _milestone_dir(root, version) / "MILESTONE.md"


def _metadata(text: str, field: str) -> str:
    head = text.split("\n## ", 1)[0]
    matches = re.findall(rf"(?m)^- {re.escape(field)}：(.*)$", head)
    if len(matches) != 1:
        raise TicketError(f"元数据「{field}」必须恰好出现一次")
    return matches[0].strip()


def _replace_metadata(text: str, field: str, value: str) -> str:
    head, separator, rest = text.partition("\n## ")
    pattern = re.compile(rf"(?m)^- {re.escape(field)}：.*$")
    if len(pattern.findall(head)) != 1:
        raise TicketError(f"元数据「{field}」必须恰好出现一次")
    head = pattern.sub(lambda _match: f"- {field}：{value}", head)
    return head + separator + rest


def _parse_sections(text: str, required: tuple[str, ...], *, stop_at_comments: bool) -> dict[str, str]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    found: dict[str, list[str]] = {}
    order: list[str] = []
    current: str | None = None
    in_fence = False
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith("\x60\x60\x60") or stripped.startswith("~~~"):
            in_fence = not in_fence
        if not in_fence:
            match = re.match(r"^##\s+(.+?)\s*$", line)
            if match:
                heading = match.group(1)
                if stop_at_comments and heading == "Comments":
                    current = None
                    break
                if heading in required:
                    if heading in found:
                        raise TicketError(f"章节重复：{heading}")
                    found[heading] = []
                    order.append(heading)
                    current = heading
                    continue
                if current is not None:
                    raise TicketError(f"不支持的章节：{heading}")
                continue
        if current is not None:
            found[current].append(line)
    missing = [heading for heading in required if heading not in found]
    if missing:
        raise TicketError("缺少章节：" + "、".join(missing))
    if order != list(required):
        raise TicketError("章节顺序必须是：" + " → ".join(required))
    sections = {heading: "\n".join(found[heading]).strip() for heading in required}
    empty = [heading for heading in required if not sections[heading]]
    if empty:
        raise TicketError("章节为空：" + "、".join(empty))
    return sections


def _split_scope(scope: str) -> tuple[str, str]:
    result: list[str] = []
    for heading in ("包含", "不包含"):
        match = re.search(
            rf"(?ms)^###\s+{re.escape(heading)}\s*\n(.*?)(?=^###\s|\Z)", scope
        )
        content = match.group(1).strip() if match else ""
        if not content:
            raise TicketError(f"「预期范围」必须有非空的 ### {heading} 小节")
        result.append(content)
    return result[0], result[1]


def _ticket_sections(text: str) -> dict[str, str]:
    sections = _parse_sections(text, TICKET_SECTIONS, stop_at_comments=True)
    _split_scope(sections["预期范围"])
    return sections


def _plan_sections(text: str) -> dict[str, str]:
    return _parse_sections(text, PLAN_SECTIONS, stop_at_comments=False)


def _has_comment_header(comments: str) -> bool:
    """Comments 至少有一条带时间与基线的标准评论头；兼容没有 Agent 的历史格式。"""
    return "\n基于 " in comments and COMMENT_HEADER_RE.search(comments) is not None


def _comment_markdown(ctx: dict[str, str], source: str, agent: str, content: str) -> str:
    return _render_template(
        "COMMENT.md",
        {
            "<来源>": source,
            "<Agent>": agent,
            "<时间>": ctx["time"],
            "<Git 基线>": ctx["baseline"],
            "<内容>": _require_text(content, "评论"),
        },
    ).rstrip() + "\n"


def _append_section_entry(text: str, heading: str, entry: str) -> str:
    marker = f"\n## {heading}\n"
    if text.count(marker) != 1:
        raise TicketError(f"必须恰好有一个 ## {heading} 章节")
    head, tail = text.split(marker, 1)
    tail = tail.strip("\n")
    block = entry.rstrip("\n")
    body = f"{tail}\n\n{block}" if tail else block
    return f"{head}{marker}\n{body}\n"


def _append_comment(text: str, comment: str) -> str:
    return _append_section_entry(text, "Comments", comment)


def _with_status_transition(
    text: str, target: str, content: str, source: str, agent: str, ctx: dict[str, str]
) -> str:
    current = _metadata(text, "状态")
    new_text = _replace_metadata(text, "状态", target)
    note = f"状态流转：`{current}` → `{target}`。\n\n{content}"
    return _append_comment(new_text, _comment_markdown(ctx, source, agent, note))


def _replace_section_body(text: str, heading: str, new_body: str) -> str:
    pattern = re.compile(rf"(?m)^## {re.escape(heading)}\s*$")
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        raise TicketError(f"必须恰好有一个 ## {heading} 章节")
    start = matches[0].end()
    following = re.search(r"(?m)^## ", text[start:])
    end = start + following.start() if following else len(text)
    before = text[:start]
    after = text[end:]
    body = new_body.strip()
    if after:
        return f"{before}\n\n{body}\n\n{after}"
    return f"{before}\n\n{body}\n"


def _version_link(version: str) -> str:
    return f"[{version}](../../milestones/{version}/MILESTONE.md)"


def _version_name(value: str) -> str | None:
    if value == "未排期":
        return None
    match = VERSION_LINK_RE.fullmatch(value)
    if not match or match.group(1) != match.group(2):
        raise TicketError(
            "「目标版本」必须是 未排期 或 [vX.Y.Z](../../milestones/vX.Y.Z/MILESTONE.md)"
        )
    return match.group(1)


def _version_field(root: Path, version: str | None) -> str:
    if version is None or version == "未排期":
        return "未排期"
    version = _clean_version(version)
    milestone_path = _milestone_path(root, version)
    if not milestone_path.is_file():
        raise TicketError(f"里程碑不存在：{_milestone_rel(version)}/MILESTONE.md")
    current = _current_plan(_metadata(_read(milestone_path), "当前计划"))
    if current is None:
        raise TicketError(f"里程碑 {version} 尚无当前计划")
    plan_path = _milestone_dir(root, version) / "plan" / f"PLAN-{current}.md"
    if not plan_path.is_file():
        raise TicketError(
            f"里程碑 {version} 的当前计划不存在："
            f"docs/milestones/{version}/plan/PLAN-{current}.md"
        )
    return _version_link(version)


def _version_display(value: str) -> str:
    return value if value == "未排期" else value.split("](", 1)[0].lstrip("[")


def _current_plan(value: str) -> int | None:
    if value == "无":
        return None
    match = CURRENT_PLAN_RE.fullmatch(value)
    if not match:
        raise TicketError("「当前计划」必须是 无 或 [PLAN-N](plan/PLAN-N.md)")
    return int(match.group(1))


def _validate_plan_document(plan_dir: Path, number: int, text: str) -> None:
    _reject_placeholder_tokens(text, "PLAN.md")
    lines = text.splitlines()
    title_match = re.match(r"^# (PLAN-[1-9]\d*) (.+)$", lines[0] if lines else "")
    if not title_match:
        raise TicketError("计划标题必须是 # PLAN-N <标题>")
    if title_match.group(1) != f"PLAN-{number}":
        raise TicketError(f"计划标题编号应为 PLAN-{number}")
    made_at = _metadata(text, "制定时间")
    baseline = _metadata(text, "Git 基线")
    workspace = _metadata(text, "工作区")
    replaces = _metadata(text, "替代计划")
    try:
        stamp = datetime.fromisoformat(made_at)
    except ValueError as exc:
        raise TicketError("「制定时间」必须是含时区的 ISO 8601") from exc
    if stamp.tzinfo is None:
        raise TicketError("「制定时间」必须带时区")
    if not baseline or not workspace:
        raise TicketError("计划的 Git 基线和 工作区 不能为空")
    if number == 1:
        if replaces != "无":
            raise TicketError("PLAN-1 的「替代计划」必须是 无")
    else:
        match = REPLACED_PLAN_RE.fullmatch(replaces)
        if not match or int(match.group(1)) != number - 1:
            raise TicketError(f"PLAN-{number} 的「替代计划」必须链接 PLAN-{number - 1}")
        if not (plan_dir / f"PLAN-{number - 1}.md").is_file():
            raise TicketError(f"PLAN-{number - 1} 文件不存在")
    _plan_sections(text)


def _validate_plan(root: Path, ticket_number: int, number: int, text: str) -> None:
    _validate_plan_document(_ticket_dir(root, ticket_number) / "plan", number, text)


def _validate_ticket(root: Path, number: int) -> None:
    directory = _ticket_dir(root, number)
    if not directory.is_dir():
        raise TicketError(f"工单目录不存在：{_ticket_rel(number)}")
    names = {entry.name for entry in directory.iterdir()}
    if "TICKET.md" not in names or not (directory / "TICKET.md").is_file():
        raise TicketError("缺少 TICKET.md")
    unexpected = names - {"TICKET.md", "plan"}
    if unexpected:
        raise TicketError("工单目录有不支持的文件：" + "、".join(sorted(unexpected)))

    text = _read(directory / "TICKET.md")
    _reject_placeholder_tokens(text, "TICKET.md")
    lines = text.splitlines()
    title_match = re.match(r"^# (VZS-[1-9]\d*) (.+)$", lines[0] if lines else "")
    if not title_match or title_match.group(1) != f"VZS-{number}":
        raise TicketError(f"工单标题必须是 # VZS-{number} <标题>")
    if not title_match.group(2).strip():
        raise TicketError("工单标题不能为空")

    status = _metadata(text, "状态")
    if status not in STATUSES:
        raise TicketError(f"未知状态：{status}")
    version = _metadata(text, "目标版本")
    version_name = _version_name(version)
    if version_name is not None:
        _version_field(root, version_name)
    current = _metadata(text, "当前计划")
    current_number = _current_plan(current)
    _ticket_sections(text)

    region = text.split("\n## Comments\n", 1)
    if len(region) != 2 or not region[1].strip():
        raise TicketError("缺少非空的 ## Comments 章节")
    comments = region[1]
    if not _has_comment_header(comments):
        raise TicketError("Comments 缺少标准评论头")

    plan_dir = directory / "plan"
    plan_numbers: list[int] = []
    if plan_dir.exists():
        if not plan_dir.is_dir():
            raise TicketError("plan 必须是目录")
        for entry in sorted(plan_dir.iterdir()):
            match = PLAN_RE.fullmatch(entry.name)
            if not match or not entry.is_file():
                raise TicketError(f"plan 目录有不允许的文件：{entry.name}")
            plan_numbers.append(int(match.group(1)))
        if not plan_numbers:
            raise TicketError("plan/ 目录为空")
        plan_numbers.sort()
        if plan_numbers != list(range(1, max(plan_numbers) + 1)):
            raise TicketError("计划编号必须从 PLAN-1 起连续递增")
        for plan_number in plan_numbers:
            _validate_plan(root, number, plan_number, _read(plan_dir / f"PLAN-{plan_number}.md"))

    if current_number is None:
        if plan_numbers:
            raise TicketError("已有计划但「当前计划」仍是 无")
        if status != "ToDo":
            raise TicketError(f"状态 {status} 需要当前计划")
    else:
        if not plan_numbers or current_number not in plan_numbers:
            raise TicketError(f"当前计划 PLAN-{current_number} 不存在")
        if current_number != max(plan_numbers):
            raise TicketError("「当前计划」必须指向最新计划")


def _plan_numbers(root: Path, number: int) -> list[int]:
    plan_dir = _ticket_dir(root, number) / "plan"
    if not plan_dir.exists():
        return []
    numbers: list[int] = []
    for entry in plan_dir.iterdir():
        match = PLAN_RE.fullmatch(entry.name)
        if match and entry.is_file():
            numbers.append(int(match.group(1)))
    return sorted(numbers)


def _ticket_numbers(root: Path) -> list[int]:
    base = root / "docs" / "tickets"
    if not base.exists():
        return []
    numbers: list[int] = []
    for entry in base.iterdir():
        match = TICKET_RE.fullmatch(entry.name)
        if match and entry.is_dir():
            numbers.append(int(match.group(1)))
    return sorted(numbers)


def _ticket_list_path(root: Path) -> Path:
    return root / "docs" / "tickets" / TICKET_LIST_NAME


def _milestone_states(root: Path) -> dict[str, str]:
    base = root / "docs" / "milestones"
    if not base.is_dir():
        return {}
    versions = [
        entry.name
        for entry in base.iterdir()
        if entry.is_dir() and VERSION_RE.fullmatch(entry.name)
    ]
    states: dict[str, str] = {}
    for version in sorted(
        versions, key=lambda value: tuple(int(part) for part in value[1:].split("."))
    ):
        try:
            states[version] = _metadata(
                _read(base / version / "MILESTONE.md"), "状态"
            )
        except TicketError:
            continue
    return states


def _ticket_list_row(number: int, text: str) -> str:
    first = text.splitlines()[0] if text else ""
    match = re.match(r"^# VZS-[1-9]\d* (.+)$", first)
    title = match.group(1) if match else ""
    status = _metadata(text, "状态")
    version = _version_display(_metadata(text, "目标版本"))
    plan = _current_plan(_metadata(text, "当前计划"))
    plan_text = "无" if plan is None else f"[PLAN-{plan}](VZS-{number}/plan/PLAN-{plan}.md)"
    title = title.replace("|", "\\|")
    return f"| [VZS-{number}](VZS-{number}/TICKET.md) | {status} | {version} | {plan_text} | {title} |"


def _ticket_list_table(rows: list[str]) -> str:
    lines = [
        "| 工单 | 状态 | 目标版本 | 当前计划 | 标题 |",
        "| --- | --- | --- | --- | --- |",
        *rows,
    ]
    return "\n".join(lines) + "\n"


def _ticket_list_groups(groups: list[tuple[str, list[str]]]) -> list[str]:
    if not groups:
        return ["", "无。"]
    lines: list[str] = []
    for version, rows in groups:
        body = _ticket_list_table(rows).rstrip("\n") if rows else "无。"
        lines += ["", f"### {version}", "", body]
    return lines


def _ticket_list_markdown(root: Path) -> str:
    root = Path(root)
    states = _milestone_states(root)
    grouped: dict[str, list[str]] = {version: [] for version in states}
    uncategorized: list[str] = []
    for number in _ticket_numbers(root):
        text = _read(_ticket_path(root, number))
        version = _version_name(_metadata(text, "目标版本"))
        row = _ticket_list_row(number, text)
        if version in grouped:
            grouped[version].append(row)
        else:
            uncategorized.append(row)
    lines = [TICKET_LIST_TITLE, "", "## 未发布里程碑"]
    unreleased = [
        (version, grouped[version])
        for version, status in states.items()
        if status != "Released"
    ]
    lines += _ticket_list_groups(unreleased)
    lines += ["", "## 未分类", ""]
    lines.append(
        _ticket_list_table(uncategorized).rstrip("\n") if uncategorized else "无。"
    )
    lines += ["", "## 已发布里程碑"]
    released = [
        (version, grouped[version])
        for version, status in states.items()
        if status == "Released"
    ]
    lines += _ticket_list_groups(released)
    return "\n".join(lines) + "\n"


def _ticket_list_snapshot(root: Path) -> str | None:
    path = _ticket_list_path(root)
    return _read(path) if path.is_file() else None


def _restore_ticket_list(root: Path, snapshot: str | None) -> None:
    path = _ticket_list_path(root)
    if snapshot is None:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    else:
        _write_atomic(path, snapshot)


def _refresh_ticket_list(root: Path) -> Path:
    path = _ticket_list_path(root)
    text = _ticket_list_markdown(root)
    if not path.is_file() or _read(path) != text:
        _write_atomic(path, text)
    return path
