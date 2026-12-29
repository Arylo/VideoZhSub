#!/usr/bin/env node
'use strict';

// Independent Node.js implementation of ../SKILL.md section "1.5 计划选择脚本".
// Requires Node.js 8.17+ and never writes the repository or the Git index.

const { spawnSync } = require('child_process');
const { TextDecoder } = require('util');
const fs = require('fs');
const path = require('path');

const USAGE = `用法：select_plan.js [TARGET]

  TARGET 省略时，选择唯一一个相对 HEAD 有未提交改动的 ticket 当前计划。
  TARGET 可以是 ticket 编号，或允许的 ticket/milestone 计划路径（不要求未提交）。
  支持 -h / --help（任意位置）；其他选项和多余参数均报错。

退出码：0 已选择（stdout 一行路径）；1 没有候选或出错；2 有多个默认候选。
`;

const SAFE_NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const LINK_RE = /^\[PLAN-([1-9][0-9]*)\]\(plan\/PLAN-([1-9][0-9]*)\.md\)$/;
const PLAN_PATH_RE = /^docs\/(tickets|milestones)\/([A-Za-z0-9][A-Za-z0-9._-]*)\/plan\/PLAN-([1-9][0-9]*)\.md$/;
const PLAN_PREFIX = '- 当前计划：';

class SelectError extends Error {}
class MultiplePlans extends SelectError {
  constructor(paths) {
    super('multiple plans');
    this.paths = paths;
  }
}

function gitEnv() {
  return {
    ...process.env,
    GIT_NO_LAZY_FETCH: '1',
    GIT_OPTIONAL_LOCKS: '0',
    GIT_TERMINAL_PROMPT: '0',
  };
}

function gitResult(root, args, options = {}) {
  const gitArgs = root === null ? args : ['-C', root, ...args];
  const result = spawnSync('git', gitArgs, {
    cwd: root === null ? process.cwd() : root,
    env: gitEnv(),
    encoding: 'buffer',
    input: options.input,
  });
  if (result.error) {
    throw new SelectError(`无法运行 git：${result.error.message}`);
  }
  return result;
}

function gitBuffer(root, args) {
  const result = gitResult(root, args);
  if (result.status !== 0) {
    const detail = result.stderr.toString('utf8').trim() || `exit ${result.status}`;
    throw new SelectError(`git ${args.slice(0, 2).join(' ')} 失败：${detail}`);
  }
  return result.stdout;
}

function findRoot() {
  const result = gitResult(null, ['rev-parse', '--show-toplevel']);
  if (result.status !== 0) {
    const detail = result.stderr.toString('utf8').trim();
    throw new SelectError(`不在 Git 工作区中${detail ? '：' + detail : ''}`);
  }
  const root = result.stdout.toString('utf8').replace(/\r?\n$/, '');
  if (!root) {
    throw new SelectError('无法取得 Git 工作区根目录');
  }
  return root;
}

function absPath(root, rel) {
  return path.join(root, ...rel.split('/'));
}

function readText(file) {
  let bytes;
  try {
    bytes = fs.readFileSync(file);
  } catch (error) {
    throw new SelectError(`无法读取 ${file}：${error.message}`);
  }
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch (error) {
    throw new SelectError(`${file} 不是有效的 UTF-8：${error.message}`);
  }
}

function currentPlanValue(text) {
  const boundary = /^## /m.exec(text);
  const head = boundary ? text.slice(0, boundary.index) : text;
  const values = [];
  for (const rawLine of head.split('\n')) {
    const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine;
    if (line.startsWith(PLAN_PREFIX)) {
      values.push(line.slice(PLAN_PREFIX.length).trim());
    }
  }
  if (values.length !== 1) {
    throw new SelectError('元数据「当前计划」必须恰好出现一次');
  }
  return values[0];
}

function lstatOrNull(file) {
  try {
    return fs.lstatSync(file);
  } catch (error) {
    if (error.code === 'ENOENT' || error.code === 'ENOTDIR') {
      return null;
    }
    throw new SelectError(`无法访问 ${file}：${error.message}`);
  }
}

