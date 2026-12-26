"""远端同步的 HTTP 传输层（不碰本地库，时机和合并策略在 pipelines）。

只访问三个需要鉴权的接口：``/sync/stat``、``/sync/pull``、``/sync/push``。
一次请求只属于一条流：``table`` 为 line/best/model/tr；tr 必带 modelId。
每个成功响应都是 ``{"status": 200, "message": "ok", "data": {...}}``。
同一条 HTTP 调用最多尝试 3 次（首次 + 2 次重试），120 秒内没有任何响应才超时。
4xx 是请求/鉴权问题，不盲目重试；5xx、超时、断网、响应体截断、坏 JSON 才重试。
例外：HTTP 429 且信封 status=429、code=d1_daily_quota_exceeded 是 D1 每日配额终态，
立即抛 ``QuotaExceededError``，只尝试 1 次、不等待、不重试。
"""

from __future__ import annotations

import http.client
import json
import math
import numbers
import re
import socket
import time
import urllib.error
import urllib.request

from .. import __version__
from ..utils import env


def _env_int(key: str, default: int) -> int:
    """读正整数环境变量：未设、空、非整数或非正数时回退默认值。"""
    text = (env.get(key) or "").strip()
    if not (text.isascii() and text.isdigit()):
        return default
    value = int(text)
    return value if value > 0 else default


# 拉取分页（默认 1000，可由环境变量覆盖）
CHUNK = _env_int(env.SYNC_CHUNK, 1000)
# 推送分页比拉取小得多（默认 250，可由环境变量覆盖）：pushTr 一个 D1 batch 里 = 每行一条
# tr upsert + 每个不同 line_id 一条 best upsert，语句数约为行数的两倍；D1 对单次调用的
# 查询数有上限，默认值按容量余量取。
PUSH_CHUNK = _env_int(env.SYNC_PUSH_CHUNK, 250)
# 相邻两次 /sync/push 之间的间隔：连续大页推送会把服务端压出 500/503
PUSH_GAP = 0.3
# 自报身份的 UA：默认的 Python-urllib UA 会被 Cloudflare Bot Fight Mode 拦成 403 error 1010
USER_AGENT = f"zhsub/{__version__}"
TIMEOUT = 120.0
_ATTEMPTS = 3
# 每次重试前的等待（最后一次重试后不等）：给瞬时 5xx / 网络抖动一个恢复窗口
_BACKOFF = (0.5, 1.5)


class RemoteError(RuntimeError):
    """一次同步请求在允许的尝试内没有得到可用响应。"""


class QuotaExceededError(RemoteError):
    """Worker 明确回报 D1 每日免费配额用尽（HTTP 429 + 机器可读 code）。"""

    _TEXT = {
        "write": "D1 每日免费配额已用尽（写入配额）",
        "read": "D1 每日免费配额已用尽（读取配额）",
    }

    def __init__(self, path: str, quota: str | None = None) -> None:
        self.path = path
        self.quota = quota if quota in ("read", "write") else None
        super().__init__(self._text())

    def _text(self) -> str:
        return self._TEXT.get(self.quota, "D1 每日免费配额已用尽")

    def __str__(self) -> str:
        return self._text()


_QUOTA_CODE = "d1_daily_quota_exceeded"
_QUOTA_TYPE = re.compile(r"daily row (read|write) limit", re.IGNORECASE)


def enabled() -> bool:
    """两个变量都非空才启用；同步是可选行为。"""
    return bool(env.get("ZHSUB_SYNC_URL") and env.get("ZHSUB_SYNC_TOKEN"))


def _stream(table: str, model_id: str | None) -> dict:
    if table == "tr":
        if not isinstance(model_id, str) or not model_id:
            raise ValueError("tr 请求必须带 modelId")
        return {"table": "tr", "modelId": model_id}
    if table not in ("line", "best", "model"):
        raise ValueError(f"未知同步表: {table}")
    if model_id is not None:
        raise ValueError(f"{table} 请求不能带 modelId")
    return {"table": table}


def _body_hint(raw: bytes, limit: int = 120) -> str:
    """用已读的原始响应字节生成错误摘要；纯函数，不再触碰响应流。"""
    text = raw.decode("utf-8", "replace").strip().replace("\n", " ")
    return f" {text[:limit]}" if text else ""


def _quota_from_body(raw: bytes) -> tuple[bool, str | None]:
    """用已读的错误响应字节识别配额契约；message 只用来区分读/写配额。

    只有合法 JSON 对象、数字 status=429、code 完全匹配才算配额；
    坏 JSON、HTML、缺字段或 status 不是数字 429 都返回 (False, None)。
    """
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False, None
    if not isinstance(value, dict):
        return False, None
    status = value.get("status")
    if isinstance(status, bool) or not isinstance(status, (int, float)) or status != 429:
        return False, None
    if value.get("code") != _QUOTA_CODE:
        return False, None
    message = value.get("message")
    quota = None
    if isinstance(message, str):
        found = _QUOTA_TYPE.search(message)
        if found:
            quota = found.group(1).lower()
    return True, quota


