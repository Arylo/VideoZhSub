#!/usr/bin/env python3
"""Select the plan to review for the loop-review skill.

This file is one of four independent implementations of the contract in
../SKILL.md (section "1.5 计划选择脚本").  It uses only the Python standard
library and never writes the repository or the Git index.
"""
import os
import re
import stat
import subprocess
import sys

sys.dont_write_bytecode = True

USAGE = """用法：select_plan.py [TARGET]

  TARGET 省略时，选择唯一一个相对 HEAD 有未提交改动的 ticket 当前计划。
  TARGET 可以是 ticket 编号，或允许的 ticket/milestone 计划路径（不要求未提交）。
  支持 -h / --help（任意位置）；其他选项和多余参数均报错。

退出码：0 已选择（stdout 一行路径）；1 没有候选或出错；2 有多个默认候选。
"""

SAFE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
LINK_RE = re.compile(r"\[PLAN-([1-9][0-9]*)\]\(plan/PLAN-([1-9][0-9]*)\.md\)\Z")
PLAN_PATH_RE = re.compile(
    r"docs/(?:tickets|milestones)/([A-Za-z0-9][A-Za-z0-9._-]*)/plan/"
    r"PLAN-([1-9][0-9]*)\.md\Z"
)
PLAN_PREFIX = "- 当前计划："


class SelectError(Exception):
    pass


class MultiplePlans(SelectError):
    def __init__(self, paths):
        super().__init__("multiple plans")
        self.paths = paths


def git_env():
    env = os.environ.copy()
    env["GIT_NO_LAZY_FETCH"] = "1"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def git_bytes(root, args, cwd=None):
    cmd = ["git"]
    if root is not None:
        cmd += ["-C", root]
    cmd += list(args)
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=git_env(),
        )
    except OSError as exc:
        raise SelectError("无法运行 git：%s" % exc)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        if not detail:
            detail = "exit %d" % proc.returncode
        raise SelectError("git %s 失败：%s" % (" ".join(args[:2]), detail))
    return proc.stdout


def find_root():
    cmd = ["git", "rev-parse", "--show-toplevel"]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=git_env(),
        )
    except OSError as exc:
        raise SelectError("无法运行 git：%s" % exc)
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise SelectError("不在 Git 工作区中" + ("：" + detail if detail else ""))
    root = os.fsdecode(proc.stdout.rstrip(b"\n"))
    if not root:
        raise SelectError("无法取得 Git 工作区根目录")
    return root


def abs_path(root, rel):
    return os.path.join(root, *rel.split("/"))


def read_text(path):
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8")
    except OSError as exc:
        raise SelectError("无法读取 %s：%s" % (path, exc))
    except UnicodeError as exc:
        raise SelectError("%s 不是有效的 UTF-8：%s" % (path, exc))


def current_plan_value(text):
    boundary = re.search(r"(?m)^## ", text)
    head = text[:boundary.start()] if boundary else text
    values = []
    for raw_line in head.split("\n"):
        line = raw_line[:-1] if raw_line.endswith("\r") else raw_line
        if line.startswith(PLAN_PREFIX):
            values.append(line[len(PLAN_PREFIX):].strip())
    if len(values) != 1:
        raise SelectError("元数据「当前计划」必须恰好出现一次")
    return values[0]


def require_existing_non_dir(root, rel):
    full = abs_path(root, rel)
    try:
        info = os.lstat(full)
    except OSError:
        raise SelectError("计划文件不存在：%s" % rel)
    if stat.S_ISDIR(info.st_mode):
        raise SelectError("计划路径是目录：%s" % rel)


def plan_from_ticket_file(root, ticket_file, ticket_name):
    try:
        text = read_text(ticket_file)
    except SelectError as exc:
        raise SelectError("无法读取工单 %s：%s" % (ticket_name, exc))
    value = current_plan_value(text)
    if value == "无":
        return None
    match = LINK_RE.fullmatch(value)
    if not match or match.group(1) != match.group(2):
        raise SelectError("工单 %s 的「当前计划」格式无效：%r" % (ticket_name, value))
    rel = "docs/tickets/%s/plan/PLAN-%s.md" % (ticket_name, match.group(1))
    require_existing_non_dir(root, rel)
    return rel


def current_plan_from_ticket(root, ticket_name):
    rel_ticket = "docs/tickets/%s/TICKET.md" % ticket_name
    ticket_file = abs_path(root, rel_ticket)
    if not os.path.lexists(ticket_file):
        raise SelectError("工单不存在：%s" % ticket_name)
    return plan_from_ticket_file(root, ticket_file, ticket_name)


def explicit_target(root, raw_target):
    target = raw_target.replace("\\", "/")
    if "/" in target:
        match = PLAN_PATH_RE.fullmatch(target)
        if not match:
            raise SelectError("计划路径无效或越界：%s" % raw_target)
        require_existing_non_dir(root, target)
        return target
    if not SAFE_NAME_RE.fullmatch(target):
        raise SelectError("ticket 编号无效：%s" % raw_target)
    rel = current_plan_from_ticket(root, target)
    if rel is None:
        raise SelectError("工单 %s 当前没有计划" % target)
    return rel