function requireExistingNonDir(root, rel) {
  const full = absPath(root, rel);
  const info = lstatOrNull(full);
  if (info === null) {
    throw new SelectError(`计划文件不存在：${rel}`);
  }
  if (info.isDirectory()) {
    throw new SelectError(`计划路径是目录：${rel}`);
  }
}

function planFromTicketFile(root, ticketFile, ticketName) {
  let text;
  try {
    text = readText(ticketFile);
  } catch (error) {
    throw new SelectError(`无法读取工单 ${ticketName}：${error.message}`);
  }
  const value = currentPlanValue(text);
  if (value === '无') {
    return null;
  }
  const match = LINK_RE.exec(value);
  if (!match || match[1] !== match[2]) {
    throw new SelectError(`工单 ${ticketName} 的「当前计划」格式无效：${JSON.stringify(value)}`);
  }
  const rel = `docs/tickets/${ticketName}/plan/PLAN-${match[1]}.md`;
  requireExistingNonDir(root, rel);
  return rel;
}

function currentPlanFromTicket(root, ticketName) {
  const ticketFile = absPath(root, `docs/tickets/${ticketName}/TICKET.md`);
  if (lstatOrNull(ticketFile) === null) {
    throw new SelectError(`工单不存在：${ticketName}`);
  }
  return planFromTicketFile(root, ticketFile, ticketName);
}

function explicitTarget(root, rawTarget) {
  const target = rawTarget.replace(/\\/g, '/');
  if (target.includes('/')) {
    if (!PLAN_PATH_RE.test(target)) {
      throw new SelectError(`计划路径无效或越界：${rawTarget}`);
    }
    requireExistingNonDir(root, target);
    return target;
  }
  if (!SAFE_NAME_RE.test(target)) {
    throw new SelectError(`ticket 编号无效：${rawTarget}`);
  }
  const rel = currentPlanFromTicket(root, target);
  if (rel === null) {
    throw new SelectError(`工单 ${target} 当前没有计划`);
  }
  return rel;
}

function worktreeState(root, rel) {
  const info = lstatOrNull(absPath(root, rel));
  if (info === null) {
    return { state: 'M', executable: false };
  }
  if (info.isFile()) {
    return { state: 'F', executable: (info.mode & 0o111) !== 0 };
  }
  if (info.isSymbolicLink()) {
    return { state: 'L', executable: false };
  }
  return { state: 'O', executable: false };
}

function splitNul(buffer) {
  const parts = [];
  let start = 0;
  for (;;) {
    const index = buffer.indexOf(0, start);
    if (index < 0) {
      parts.push(buffer.subarray(start));
      break;
    }
    parts.push(buffer.subarray(start, index));
    start = index + 1;
  }
  return parts;
}

function filterInfo(root, rel) {
  const data = gitBuffer(root, ['check-attr', '-z', 'filter', '--', rel]);
  const parts = splitNul(data);
  if (
    parts.length !== 4 ||
    parts[3].length !== 0 ||
    parts[1].toString('latin1') !== 'filter'
  ) {
    throw new SelectError(`无法解析 check-attr 输出：${rel}`);
  }
  if (!parts[0].equals(Buffer.from(rel, 'utf8'))) {
    throw new SelectError(`check-attr 返回了意外路径：${rel}`);
  }
  return parts[2];
}

function hasFilterDriver(root, info) {
  const data = gitBuffer(root, ['config', '--null', '--list', '--name-only']);
  const keys = splitNul(data);
  if (keys.length && keys[keys.length - 1].length === 0) {
    keys.pop();
  }
  const prefix = Buffer.concat([Buffer.from('filter.', 'latin1'), info]);
  const wantedClean = Buffer.concat([prefix, Buffer.from('.clean', 'latin1')]);
  const wantedProcess = Buffer.concat([prefix, Buffer.from('.process', 'latin1')]);
  return keys.some((key) => key.equals(wantedClean) || key.equals(wantedProcess));
}