def _post(path: str, payload: dict) -> dict:
    url = (env.get("ZHSUB_SYNC_URL") or "").rstrip("/") + path
    token = env.get("ZHSUB_SYNC_TOKEN") or ""
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    last = "no response"
    hint = ""  # 响应体只有读一次才有内容（同一个 HTTPError 对象重试时已被消费）
    for attempt in range(_ATTEMPTS):
        req = urllib.request.Request(  # noqa: S310 - URL 来自本机 .env
            url, data=body, method="POST",
            headers={"content-type": "application/json",
                     "authorization": f"Bearer {token}",
                     "user-agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310
                raw = resp.read()
            value = json.loads(raw.decode("utf-8"))
            if not isinstance(value, dict):
                raise ValueError("响应不是 JSON 对象")
            if value.get("status") != 200 or value.get("message") != "ok":
                raise ValueError("响应信封不是成功状态")
            data = value.get("data")
            if not isinstance(data, dict):
                raise ValueError("响应 data 不是 JSON 对象")
            return data
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
            except Exception:  # noqa: BLE001 - 读不到响应体就只报状态码
                raw = b""
            if not isinstance(raw, (bytes, bytearray)):
                raw = b""
            raw = bytes(raw)
            hint = _body_hint(raw) or hint
            last = f"HTTP {exc.code}{hint}"
            if exc.code == 429:
                is_quota, quota = _quota_from_body(raw)
                if is_quota:
                    raise QuotaExceededError(path, quota) from exc
            if 400 <= exc.code < 500:
                raise RemoteError(f"{path}: {last}") from exc
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError,
                socket.timeout, OSError, UnicodeDecodeError, ValueError) as exc:
            last = f"{type(exc).__name__}: {exc}"
        if attempt + 1 < _ATTEMPTS:
            time.sleep(_BACKOFF[min(attempt, len(_BACKOFF) - 1)])
    raise RemoteError(f"{path}: {last}（已尝试 {_ATTEMPTS} 次）")


def _wire_score(value):
    """JSON 容不下 NaN/Infinity：这类数值分数发成 null，让云端逐条 invalid_score。"""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return value
    try:
        return value if math.isfinite(float(value)) else None
    except (OverflowError, TypeError, ValueError):
        return None


def _text(value, where: str) -> str:
    if not isinstance(value, str):
        raise RemoteError(f"{where} 应为字符串")
    return value


def stat(table: str, model_id: str | None = None, local_rev: str | None = None) -> str | None:
    """返回 localRev 之后的下一条 rev；没有则为 None。"""
    payload = _stream(table, model_id)
    if local_rev is not None:
        payload["localRev"] = local_rev
    data = _post("/sync/stat", payload)
    value = data.get("nextRev")
    if value is None:
        return None
    return _text(value, "nextRev")


def pull(table: str, model_id: str | None, rev: str, cursor: str | None = None) -> dict:
    """拉目标 rev 的一页（≤ CHUNK 行，默认 1000）；只有最后才返回 nextRev。"""
    if not isinstance(rev, str) or not rev:
        raise ValueError("pull 需要 rev")
    payload = _stream(table, model_id)
    payload["rev"] = rev
    if cursor is not None:
        payload["cursor"] = cursor
    data = _post("/sync/pull", payload)
    rows, nxt, next_rev = data.get("rows"), data.get("cursor"), data.get("nextRev")
    if not isinstance(rows, list) or len(rows) > CHUNK:
        raise RemoteError(f"pull.rows 应为不超过 {CHUNK} 行的数组")
    if any(not isinstance(row, dict) for row in rows):
        raise RemoteError("pull.rows 的元素应为对象")
    if nxt is not None and not isinstance(nxt, str):
        raise RemoteError("pull.cursor 应为字符串或 null")
    if next_rev is not None and not isinstance(next_rev, str):
        raise RemoteError("pull.nextRev 应为字符串或 null")
    if nxt is not None and next_rev is not None:
        raise RemoteError("pull 还有下一页时不应给 nextRev")
    return {"rows": rows, "cursor": nxt, "nextRev": next_rev}


def push(table: str, model_id: str | None, rows: list[dict]) -> dict:
    """推一个流的一批（≤ CHUNK 行，默认 1000）；返回顶层 rev 和与输入等长、同序的 results。"""
    if table not in ("line", "tr"):
        raise ValueError("只有 line/tr 可以 push")
    if not isinstance(rows, list) or len(rows) > CHUNK:
        raise ValueError(f"push 一批最多 {CHUNK} 行")
    payload = _stream(table, model_id)
    if table == "tr":
        payload["rows"] = [{**row, "score": _wire_score(row.get("score"))} for row in rows]
    else:
        payload["rows"] = rows
    data = _post("/sync/push", payload)
    results = data.get("results")
    if not isinstance(results, list) or len(results) != len(rows):
        raise RemoteError("push.results 应与提交的 rows 等长")
    for i, item in enumerate(results):
        if not isinstance(item, dict):
            raise RemoteError(f"push.results[{i}] 应为对象")
        if not isinstance(item.get("id"), str) or not item["id"]:
            raise RemoteError(f"push.results[{i}].id 不合法")
        if item.get("status") == "rejected":
            reasons = (("invalid_score", "invalid_translation") if table == "tr"
                       else ("invalid_source", "invalid_language"))
            if (item.get("reason") not in reasons
                    or "rev" not in item or item["rev"] is not None):
                raise RemoteError(f"push.results[{i}] 的拒绝回执不合法")
            continue
        if item.get("status") not in ("written", "unchanged", "conflict"):
            raise RemoteError(f"push.results[{i}].status 不合法")
        if not isinstance(item.get("rev"), str) or not item["rev"]:
            raise RemoteError(f"push.results[{i}].rev 不合法")
    top = data.get("rev")
    if top is not None and not isinstance(top, str):
        raise RemoteError("push.rev 应为字符串或 null")
    return {"rev": top, "results": results}
