"""本地 GGUF 文本模型的会话引擎（CrispASR ChatSession / llama.cpp / Vulkan）。

这里只做**引擎**的事：开会话、显存不够退 CPU、会话失效重开、分批 + 去重、
进度与计时、会话缓存。**怎么问、怎么解析**属于模型自己：
见 ``modelhub/adapters/roles.py`` 的 ``GGUFProtocol``（prompt / 批次格式 / 回复解析），
由各适配器的 ``load()`` 作为 ``protocol`` 传进来。

两个用途：``clean``（去语气词/噪音）与 ``translate``（逐行翻译）。
同一个进程里清洗先跑、翻译复用同一份模型缓存，但各自持有会话（KV cache 不混用）。
"""

from __future__ import annotations

import contextlib
import os
import time

from ..utils import env
from ..modelhub.params import model_path
from ..utils.gguf import gguf_meta
from ..utils.text import (meaningless, plausible_clean, plausible_translation,
                    regex_clean, strip_think, uniquify)


@contextlib.contextmanager
def _silent_fds():
    """llama.cpp 加载模型时会把整份元数据和每层分配全打到 stderr，这里临时封掉。"""
    devnull = old_out = old_err = None
    try:
        devnull = open(os.devnull, "w", encoding="utf-8")
        old_out, old_err = os.dup(1), os.dup(2)
        os.dup2(devnull.fileno(), 1)
        os.dup2(devnull.fileno(), 2)
    except Exception:  # noqa: BLE001
        devnull = None
    try:
        yield
    finally:
        if devnull is not None:
            try:
                os.dup2(old_out, 1)
                os.dup2(old_err, 2)
            finally:
                for fd in (old_out, old_err):
                    try:
                        os.close(fd)
                    except Exception:  # noqa: BLE001
                        pass
                devnull.close()


# 上下文长度：默认 4096（不是 llama.cpp 的 8192）—— 780M 核显/12GB UMA 上
# ASR + 对齐器 + 两个文本模型同时驻留时，8192 会直接 OOM；字幕每批才 20 行，够用。
# 想要更长就改这里的 DEFAULT_N_CTX（会跟别的模型抢显存）。
DEFAULT_N_CTX = 4096


def _default_protocol():
    """没传适配器协议时的兜底（GGUF 默认 prompt/解析）。"""
    from videosub.modelhub.adapters.roles import GGUFProtocol

    return GGUFProtocol()