def worktree_state(root, rel):
    full = abs_path(root, rel)
    try:
        info = os.lstat(full)
    except FileNotFoundError:
        return "M", False
    if stat.S_ISREG(info.st_mode):
        return "F", bool(info.st_mode & 0o111)
    if stat.S_ISLNK(info.st_mode):
        return "L", False
    return "O", False


def filter_info(root, rel):
    data = git_bytes(root, ["check-attr", "-z", "filter", "--", rel])
    parts = data.split(b"\0")
    if len(parts) != 4 or parts[-1] != b"" or parts[1] != b"filter":
        raise SelectError("无法解析 check-attr 输出：%s" % rel)
    if parts[0] != os.fsencode(rel):
        raise SelectError("check-attr 返回了意外路径：%s" % rel)
    return parts[2]


def has_filter_driver(root, info):
    data = git_bytes(root, ["config", "--null", "--list", "--name-only"])
    keys = data.split(b"\0")
    if keys and keys[-1] == b"":
        keys = keys[:-1]
    wanted_clean = b"filter." + info + b".clean"
    wanted_process = b"filter." + info + b".process"
    return wanted_clean in keys or wanted_process in keys


def parse_head_entry(root, rel):
    data = git_bytes(root, ["ls-tree", "-z", "HEAD", "--", rel])
    records = [part for part in data.split(b"\0") if part]
    if not records:
        return None
    if len(records) != 1 or b"\t" not in records[0]:
        raise SelectError("无法确定 HEAD 条目：%s" % rel)
    meta, _path = records[0].split(b"\t", 1)
    fields = meta.split()
    if len(fields) != 3:
        raise SelectError("无法解析 HEAD 条目：%s" % rel)
    return fields[0].decode("ascii"), fields[1].decode("ascii"), fields[2].decode("ascii")


def plan_differs_from_head(root, rel):
    entry = parse_head_entry(root, rel)
    state, executable = worktree_state(root, rel)
    if entry is None:
        return True
    mode_s, kind, oid = entry
    try:
        mode = int(mode_s, 8)
    except ValueError:
        raise SelectError("不支持的 HEAD 模式：%s" % mode_s)
    if kind == "blob" and (mode & 0o170000) == 0o100000:
        info = filter_info(root, rel)
        if has_filter_driver(root, info):
            raise SelectError("外部 clean/process filter 已配置，拒绝哈希比较：%s" % rel)
        if state != "F":
            return True
        if bool(mode & 0o111) != executable:
            return True
        digest = git_bytes(root, ["hash-object", "--path=" + rel, "--", rel]).strip()
        return digest.decode("ascii", "replace") != oid
    if kind == "blob" and (mode & 0o170000) == 0o120000:
        if state != "L":
            return True
        target = git_bytes(root, ["cat-file", "blob", oid])
        link = os.readlink(os.fsencode(abs_path(root, rel)))
        return target != link
    return True


def default_target(root):
    planned = []
    tickets_dir = os.path.join(root, "docs", "tickets")
    try:
        names = sorted(os.listdir(tickets_dir))
    except FileNotFoundError:
        names = []
    except OSError as exc:
        raise SelectError("无法列出 docs/tickets：%s" % exc)
    for name in names:
        ticket_file = os.path.join(tickets_dir, name, "TICKET.md")
        if not os.path.lexists(ticket_file):
            continue
        rel = plan_from_ticket_file(root, ticket_file, name)
        if rel is not None:
            planned.append(rel)
    candidates = sorted(rel for rel in planned if plan_differs_from_head(root, rel))
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise SelectError("没有未提交的 ticket 当前计划")
    raise MultiplePlans(candidates)


def main(argv):
    if any(value in ("-h", "--help") for value in argv):
        sys.stdout.write(USAGE)
        return 0
    if len(argv) > 1:
        sys.stderr.write("select_plan.py：多余参数；最多只接受一个 TARGET\n")
        return 1
    if argv and (not argv[0] or argv[0].startswith("-")):
        sys.stderr.write("select_plan.py：未知选项或空参数：%s\n" % (argv[0] or "''"))
        return 1
    try:
        root = find_root()
        rel = explicit_target(root, argv[0]) if argv else default_target(root)
        sys.stdout.write(rel + "\n")
        return 0
    except MultiplePlans as exc:
        sys.stderr.write("发现多个未提交的 ticket 当前计划：\n")
        for path in exc.paths:
            sys.stderr.write("  %s\n" % path)
        sys.stderr.write("请使用 /loop-review plan <ticket> 指定。\n")
        return 2
    except SelectError as exc:
        sys.stderr.write("select_plan.py：%s\n" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