function parseHeadEntry(root, rel) {
  const data = gitBuffer(root, ['ls-tree', '-z', 'HEAD', '--', rel]);
  const records = splitNul(data).filter((part) => part.length > 0);
  if (records.length === 0) {
    return null;
  }
  if (records.length !== 1) {
    throw new SelectError(`无法确定 HEAD 条目：${rel}`);
  }
  const tab = records[0].indexOf(9);
  if (tab < 0) {
    throw new SelectError(`无法解析 HEAD 条目：${rel}`);
  }
  const fields = records[0].subarray(0, tab).toString('ascii').split(' ');
  if (fields.length !== 3) {
    throw new SelectError(`无法解析 HEAD 条目：${rel}`);
  }
  return { mode: fields[0], kind: fields[1], oid: fields[2] };
}

function planDiffersFromHead(root, rel) {
  const entry = parseHeadEntry(root, rel);
  const worktree = worktreeState(root, rel);
  if (entry === null) {
    return true;
  }
  const mode = Number.parseInt(entry.mode, 8);
  if (Number.isNaN(mode)) {
    throw new SelectError(`不支持的 HEAD 模式：${entry.mode}`);
  }
  if (entry.kind === 'blob' && (mode & 0o170000) === 0o100000) {
    const info = filterInfo(root, rel);
    if (hasFilterDriver(root, info)) {
      throw new SelectError(`外部 clean/process filter 已配置，拒绝哈希比较：${rel}`);
    }
    if (worktree.state !== 'F') {
      return true;
    }
    if (((mode & 0o111) !== 0) !== worktree.executable) {
      return true;
    }
    const digest = gitBuffer(root, ['hash-object', '--path=' + rel, '--', rel])
      .toString('ascii')
      .trim();
    return digest !== entry.oid;
  }
  if (entry.kind === 'blob' && (mode & 0o170000) === 0o120000) {
    if (worktree.state !== 'L') {
      return true;
    }
    const target = gitBuffer(root, ['cat-file', 'blob', entry.oid]);
    let link;
    try {
      link = fs.readlinkSync(absPath(root, rel), { encoding: 'buffer' });
    } catch (error) {
      throw new SelectError(`无法读取符号链接 ${rel}：${error.message}`);
    }
    return !Buffer.isBuffer(link) || !target.equals(link);
  }
  return true;
}

function defaultTarget(root) {
  const planned = [];
  const ticketsDir = path.join(root, 'docs', 'tickets');
  let names;
  try {
    names = fs.readdirSync(ticketsDir).sort();
  } catch (error) {
    if (error.code === 'ENOENT') {
      names = [];
    } else {
      throw new SelectError(`无法列出 docs/tickets：${error.message}`);
    }
  }
  for (const name of names) {
    const ticketFile = path.join(ticketsDir, name, 'TICKET.md');
    if (lstatOrNull(ticketFile) === null) {
      continue;
    }
    const rel = planFromTicketFile(root, ticketFile, name);
    if (rel !== null) {
      planned.push(rel);
    }
  }
  const candidates = planned
    .filter((rel) => planDiffersFromHead(root, rel))
    .sort();
  if (candidates.length === 1) {
    return candidates[0];
  }
  if (candidates.length === 0) {
    throw new SelectError('没有未提交的 ticket 当前计划');
  }
  throw new MultiplePlans(candidates);
}

function main(argv) {
  if (argv.some((value) => value === '-h' || value === '--help')) {
    process.stdout.write(USAGE);
    return 0;
  }
  if (argv.length > 1) {
    process.stderr.write('select_plan.js：多余参数；最多只接受一个 TARGET\n');
    return 1;
  }
  if (argv.length === 1 && (argv[0] === '' || argv[0].startsWith('-'))) {
    process.stderr.write(`select_plan.js：未知选项或空参数：${argv[0] || "''"}\n`);
    return 1;
  }
  try {
    const root = findRoot();
    const rel = argv.length === 1 ? explicitTarget(root, argv[0]) : defaultTarget(root);
    process.stdout.write(rel + '\n');
    return 0;
  } catch (error) {
    if (error instanceof MultiplePlans) {
      process.stderr.write('发现多个未提交的 ticket 当前计划：\n');
      for (const file of error.paths) {
        process.stderr.write(`  ${file}\n`);
      }
      process.stderr.write('请使用 /loop-review plan <ticket> 指定。\n');
      return 2;
    }
    if (error instanceof SelectError) {
      process.stderr.write(`select_plan.js：${error.message}\n`);
      return 1;
    }
    throw error;
  }
}

process.exitCode = main(process.argv.slice(2));