class LocalLLM:
    """一条 GGUF 会话，清洗与翻译共用。失败就静默降级，不阻断主流程。"""

    def __init__(self, cfg: dict, log=print, path: str | None = None, role: str = "",
                 gpu_layers: int | None = None, label: str | None = None,
                 protocol=None):
        self.cfg = cfg
        self.log = log
        self.role = role
        self.tag = label            # 日志里的名字（TranslateGemma / Hy-MT3 …）
        self.protocol = protocol or _default_protocol()
        self.last_sec_per_line: list[float | None] = []   # 与 translate() 的输入等长
        self._single_prompt = self.protocol.single_mode()
        ccfg = (cfg.get("llm", {}) or {})
        self.batch = max(1, int(ccfg.get("batch_lines", 20)))
        self.temperature = float(ccfg.get("temperature", 0.0))
        self.max_tokens_per_line = int(ccfg.get("max_tokens_per_line", 96))
        self.chat = None
        self.error = ""
        self.label = self.tag or "LLM"
        if gpu_layers is None:
            gpu_layers = ccfg.get("n_gpu_layers", -1)
        self.layers = int(gpu_layers)
        self.cpu_only = self.layers == 0
        if path:
            path = os.path.expandvars(os.path.expanduser(path))
        path = path or model_path(cfg)
        self.path = path
        if not path:
            self.error = "找不到文本 GGUF 模型"
            return
        self.label = f"{self.label}/{role}" if role else self.label
        # 和 ASR 同样的坑：780M 的 coopmat 内核在 Vulkan 下会直接崩
        env.set_default(env.GGML_VK_DISABLE_COOPMAT, "1")
        try:
            self._open(self.layers)
        except Exception as exc:  # noqa: BLE001
            self.error = f"加载失败: {exc}"
            self.chat = None
            # 核显显存（UMA ~12GB）被 ASR+对齐器+另一路模型占满时，
            # llama_model_load_from_file 会报 ErrorOutOfDeviceMemory。
            # 这时退回 CPU 跑，总比整路空转强。
            if self.layers != 0:
                try:
                    self._open(0)
                    self.cpu_only = True
                    self.log(f"  [{self.label}] 显存不够（{exc}），改用 CPU")
                except Exception as exc2:  # noqa: BLE001
                    self.error = f"加载失败: {exc2}"
                    self.chat = None

    def _open(self, layers: int) -> None:
        """按给定 GPU 层数开会话；失败直接抛。"""
        import crispasr

        ccfg = (self.cfg.get("llm", {}) or {})
        t0 = time.time()
        with _silent_fds():
            chat = crispasr.ChatSession(
                self.path,
                n_threads=int(ccfg.get("n_threads")
                              or (self.cfg.get("asr", {}) or {}).get("n_threads") or 8),
                n_ctx=int(ccfg.get("n_ctx", DEFAULT_N_CTX)),
                n_batch=int(ccfg.get("n_batch", 512)),
                n_gpu_layers=layers,
            )
        self.chat = chat
        self.layers = layers
        meta = gguf_meta(self.path)
        self.log(f"  [{self.label}] 就绪 ({time.time() - t0:.1f}s, ctx={chat.n_ctx}, "
                 f"GPU 层 {'全部' if layers < 0 else layers}) "
                 f"模型={os.path.basename(self.path)} ({meta['arch']}, {meta['size_gb']}GB)")

    @property
    def usable(self) -> bool:
        return self.chat is not None

    # ── 问一次（批次） ──────────────────────────────────────────────────────
    def _run(self, system: str, lines: list[str],
             temperature: float | None = None) -> dict[int, str]:
        temp = self.temperature if temperature is None else float(temperature)
        try:
            return self._generate(system, lines, temp)
        except Exception as exc:  # noqa: BLE001
            # 显存被撑爆后 Vulkan 会话会永久失效（每批都抛 0xe06d7363），
            # 关掉重开一次 CPU 会话还能救回来。
            if not self._recover(exc):
                raise
            return self._generate(system, lines, temp)

    def _generate(self, system: str, lines: list[str], temp: float) -> dict[int, str]:
        payload = self.protocol.payload(lines)
        reply = self.chat.generate(
            [{"role": "system", "content": system},
             {"role": "user", "content": payload}],
            max_tokens=max(256, len(lines) * self.max_tokens_per_line),
            temperature=temp,
            top_k=1 if temp <= 0 else 40,
            top_p=1.0 if temp <= 0 else 0.95,
        )
        return self.protocol.parse_reply(reply, len(lines))

    def _recover(self, exc: BaseException) -> bool:
        """会话出错就关掉，换 CPU 重开一次；只尝试一次，免得无限循环。"""
        if self.cpu_only or not self.path:
            return False
        self.log(f"  [{self.label}] 会话出错（{exc}），改用 CPU 重开")
        self.close()
        try:
            self._open(0)
            self.cpu_only = True
            return True
        except Exception as exc2:  # noqa: BLE001
            self.error = f"CPU 重开失败: {exc2}"
            self.chat = None
            return False

    # ── 对外：清洗 ─────────────────────────────────────────────────────────
    def clean(self, texts: list[str]) -> tuple[list[str | None], dict]:
        cleaned, report, _pieces = self.clean_detailed(texts)
        return cleaned, report

    def clean_detailed(self, texts: list[str]) -> tuple[list[str | None], dict, list[list[dict]]]:
        """按标点把小句拆开逐句清洗。

        返回 (每行的清洗结果, 报告, 小句明细) — 明细供多模型融合：
            pieces[i] = [{"clause": 原小句, "out": 清洗后小句或 None}]
        小模型面对整行时，为了删一个「あの」经常顺手把整句改写掉；
        只给它看一小句，它就只会判断「这句是不是噪音」。
        """
        from ..utils.text import clause_split

        system = self.protocol.system_prompt("clean")
        report = {"engine": self.label if self.usable else "regex", "lines": len(texts),
                  "dropped": 0, "changed": 0, "fallback": 0, "seconds": 0.0,
                  "pieces": 0}
        if not texts:
            return [], report, []
        uniq, mapping_idx = uniquify(texts)
        if len(uniq) != len(texts):
            report["deduped"] = len(texts) - len(uniq)
            self.log(f"    [清洗] 重复台词 {report['deduped']} 行，只送 {len(uniq)} 行")

        line_pieces: list[list[int]] = []
        flat: list[str] = []
        for line in uniq:
            pieces = clause_split(line) or [line]
            idxs: list[int] = []
            for piece in pieces:
                idxs.append(len(flat))
                flat.append(piece)
            line_pieces.append(idxs)
        flat_uniq, flat_map = uniquify(flat)
        report["pieces"] = len(flat_uniq)

        cleaned_flat: list[str | None] = [None] * len(flat_uniq)
        t0 = time.time()
        for start in range(0, len(flat_uniq), self.batch):
            batch = flat_uniq[start:start + self.batch]
            mapping: dict[int, str] = {}
            if self.usable:
                try:
                    mapping = self._run(system, batch)
                except Exception as exc:  # noqa: BLE001
                    self.log(f"    [清洗] 本批失败({exc})，改用正则兜底")
            for offset, original in enumerate(batch):
                got = mapping.get(offset + 1)
                if got is None or not plausible_clean(original, got):
                    report["fallback"] += 1
                    cleaned = regex_clean(original)
                else:
                    cleaned = strip_think(got)
                # 兜底再擦一遍：小模型经常舍不得删语气词
                polished = regex_clean(cleaned)
                if polished != cleaned:
                    report["polished"] = report.get("polished", 0) + 1
                cleaned = polished
                cleaned_flat[start + offset] = None if meaningless(cleaned) else cleaned
            done = min(len(flat_uniq), start + len(batch))
            self.log(f"    [清洗] {done / len(flat_uniq) * 100:5.1f}%  "
                     f"({done}/{len(flat_uniq)} 小句)")

        result_uniq: list[str | None] = []
        detail_uniq: list[list[dict]] = []
        for idxs in line_pieces:
            parts = [cleaned_flat[flat_map[i]] for i in idxs]
            detail_uniq.append([{"clause": flat[i], "out": cleaned_flat[flat_map[i]]}
                                for i in idxs])
            if not any(parts):
                result_uniq.append(None)
                continue
            joined = "".join(p for p in parts if p).strip()
            result_uniq.append(None if (not joined or meaningless(joined)) else joined)

        report["lines"] = len(texts)
        report["dropped"] = sum(1 for i in mapping_idx if result_uniq[i] is None)
        report["changed"] = sum(1 for i, t in enumerate(texts)
                                if result_uniq[mapping_idx[i]] not in (None, t))
        report["seconds"] = time.time() - t0
        return ([result_uniq[i] for i in mapping_idx], report,
                [detail_uniq[i] for i in mapping_idx])

    # ── 对外：翻译 ─────────────────────────────────────────────────────────
    def translate(self, texts: list[str], src_code: str, tgt_code: str,
                  temperature: float | None = None) -> list[str | None]:
        """返回与输入等长的译文列表；None = 这一行没翻出来（交给别的引擎）。"""
        if not self.usable:
            return [None] * len(texts)
        if self._single_prompt:
            return self._translate_single(texts, src_code, tgt_code, temperature)
        system = self.protocol.system_prompt("translate", src_code, tgt_code)
        tgt_is_cjk = (tgt_code or "").lower().startswith(("zh", "ja", "ko", "yue"))
        uniq, mapping_idx = uniquify(texts)
        out_uniq: list[str | None] = [None] * len(uniq)
        sec_uniq: list[float | None] = [None] * len(uniq)
        for start in range(0, len(uniq), self.batch):
            batch = uniq[start:start + self.batch]
            mapping: dict[int, str] = {}
            t_batch = time.time()
            try:
                mapping = self._run(system, batch, temperature=temperature)
            except Exception as exc:  # noqa: BLE001
                self.log(f"    [{self.label}] 本批翻译失败({exc})")
            per_line = (time.time() - t_batch) / max(len(batch), 1)
            for offset in range(len(batch)):
                sec_uniq[start + offset] = round(per_line, 3)
            for offset, original in enumerate(batch):
                got = mapping.get(offset + 1)
                if got is None:
                    continue
                got = strip_think(got)
                if meaningless(got):
                    out_uniq[start + offset] = ""
                    continue
                if plausible_translation(original, got, tgt_is_cjk, tgt_code):
                    out_uniq[start + offset] = got
            done = min(len(uniq), start + len(batch))
            self.log(f"    [{self.label}] 翻译 {done / len(uniq) * 100:5.1f}%  ({done}/{len(uniq)} 句)")
        self.last_sec_per_line = [sec_uniq[i] for i in mapping_idx]
        return [out_uniq[i] for i in mapping_idx]

    def _translate_single(self, texts: list[str], src_code: str, tgt_code: str,
                          temperature: float | None) -> list[str | None]:
        """一句一个请求（CAT-Translate 这类只认「原文直接给它」的模型）。"""
        from ..utils.text import lang_name_en, plausible_translation

        tpl = self.protocol.single_template()
        temp = self.temperature if temperature is None else float(temperature)
        tgt_is_cjk = (tgt_code or "").lower().startswith(("zh", "ja", "ko", "yue"))
        out: list[str | None] = []
        secs: list[float | None] = []
        for original in texts:
            body = tpl.format(src_en=lang_name_en(src_code), tgt_en=lang_name_en(tgt_code),
                              src_text=original)
            t_one = time.time()
            try:
                reply = self.chat.generate([{"role": "user", "content": body}],
                                           max_tokens=max(96, self.max_tokens_per_line),
                                           temperature=temp,
                                           top_k=1 if temp <= 0 else 40,
                                           top_p=1.0 if temp <= 0 else 0.95)
            except Exception as exc:  # noqa: BLE001
                self.log(f"    [{self.label}] 单句翻译失败({exc})")
                out.append(None)
                secs.append(round(time.time() - t_one, 3))
                continue
            secs.append(round(time.time() - t_one, 3))
            got = self.protocol.parse_single(reply, original)
            if got is None or not plausible_translation(original, got, tgt_is_cjk, tgt_code):
                out.append(None)
                continue
            out.append(got)
        self.last_sec_per_line = secs
        return out

    def translate_iter(self, texts: list[str], src_code: str, tgt_code: str,
                       temperature: float | None = None):
        """按批 yield [(原下标, 译文|None, 秒)]，用于「翻一批→立刻评分→入库」。

        与 translate() 的区别只在于粒度：这里每批都吐出来，调用方可以马上打分落库，
        中途崩掉的话已经翻完+评完的批次不会白跑。
        """
        if not self.usable:
            yield [(i, None, None) for i in range(len(texts))]
            return
        if self._single_prompt:
            out = self._translate_single(texts, src_code, tgt_code, temperature)
            secs = list(getattr(self, "last_sec_per_line", []) or [])
            for i, text in enumerate(out):
                yield [(i, text, secs[i] if i < len(secs) else None)]
            return

        system = self.protocol.system_prompt("translate", src_code, tgt_code)
        tgt_is_cjk = (tgt_code or "").lower().startswith(("zh", "ja", "ko", "yue"))
        uniq, mapping_idx = uniquify(texts)
        groups: dict[int, list[int]] = {}
        for orig, u in enumerate(mapping_idx):
            groups.setdefault(u, []).append(orig)
        temp = self.temperature if temperature is None else float(temperature)

        for start in range(0, len(uniq), self.batch):
            batch = uniq[start:start + self.batch]
            mapping: dict[int, str] = {}
            t_batch = time.time()
            try:
                mapping = self._run(system, batch, temperature=temp)
            except Exception as exc:  # noqa: BLE001
                self.log(f"    [{self.label}] 本批翻译失败({exc})")
            per_line = round((time.time() - t_batch) / max(len(batch), 1), 3)
            chunk: list[tuple[int, str | None, float | None]] = []
            for offset, original in enumerate(batch):
                got = mapping.get(offset + 1)
                text: str | None = None
                if got is not None:
                    got = strip_think(got)
                    if meaningless(got):
                        text = ""
                    elif plausible_translation(original, got, tgt_is_cjk, tgt_code):
                        text = got
                for orig in groups.get(start + offset, []):
                    chunk.append((orig, text, per_line))
            if chunk:
                yield chunk

    def close(self) -> None:
        if self.chat is not None:
            try:
                self.chat.close()
            except Exception:  # noqa: BLE001
                pass
            self.chat = None


_LLMS: dict[str, LocalLLM] = {}


def get_llm(cfg: dict, log=print, path: str | None = None, role: str = "",
            gpu_layers: int | None = None, label: str | None = None,
            protocol=None) -> LocalLLM:
    """按 (用途, 模型文件, GPU 层数, 名字) 缓存会话。

    清洗和翻译即使同一个模型也各开一条会话——它们各自持有 KV cache，
    互不干扰（清算是批量改写，翻译是逐行生成，混用会让缓存反复失效）。
    """
    spec = path or model_path(cfg)
    key = f"{role}|{os.path.expandvars(spec) if spec else ''}|{gpu_layers}|{label or ''}"
    if key not in _LLMS:
        _LLMS[key] = LocalLLM(cfg, log=log, path=path, role=role,
                              gpu_layers=gpu_layers, label=label, protocol=protocol)
    return _LLMS[key]


def release_llm(role: str | None = None) -> None:
    """role=None 全释放；给定 role 只释放那类会话（清洗用完就放，省内存）。"""
    for key in list(_LLMS):
        if role is not None and not key.startswith(f"{role}|"):
            continue
        _LLMS[key].close()
        _LLMS.pop(key, None)


def release_clean_llms() -> None:
    release_llm("清洗")
