"""统一命令行日志模块 videosub/utils/log.py 的核心单测。

Run: python -m unittest videosub.tests.test_log -v
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from videosub.utils import log as logmod
from videosub.utils.log import STAGES, Logger, format_line, get_logger, run_cli, silent

EXPECTED_STAGES = [
    "启动", "视频", "识别", "清洗", "翻译", "打分", "择优", "字幕", "烧字幕",
    "报告", "模型", "下载", "数据库", "迁移", "记忆", "同步", "体检", "环境", "清理",
]

INFO_LINE_RE = re.compile(r"^\d{2}:\d{2}:\d{2} \[([^]]+)\] .+$")
ERROR_LINE_RE = re.compile(r"^\d{2}:\d{2}:\d{2} \[错误\] (.*)$")
WARN_LINE_RE = re.compile(r"^\d{2}:\d{2}:\d{2} \[警告\] (.*)$")

NOW = datetime(2026, 12, 26, 18, 35, 51, 987654)


@contextlib.contextmanager
def captured():
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        yield out, err


@contextlib.contextmanager
def frozen_clock(*times):
    """固定 log 模块里 datetime.now() 的返回值（逐条记录取一个）。"""
    with mock.patch.object(logmod, "datetime") as clock:
        clock.now.side_effect = list(times)
        yield clock


class FormatLineTests(unittest.TestCase):
    def test_info_golden(self):
        self.assertEqual(
            format_line("info", "翻译", "翻译 30.0% (12/40 句)", NOW),
            "18:35:51 [翻译] 翻译 30.0% (12/40 句)",
        )

    def test_warn_golden(self):
        self.assertEqual(
            format_line("warn", "翻译", "Hy-MT 显存不够，改用 CPU", NOW),
            "18:35:51 [警告] Hy-MT 显存不够，改用 CPU",
        )

    def test_error_golden(self):
        self.assertEqual(
            format_line("error", "翻译", "不认识的引擎: bogus", NOW),
            "18:35:51 [错误] 不认识的引擎: bogus",
        )

    def test_no_date_or_milliseconds(self):
        line = format_line("info", "报告", "完成", NOW)
        self.assertEqual(line, "18:35:51 [报告] 完成")
        self.assertNotIn("2026", line)
        self.assertNotIn("987", line)
        self.assertRegex(line, r"^\d{2}:\d{2}:\d{2} \[报告\] 完成$")

    def test_time_zero_padded_24_hour(self):
        cases = [
            (datetime(2026, 1, 2, 0, 0, 0), "00:00:00"),
            (datetime(2026, 1, 2, 3, 4, 5), "03:04:05"),
            (datetime(2026, 1, 2, 9, 8, 7, 999999), "09:08:07"),
            (datetime(2026, 1, 2, 12, 34, 56), "12:34:56"),
            (datetime(2026, 1, 2, 13, 0, 0), "13:00:00"),
            (datetime(2026, 1, 2, 23, 59, 59), "23:59:59"),
        ]
        for when, stamp in cases:
            with self.subTest(stamp=stamp):
                self.assertEqual(
                    format_line("info", "翻译", "消息", when),
                    f"{stamp} [翻译] 消息",
                )

    def test_warn_and_error_ignore_stage_label(self):
        self.assertEqual(
            format_line("warn", "翻译", "注意", NOW), "18:35:51 [警告] 注意"
        )
        self.assertEqual(
            format_line("error", "翻译", "失败", NOW), "18:35:51 [错误] 失败"
        )

    def test_no_label_guessing(self):
        self.assertEqual(
            format_line("info", "翻译", "[错误] 原样保留", NOW),
            "18:35:51 [翻译] [错误] 原样保留",
        )
        self.assertEqual(
            format_line("info", "迁移", "[迁移] 原样保留", NOW),
            "18:35:51 [迁移] [迁移] 原样保留",
        )
        self.assertEqual(
            format_line("error", "翻译", "[错误] 原样保留", NOW),
            "18:35:51 [错误] [错误] 原样保留",
        )

    def test_invalid_level_raises_value_error(self):
        for level in ("debug", "warning", "", "INFO"):
            with self.subTest(level=level), self.assertRaises(ValueError):
                format_line(level, "翻译", "消息", NOW)

    def test_pure_no_stream_output_and_repeatable(self):
        with captured() as (out, err):
            first = format_line("info", "翻译", "消息", NOW)
            second = format_line("info", "翻译", "消息", NOW)
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(err.getvalue(), "")
        self.assertEqual(first, second)

    def test_when_defaults_to_now(self):
        with frozen_clock(datetime(2026, 12, 26, 18, 35, 51)) as clock:
            self.assertEqual(
                format_line("info", "翻译", "消息"), "18:35:51 [翻译] 消息"
            )
        clock.now.assert_called_once_with()


class StageVocabularyTests(unittest.TestCase):
    def test_stage_vocabulary_is_exactly_the_19_fixed_stages(self):
        self.assertEqual(list(STAGES), EXPECTED_STAGES)
        self.assertEqual(len(STAGES), 19)
        self.assertEqual(len(set(STAGES)), 19)

    def test_get_logger_binds_each_stage_and_emits_its_label(self):
        for stage in EXPECTED_STAGES:
            with self.subTest(stage=stage):
                logger = get_logger(stage)
                self.assertIsInstance(logger, Logger)
                self.assertEqual(logger.stage, stage)
                with frozen_clock(NOW), captured() as (out, err):
                    logger.info("消息")
                self.assertEqual(out.getvalue(), f"18:35:51 [{stage}] 消息\n")
                self.assertEqual(err.getvalue(), "")

    def test_unknown_stage_raises_value_error(self):
        for bad in ("", "未知", "debug", "翻译 ", " 翻译", "警告", "错误", "迁移日志", None, 1):
            with self.subTest(stage=bad), self.assertRaises(ValueError):
                get_logger(bad)

    def test_direct_logger_rejects_unknown_stage(self):
        with self.assertRaises(ValueError):
            Logger("未知")


class LoggingFlowTests(unittest.TestCase):
    def test_info_goes_to_stdout_only(self):
        with frozen_clock(NOW), captured() as (out, err):
            get_logger("翻译").info("翻译 30.0% (12/40 句)")
        self.assertEqual(out.getvalue(), "18:35:51 [翻译] 翻译 30.0% (12/40 句)\n")
        self.assertEqual(err.getvalue(), "")

    def test_warn_goes_to_stderr_only(self):
        with frozen_clock(NOW), captured() as (out, err):
            get_logger("翻译").warn("Hy-MT 显存不够，改用 CPU")
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "18:35:51 [警告] Hy-MT 显存不够，改用 CPU\n")

    def test_error_goes_to_stderr_only(self):
        with frozen_clock(NOW), captured() as (out, err):
            get_logger("翻译").error("不认识的引擎: bogus")
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "18:35:51 [错误] 不认识的引擎: bogus\n")

    def test_all_levels_use_current_time_and_single_label(self):
        log = get_logger("翻译")
        with captured() as (out, err):
            log.info("信息")
            log.warn("警告正文")
            log.error("错误正文")
        for line in out.getvalue().splitlines():
            self.assertRegex(line, INFO_LINE_RE)
            self.assertRegex(line, r"^\d{2}:\d{2}:\d{2} \[翻译\] .+$")
        for line in err.getvalue().splitlines():
            self.assertRegex(line, r"^\d{2}:\d{2}:\d{2} \[(警告|错误)\] .+$")
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertEqual(len(err.getvalue().splitlines()), 2)

    def test_streams_are_resolved_at_write_time(self):
        log = get_logger("翻译")
        first_out, first_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(first_out), contextlib.redirect_stderr(first_err):
            log.info("第一次信息")
            log.warn("第一次警告")
        second_out, second_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(second_out), contextlib.redirect_stderr(second_err):
            log.info("第二次信息")
            log.error("第二次错误")
        self.assertRegex(first_out.getvalue(), r"^\d{2}:\d{2}:\d{2} \[翻译\] 第一次信息\n$")
        self.assertRegex(first_err.getvalue(), r"^\d{2}:\d{2}:\d{2} \[警告\] 第一次警告\n$")
        self.assertRegex(second_out.getvalue(), r"^\d{2}:\d{2}:\d{2} \[翻译\] 第二次信息\n$")
        self.assertRegex(second_err.getvalue(), r"^\d{2}:\d{2}:\d{2} \[错误\] 第二次错误\n$")

    def test_each_record_is_written_then_flushed(self):
        class RecordingStream:
            def __init__(self):
                self.events = []
                self.encoding = "utf-8"

            def write(self, text):
                self.events.append(("write", text))
                return len(text)

            def flush(self):
                self.events.append(("flush",))

        log = get_logger("翻译")
        out, err = RecordingStream(), RecordingStream()
        with (
            mock.patch.object(sys, "stdout", out),
            mock.patch.object(sys, "stderr", err),
            frozen_clock(NOW, NOW, NOW, NOW),
        ):
            log.info("一行")
            log.warn("两行\n第二条")
            log.error("错误")
        self.assertEqual(
            out.events,
            [("write", "18:35:51 [翻译] 一行\n"), ("flush",)],
        )
        self.assertEqual(
            err.events,
            [
                ("write", "18:35:51 [警告] 两行\n"), ("flush",),
                ("write", "18:35:51 [警告] 第二条\n"), ("flush",),
                ("write", "18:35:51 [错误] 错误\n"), ("flush",),
            ],
        )

    def test_real_text_stream_is_flushed_immediately(self):
        buf = io.BytesIO()
        stream = io.TextIOWrapper(buf, encoding="utf-8", newline="")
        with mock.patch.object(sys, "stdout", stream), frozen_clock(NOW):
            get_logger("翻译").info("刷新")
        self.assertEqual(buf.getvalue().decode("utf-8"), "18:35:51 [翻译] 刷新\n")
        stream.detach()

    def test_unicode_encode_error_falls_back_to_stream_encoding_replace(self):
        out_buf, err_buf = io.BytesIO(), io.BytesIO()
        out = io.TextIOWrapper(out_buf, encoding="gbk", errors="strict", newline="")
        err = io.TextIOWrapper(err_buf, encoding="gbk", errors="strict", newline="")
        with (
            mock.patch.object(sys, "stdout", out),
            mock.patch.object(sys, "stderr", err),
            frozen_clock(NOW, NOW, NOW),
        ):
            log = get_logger("翻译")
            log.info("完成 ✔\n第二行 中文 ⚠")
            log.warn("注意 ✔")
        out_text = out_buf.getvalue().decode("gbk")
        err_text = err_buf.getvalue().decode("gbk")
        self.assertEqual(
            out_text,
            "18:35:51 [翻译] 完成 ?\n18:35:51 [翻译] 第二行 中文 ?\n",
        )
        self.assertEqual(err_text, "18:35:51 [警告] 注意 ?\n")
        out.detach()
        err.detach()

    def test_unicode_fallback_flushes_each_line(self):
        class GbkStream:
            encoding = "gbk"

            def __init__(self):
                self.data = ""
                self.flushes = 0

            def write(self, text):
                text.encode("gbk")
                self.data += text
                return len(text)

            def flush(self):
                self.flushes += 1

        stream = GbkStream()
        with mock.patch.object(sys, "stdout", stream), frozen_clock(NOW, NOW):
            get_logger("翻译").info("第一行 ✔\n第二行 ⚠")
        self.assertEqual(
            stream.data,
            "18:35:51 [翻译] 第一行 ?\n18:35:51 [翻译] 第二行 ?\n",
        )
        self.assertEqual(stream.flushes, 2)


class NormalizationTests(unittest.TestCase):
    def test_multiline_info_splits_into_same_stage_records(self):
        with captured() as (out, err), frozen_clock(NOW, NOW):
            get_logger("同步").info("第一行\n第二行")
        self.assertEqual(
            out.getvalue(),
            "18:35:51 [同步] 第一行\n18:35:51 [同步] 第二行\n",
        )
        self.assertEqual(err.getvalue(), "")

    def test_multiline_warn_and_traceback_like_error_split_to_stderr(self):
        traceback_text = (
            "Traceback (most recent call last):\n"
            '  File "x.py", line 1, in <module>\n'
            '    raise ValueError("x")\n'
            "ValueError: x\n"
        )
        with captured() as (out, err), frozen_clock(*([NOW] * 6)):
            log = get_logger("翻译")
            log.warn("配额提示第一行\n配额提示第二行")
            log.error(traceback_text)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(
            err.getvalue().splitlines(),
            [
                "18:35:51 [警告] 配额提示第一行",
                "18:35:51 [警告] 配额提示第二行",
                "18:35:51 [错误] Traceback (most recent call last):",
                '18:35:51 [错误]   File "x.py", line 1, in <module>',
                '18:35:51 [错误]     raise ValueError("x")',
                "18:35:51 [错误] ValueError: x",
            ],
        )

    def test_strips_outer_and_trailing_whitespace_and_skips_blank_lines(self):
        with captured() as (out, err), frozen_clock(NOW, NOW):
            get_logger("翻译").info("  第一行   \n\n   \t \n第二行 \t \n")
        self.assertEqual(
            out.getvalue(),
            "18:35:51 [翻译] 第一行\n18:35:51 [翻译] 第二行\n",
        )
        self.assertEqual(err.getvalue(), "")

    def test_preserves_inner_indentation(self):
        with captured() as (out, err), frozen_clock(NOW, NOW, NOW):
            get_logger("翻译").info("顶层\n  缩进一层\n    缩进两层  ")
        self.assertEqual(
            out.getvalue().splitlines(),
            [
                "18:35:51 [翻译] 顶层",
                "18:35:51 [翻译]   缩进一层",
                "18:35:51 [翻译]     缩进两层",
            ],
        )
        self.assertEqual(err.getvalue(), "")

    def test_empty_or_blank_messages_emit_nothing(self):
        log = get_logger("翻译")
        with captured() as (out, err), frozen_clock() as clock:
            for msg in ("", "   ", "\n", "\n\n  \t\n", "\r\n", "\t"):
                log.info(msg)
                log.warn(msg)
                log.error(msg)
                log(msg)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")
        clock.now.assert_not_called()

    def test_non_str_messages_are_converted_with_str(self):
        log = get_logger("翻译")
        with captured() as (out, err), frozen_clock(NOW, NOW, NOW, NOW):
            log.info(123)
            log.warn(None)
            log.error(["a", "b"])
            log(456)
        self.assertEqual(
            out.getvalue().splitlines(),
            ["18:35:51 [翻译] 123", "18:35:51 [翻译] 456"],
        )
        self.assertEqual(
            err.getvalue().splitlines(),
            ["18:35:51 [警告] None", "18:35:51 [错误] ['a', 'b']"],
        )

    def test_each_line_takes_its_own_current_time_once(self):
        t1 = datetime(2026, 12, 26, 18, 35, 51)
        t2 = datetime(2026, 12, 26, 18, 35, 52)
        t3 = datetime(2026, 12, 26, 18, 35, 53)
        with captured() as (out, err), frozen_clock(t1, t2, t3) as clock:
            log = get_logger("翻译")
            log.info("第一行\n第二行")
            log.info("单行")
        self.assertEqual(
            out.getvalue().splitlines(),
            [
                "18:35:51 [翻译] 第一行",
                "18:35:52 [翻译] 第二行",
                "18:35:53 [翻译] 单行",
            ],
        )
        self.assertEqual(clock.now.call_count, 3)
        self.assertEqual(err.getvalue(), "")

    def test_crlf_multiline_and_warn_error_levels(self):
        with captured() as (out, err), frozen_clock(NOW, NOW, NOW, NOW):
            log = get_logger("翻译")
            log.warn("第一条\r\n第二条\r\n")
            log.error("错误一\r\n\r\n错误二\r\n")
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(
            err.getvalue().splitlines(),
            [
                "18:35:51 [警告] 第一条",
                "18:35:51 [警告] 第二条",
                "18:35:51 [错误] 错误一",
                "18:35:51 [错误] 错误二",
            ],
        )


class CallCompatibilityTests(unittest.TestCase):
    def test_call_equals_info(self):
        with captured() as (out_call, err_call), frozen_clock(NOW):
            get_logger("翻译")("普通消息")
        with captured() as (out_info, err_info), frozen_clock(NOW):
            get_logger("翻译").info("普通消息")
        self.assertEqual(out_call.getvalue(), out_info.getvalue())
        self.assertEqual(out_call.getvalue(), "18:35:51 [翻译] 普通消息\n")
        self.assertEqual(err_call.getvalue(), "")
        self.assertEqual(err_info.getvalue(), "")

    def test_call_strips_old_migration_prefix_with_leading_whitespace(self):
        log = get_logger("迁移")
        with captured() as (out, err), frozen_clock(NOW, NOW):
            log("  [迁移] 老库结构先改名 _old_*，等新表建好再搬数据")
            log("[迁移] 搬完：3 行原文")
        self.assertEqual(
            out.getvalue().splitlines(),
            [
                "18:35:51 [迁移] 老库结构先改名 _old_*，等新表建好再搬数据",
                "18:35:51 [迁移] 搬完：3 行原文",
            ],
        )
        self.assertEqual(err.getvalue(), "")
        self.assertNotIn("[迁移] [迁移]", out.getvalue())

    def test_call_strips_prefix_after_tabs_and_spaces(self):
        for raw in ("\t [迁移] 正文", "   [迁移]   正文", "  [迁移]正文"):
            with self.subTest(raw=raw), captured() as (out, err), frozen_clock(NOW):
                get_logger("迁移")(raw)
            self.assertEqual(out.getvalue().splitlines(), ["18:35:51 [迁移] 正文"])
            self.assertEqual(err.getvalue(), "")

    def test_call_uses_the_logger_stage_label(self):
        with captured() as (out, err), frozen_clock(NOW):
            get_logger("数据库")("  [迁移] 正文")
        self.assertEqual(out.getvalue(), "18:35:51 [数据库] 正文\n")
        self.assertEqual(err.getvalue(), "")

    def test_call_only_strips_a_leading_migration_prefix(self):
        log = get_logger("迁移")
        with captured() as (out, err), frozen_clock(NOW, NOW, NOW, NOW):
            log("前面 [迁移] 中间")
            log("[错误] 保留原文")
            log("[迁移] 第一行\n  第二行")
        self.assertEqual(
            out.getvalue().splitlines(),
            [
                "18:35:51 [迁移] 前面 [迁移] 中间",
                "18:35:51 [迁移] [错误] 保留原文",
                "18:35:51 [迁移] 第一行",
                "18:35:51 [迁移]   第二行",
            ],
        )
        self.assertEqual(err.getvalue(), "")

    def test_info_does_not_strip_migration_prefix(self):
        with captured() as (out, err), frozen_clock(NOW):
            get_logger("迁移").info("[迁移] 正文")
        self.assertEqual(out.getvalue(), "18:35:51 [迁移] [迁移] 正文\n")
        self.assertEqual(err.getvalue(), "")

    def test_call_empty_after_prefix_emits_nothing(self):
        with captured() as (out, err), frozen_clock() as clock:
            get_logger("迁移")("  [迁移]   ")
            get_logger("迁移")("")
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")
        clock.now.assert_not_called()


class SilentLoggerTests(unittest.TestCase):
    def test_silent_discards_all_levels_and_call(self):
        log = silent()
        self.assertIsInstance(log, Logger)
        with captured() as (out, err), frozen_clock() as clock:
            log.info("信息")
            log.warn("警告")
            log.error("错误")
            log("  [迁移] 旧文案")
            log("[迁移] 旧文案\n第二行")
            log("普通消息")
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")
        clock.now.assert_not_called()

    def test_silent_does_not_affect_normal_loggers(self):
        with captured() as (out, err), frozen_clock(NOW):
            silent()("被丢弃")
            get_logger("翻译")("保留")
        self.assertEqual(out.getvalue(), "18:35:51 [翻译] 保留\n")
        self.assertEqual(err.getvalue(), "")


class ThreadSafetyTests(unittest.TestCase):
    class ChunkedStream:
        """逐字符写入并让出线程；没有串行化时多线程行会互相穿插。"""

        def __init__(self):
            self.parts = []
            self.flushes = 0
            self.encoding = "utf-8"

        def write(self, text):
            for ch in text:
                self.parts.append(ch)
                time.sleep(0)
            return len(text)

        def flush(self):
            self.flushes += 1

    def test_concurrent_single_line_writes_do_not_interleave(self):
        log = get_logger("翻译")
        out, err = self.ChunkedStream(), self.ChunkedStream()
        n_threads, per_thread = 8, 12
        failures = []
        start = threading.Barrier(n_threads)

        def worker(tid):
            try:
                start.wait(timeout=5)
                for i in range(per_thread):
                    log.info(f"线程 {tid} 第 {i} 行")
            except BaseException as exc:  # noqa: BLE001
                failures.append(exc)

        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            threads = [
                threading.Thread(target=worker, args=(tid,))
                for tid in range(n_threads)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=20)
            self.assertFalse([t for t in threads if t.is_alive()], "writer threads did not finish")
        self.assertEqual(failures, [])
        lines = "".join(out.parts).splitlines()
        self.assertEqual(len(lines), n_threads * per_thread)
        line_re = re.compile(r"^\d{2}:\d{2}:\d{2} \[翻译\] 线程 (\d+) 第 (\d+) 行$")
        seen = set()
        for line in lines:
            match = line_re.match(line)
            self.assertIsNotNone(match, f"interleaved or malformed line: {line!r}")
            seen.add((int(match.group(1)), int(match.group(2))))
        self.assertEqual(
            seen, {(tid, i) for tid in range(n_threads) for i in range(per_thread)}
        )
        self.assertEqual(out.flushes, n_threads * per_thread)
        self.assertEqual(err.parts, [])
        self.assertEqual(err.flushes, 0)

    def test_concurrent_warn_and_error_writes_do_not_interleave(self):
        log = get_logger("翻译")
        out, err = self.ChunkedStream(), self.ChunkedStream()
        n_threads, per_thread = 6, 8
        failures = []
        start = threading.Barrier(n_threads)

        def worker(tid):
            try:
                start.wait(timeout=5)
                for i in range(per_thread):
                    log.warn(f"警告 {tid} {i}")
                    log.error(f"错误 {tid} {i}")
            except BaseException as exc:  # noqa: BLE001
                failures.append(exc)

        with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            threads = [
                threading.Thread(target=worker, args=(tid,))
                for tid in range(n_threads)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=20)
            self.assertFalse([t for t in threads if t.is_alive()], "writer threads did not finish")
        self.assertEqual(failures, [])
        self.assertEqual(out.parts, [])
        lines = "".join(err.parts).splitlines()
        self.assertEqual(len(lines), n_threads * per_thread * 2)
        for line in lines:
            self.assertRegex(
                line,
                r"^\d{2}:\d{2}:\d{2} \[(警告|错误)\] (警告|错误) \d+ \d+$",
            )
            self.assertTrue(
                re.match(r"^\d{2}:\d{2}:\d{2} \[警告\] 警告 \d+ \d+$", line)
                or re.match(r"^\d{2}:\d{2}:\d{2} \[错误\] 错误 \d+ \d+$", line),
                f"interleaved or mismatched level: {line!r}",
            )
        self.assertEqual(err.flushes, n_threads * per_thread * 2)


class RunCliTests(unittest.TestCase):
    def test_none_return_becomes_zero_without_output(self):
        with captured() as (out, err):
            result = run_cli(lambda: None)
        self.assertEqual(result, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def test_normal_return_values_are_passed_through(self):
        sentinel = object()
        with captured() as (out, err):
            self.assertEqual(run_cli(lambda: 0), 0)
            self.assertEqual(run_cli(lambda: 5), 5)
            self.assertIs(run_cli(lambda: sentinel), sentinel)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def test_integer_system_exit_code_is_returned_as_is(self):
        for code in (0, 1, 2, 7, 130, -1):
            with self.subTest(code=code):

                def main(code=code):
                    raise SystemExit(code)

                with captured() as (out, err):
                    result = run_cli(main)
                self.assertEqual(result, code)
                self.assertEqual(out.getvalue(), "")
                self.assertEqual(err.getvalue(), "")

    def test_none_system_exit_becomes_zero_without_output(self):
        def main():
            raise SystemExit(None)

        with captured() as (out, err):
            result = run_cli(main)
        self.assertEqual(result, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def test_string_system_exit_strips_old_error_prefix_and_writes_one_error_line(self):
        for text in ("[错误] 数据库启动检查失败：锁住了", "  [错误] 数据库启动检查失败：锁住了"):
            with self.subTest(text=text):

                def main(text=text):
                    raise SystemExit(text)

                with captured() as (out, err):
                    result = run_cli(main)
                self.assertEqual(result, 1)
                self.assertEqual(out.getvalue(), "")
                lines = err.getvalue().splitlines()
                self.assertEqual(len(lines), 1, lines)
                self.assertRegex(
                    lines[0], r"^\d{2}:\d{2}:\d{2} \[错误\] 数据库启动检查失败：锁住了$"
                )
                self.assertNotIn("[错误] [错误]", lines[0])

    def test_string_system_exit_without_prefix_gets_error_label(self):
        def main():
            raise SystemExit("缺少模型")

        with captured() as (out, err):
            result = run_cli(main)
        self.assertEqual(result, 1)
        self.assertEqual(out.getvalue(), "")
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1, lines)
        self.assertRegex(lines[0], r"^\d{2}:\d{2}:\d{2} \[错误\] 缺少模型$")

    def test_string_system_exit_multiline_writes_each_line_as_error(self):
        def main():
            raise SystemExit("[错误] 第一行  \n\n第二行\n  第三行  ")

        with captured() as (out, err):
            result = run_cli(main)
        self.assertEqual(result, 1)
        self.assertEqual(out.getvalue(), "")
        messages = []
        for line in err.getvalue().splitlines():
            match = ERROR_LINE_RE.match(line)
            self.assertIsNotNone(match, line)
            messages.append(match.group(1))
        self.assertEqual(messages, ["第一行", "第二行", "  第三行"])

    def test_keyboard_interrupt_writes_warning_and_returns_130(self):
        for exc in (KeyboardInterrupt(), KeyboardInterrupt("stop")):
            with self.subTest(exc=exc):

                def main(exc=exc):
                    raise exc

                with captured() as (out, err):
                    result = run_cli(main)
                self.assertEqual(result, 130)
                self.assertEqual(out.getvalue(), "")
                lines = err.getvalue().splitlines()
                self.assertEqual(len(lines), 1, lines)
                self.assertRegex(lines[0], r"^\d{2}:\d{2}:\d{2} \[警告\] 已中断$")
                self.assertNotIn("Traceback", err.getvalue())

    def test_uncaught_exception_writes_error_line_and_tagged_traceback(self):
        def main():
            raise ValueError("boom")

        with captured() as (out, err):
            result = run_cli(main)
        self.assertEqual(result, 1)
        self.assertEqual(out.getvalue(), "")
        raw_lines = err.getvalue().splitlines()
        self.assertGreaterEqual(len(raw_lines), 4, raw_lines)
        messages = []
        for line in raw_lines:
            self.assertRegex(line, r"^\d{2}:\d{2}:\d{2} \[错误\] .+$")
            match = ERROR_LINE_RE.match(line)
            self.assertIsNotNone(match, line)
            messages.append(match.group(1))
        self.assertEqual(messages[0], "ValueError: boom")
        self.assertEqual(messages[1], "Traceback (most recent call last):")
        self.assertEqual(messages[-1], "ValueError: boom")
        code_lines = [m for m in messages if "raise ValueError(" in m]
        self.assertTrue(code_lines, messages)
        for code_line in code_lines:
            self.assertEqual(code_line.strip(), 'raise ValueError("boom")')
            self.assertTrue(code_line.startswith("    "), repr(code_line))
        self.assertEqual(err.getvalue().count("[错误]"), len(raw_lines))

    def test_uncaught_custom_exception_uses_type_name(self):
        class CustomFailure(Exception):
            pass

        def main():
            raise CustomFailure("自定义失败")

        with captured() as (out, err):
            result = run_cli(main)
        self.assertEqual(result, 1)
        self.assertEqual(out.getvalue(), "")
        messages = []
        for line in err.getvalue().splitlines():
            self.assertRegex(line, r"^\d{2}:\d{2}:\d{2} \[错误\] .+$")
            messages.append(ERROR_LINE_RE.match(line).group(1))
        self.assertEqual(messages[0], "CustomFailure: 自定义失败")
        self.assertEqual(messages[1], "Traceback (most recent call last):")
        self.assertTrue(messages[-1].endswith("CustomFailure: 自定义失败"))
        self.assertTrue(any(m.strip() == "raise CustomFailure(\"自定义失败\")" for m in messages))

    def test_custom_exception_is_reported_as_error(self):
        class Stop(Exception):
            pass

        def main():
            raise Stop("x")

        with captured() as (out, err):
            result = run_cli(main)
        self.assertEqual(result, 1)
        self.assertIn("Stop: x", err.getvalue())


class RepresentativeReportTests(unittest.TestCase):
    """本程序报表逐行都是统一日志；机器输出/错误走各自该去的流。"""

    def _assert_info_stream(self, text, stage=None):
        lines = text.splitlines()
        self.assertTrue(lines, "expected at least one stdout log line")
        for line in lines:
            match = INFO_LINE_RE.match(line)
            self.assertIsNotNone(match, f"not a uniform stdout log line: {line!r}")
            self.assertIn(match.group(1), STAGES)
            if stage is not None:
                self.assertEqual(match.group(1), stage)

    def _assert_stderr_stream(self, text):
        lines = text.splitlines()
        self.assertTrue(lines, "expected at least one stderr log line")
        for line in lines:
            self.assertRegex(line, r"^\d{2}:\d{2}:\d{2} \[(警告|错误)\] .+$")

    def test_modelhub_list_plain_uses_stage_logger(self):
        from videosub.modelhub import __main__ as mh

        with mock.patch.object(mh.resolve, "resolve", return_value=None), \
                captured() as (out, err):
            rc = mh.main(["list", "hy_mt", "galtransl"])
        self.assertEqual(rc, 0)
        self.assertEqual(err.getvalue(), "")
        self._assert_info_stream(out.getvalue(), stage="模型")
        self.assertGreaterEqual(len(out.getvalue().splitlines()), 3)
        self.assertIn("eng", out.getvalue())

    def test_modelhub_verify_warnings_and_error_go_to_stderr(self):
        from videosub.modelhub import __main__ as mh

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(mh.resolve, "resolve", return_value=None), \
                mock.patch.object(mh.resolve, "models_dir", return_value=Path(tmp)), \
                captured() as (out, err):
            rc = mh.main(["verify"])
        self.assertEqual(rc, 1)
        self._assert_info_stream(out.getvalue(), stage="模型")
        self._assert_stderr_stream(err.getvalue())
        self.assertIn("有需要处理的项目（见上）", err.getvalue())
        error_lines = [line for line in err.getvalue().splitlines()
                       if " [错误] " in line]
        self.assertEqual(len(error_lines), 1)
        self.assertNotIn("[警告]", out.getvalue())
        self.assertNotIn("[错误]", out.getvalue())

    def test_modelhub_list_json_plus_unknown_model(self):
        from videosub.modelhub import __main__ as mh

        with captured() as (out, err):
            rc = mh.main(["list", "--json", "__none__"])
        self.assertEqual(rc, 0)
        # stdout 只有可解析 JSON，没有任何日志前缀。
        self.assertEqual(json.loads(out.getvalue()), [])
        self.assertNotRegex(out.getvalue(), r"\d{2}:\d{2}:\d{2} \[")
        self.assertNotIn("未知模型", out.getvalue())
        # 未知模型提示在 stderr，且是统一警告行。
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        match = WARN_LINE_RE.match(lines[0])
        self.assertIsNotNone(match, f"not a uniform warning line: {lines[0]!r}")
        self.assertEqual(match.group(1), "未知模型: __none__")

    def test_doctor_problem_items_warn_and_failure_summary_error(self):
        from cli import doctor

        with tempfile.NamedTemporaryFile() as not_a_dir:
            bad_home = Path(not_a_dir.name) / "child"
            with mock.patch.object(sys, "argv", ["doctor.py"]), \
                    mock.patch.object(doctor, "check_python", return_value=True), \
                    mock.patch.object(doctor.env, "data_dir", return_value=bad_home), \
                    mock.patch.object(doctor, "check_tools", return_value=True), \
                    mock.patch.object(doctor, "check_migrations", return_value=True), \
                    mock.patch.object(doctor, "check_roles", return_value=True), \
                    captured() as (out, err):
                rc = doctor.main()
        self.assertEqual(rc, 1)
        self._assert_info_stream(out.getvalue(), stage="体检")
        self._assert_stderr_stream(err.getvalue())
        self.assertRegex(
            err.getvalue(),
            r"(?m)^\d{2}:\d{2}:\d{2} \[警告\] 缺失 数据目录",
        )
        self.assertRegex(
            err.getvalue(),
            r"(?m)^\d{2}:\d{2}:\d{2} \[错误\] 有需要处理的项目：数据目录$",
        )
        self.assertNotIn("缺失 数据目录", out.getvalue())
        self.assertNotIn("有需要处理的项目", out.getvalue())

    def test_doctor_pass_is_stdout_info_only(self):
        from cli import doctor

        with mock.patch.object(sys, "argv", ["doctor.py"]), \
                mock.patch.object(doctor, "check_python", return_value=True), \
                mock.patch.object(doctor, "check_home", return_value=True), \
                mock.patch.object(doctor, "check_tools", return_value=True), \
                mock.patch.object(doctor, "check_migrations", return_value=True), \
                mock.patch.object(doctor, "check_roles", return_value=True), \
                captured() as (out, err):
            rc = doctor.main()
        self.assertEqual(rc, 0)
        self._assert_info_stream(out.getvalue(), stage="体检")
        self.assertEqual(err.getvalue(), "")
        self.assertIn("体检通过：可以跑主管线。", out.getvalue())

    def test_migrate_status_report_lines_use_stage(self):
        from cli import migrate as migrate_cli

        with tempfile.NamedTemporaryFile(suffix=".db") as db_file:
            conn = mock.Mock()
            with mock.patch.object(
                    sys, "argv", ["migrate.py", "--status", "--db", db_file.name]), \
                    mock.patch.object(migrate_cli.db, "connect_readonly",
                                      return_value=conn), \
                    mock.patch.object(
                        migrate_cli.migrate, "status",
                        return_value={"0001_init": "applied", "0002_next": "applied"}), \
                    captured() as (out, err):
                rc = migrate_cli.main()
        self.assertEqual(rc, 0)
        self.assertEqual(err.getvalue(), "")
        self._assert_info_stream(out.getvalue(), stage="迁移")
        self.assertIn("库: ", out.getvalue())
        self.assertIn("applied  0001_init", out.getvalue())
        conn.close.assert_called_once_with()

    def test_zhsub_print_models_lines_use_stage(self):
        from cli import zhsub as zhsub_cli
        from videosub.pipelines import main as main_mod

        rows = [
            {"label": "Hy-MT3", "path": "/models/hy.gguf", "file": "hy.gguf"},
            {"label": "Gemma3", "path": None, "file": "gemma.gguf"},
        ]
        with mock.patch.object(sys, "argv", ["zhsub.py", "--print-models"]), \
                mock.patch.object(main_mod.modelhub, "apply", return_value={}), \
                mock.patch.object(main_mod.modelhub, "table", return_value=rows), \
                captured() as (out, err):
            rc = zhsub_cli.main()
        self.assertEqual(rc, 0)
        self.assertEqual(err.getvalue(), "")
        self._assert_info_stream(out.getvalue(), stage="模型")
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("Hy-MT3", lines[0])
        self.assertIn("/models/hy.gguf", lines[0])
        self.assertIn("Gemma3", lines[1])
        self.assertIn("gemma.gguf", lines[1])


class ParentChildInterruptTests(unittest.TestCase):
    """_run_child 捕获 KeyboardInterrupt；父进程计失败并继续。"""

    def _opts(self):
        return SimpleNamespace(
            memory_report=False, fix_scores=False, clean_work=False,
            print_models=False, files=["a.mp4", "b.mp4"], both=False,
            video_only=False, srt_only=False, no_translate=False,
            recursive=False, no_memory=True, skip_done=False, engines="",
            fast=False, polish=None, polish_pct=10.0, child=False,
        )

    def test_parent_counts_interrupted_child_and_continues(self):
        from videosub.pipelines import main
        from videosub.services import asr, llm, models_db

        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(main.db_file, "prepare"))
            stack.enter_context(mock.patch.object(main.modelhub, "require_roles"))
            stack.enter_context(mock.patch.object(main.modelhub, "apply"))
            stack.enter_context(mock.patch.object(
                main.pipelines, "plan_for",
                return_value=(None, ["hy_mt", "qwen3"],
                              {"engine": "galtransl", "pct": 25})))
            stack.enter_context(mock.patch.object(
                main, "translate_model", return_value="/models/fake.gguf"))
            stack.enter_context(mock.patch.object(models_db, "sync"))
            stack.enter_context(mock.patch.object(main, "clean_engines", return_value=[]))
            stack.enter_context(mock.patch.object(
                main, "translate_cfg",
                side_effect=lambda cfg: {
                    "engines": list(cfg["translate"]["engines"]),
                    "select": "cometkiwi"}))
            stack.enter_context(mock.patch.object(main, "find_tool", return_value="ffmpeg"))
            stack.enter_context(mock.patch.object(
                main, "find_ffprobe", return_value="ffprobe"))
            stack.enter_context(mock.patch.object(main, "_optional_model", return_value=None))
            stack.enter_context(mock.patch.object(main, "prepare_hf_env"))
            stack.enter_context(mock.patch.object(
                main, "collect_targets",
                return_value=([Path("a.mp4"), Path("b.mp4")], 0)))
            stack.enter_context(mock.patch.object(asr, "default_backend", return_value="cpu"))
            stack.enter_context(mock.patch.object(asr, "gpu_backend", return_value="cpu"))
            stack.enter_context(mock.patch.object(llm, "release_llm"))
            stack.enter_context(mock.patch("atexit.register"))
            call = stack.enter_context(mock.patch.object(
                main.subprocess, "call", side_effect=[KeyboardInterrupt(), 0]))
            out, err = io.StringIO(), io.StringIO()
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            rc = main.run(self._opts())

        self.assertEqual(rc, 2)
        self.assertEqual(call.call_count, 2)
        # 两路视频都尝试了：中断的那个计失败，后面的继续跑并成功。
        out_lines = out.getvalue().splitlines()
        self.assertTrue(out_lines)
        for line in out_lines:
            match = INFO_LINE_RE.match(line)
            self.assertIsNotNone(match, f"not a uniform stdout line: {line!r}")
            self.assertIn(match.group(1), STAGES)
        self.assertTrue(any("[视频] 1/2 ." in line for line in out_lines))
        self.assertTrue(any("子进程 1/2 a.mp4" in line for line in out_lines))
        self.assertTrue(any("子进程 2/2 b.mp4" in line for line in out_lines))
        self.assertTrue(any("[报告] 完成: 成功 1 个 / 失败 1 个" in line for line in out_lines))

        err_lines = err.getvalue().splitlines()
        self.assertEqual(len(err_lines), 1)
        match = WARN_LINE_RE.match(err_lines[0])
        self.assertIsNotNone(match, f"not a uniform warning line: {err_lines[0]!r}")
        self.assertEqual(match.group(1), "已中断")
        self.assertNotRegex(out.getvalue(), r"\[警告\]")
        self.assertNotRegex(out.getvalue(), r"\[错误\]")

    def test_run_child_returns_130_and_warns_on_interrupt(self):
        from videosub.pipelines import main

        with mock.patch.object(
                main.subprocess, "call", side_effect=KeyboardInterrupt()):
            with captured() as (out, err):
                rc = main._run_child(
                    Path("a.mp4"), self._opts(), 1, 2,
                    engines=["hy_mt"], polish=None)
        self.assertEqual(rc, 130)
        out_lines = out.getvalue().splitlines()
        self.assertEqual(len(out_lines), 1)
        match = INFO_LINE_RE.match(out_lines[0])
        self.assertIsNotNone(match, f"not a uniform info line: {out_lines[0]!r}")
        self.assertEqual(match.group(1), "视频")
        self.assertTrue(out_lines[0].endswith(" [视频] 子进程 1/2 a.mp4"))
        err_lines = err.getvalue().splitlines()
        self.assertEqual(len(err_lines), 1)
        match = WARN_LINE_RE.match(err_lines[0])
        self.assertIsNotNone(match, f"not a uniform warning line: {err_lines[0]!r}")
        self.assertEqual(match.group(1), "已中断")
        self.assertNotIn("Traceback", err.getvalue())


class ConventionGuardTests(unittest.TestCase):
    """约定守卫：无直接 print、无 util.log/hr 残留、日志消息无旧标签前缀。"""

    ROOT = Path(__file__).resolve().parents[2]
    OLD_LABEL_RE = re.compile(r"^\s*\[[^\]\n]{1,24}\]")

    def _sources(self):
        for base in ("cli", "videosub"):
            for path in sorted((self.ROOT / base).rglob("*.py")):
                rel = path.relative_to(self.ROOT).as_posix()
                if rel.startswith("videosub/tests/") or "/tests/" in rel:
                    continue
                yield rel, path

    @staticmethod
    def _is_json_print(node):
        if len(node.args) != 1 or node.keywords:
            return False
        arg = node.args[0]
        return (
            isinstance(arg, ast.Call)
            and isinstance(arg.func, ast.Attribute)
            and arg.func.attr == "dumps"
            and isinstance(arg.func.value, ast.Name)
            and arg.func.value.id == "json"
        )

    @staticmethod
    def _message_start(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.JoinedStr):
            if node.values and isinstance(node.values[0], ast.Constant) \
                    and isinstance(node.values[0].value, str):
                return node.values[0].value
            return None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return ConventionGuardTests._message_start(node.left)
        return None

    def test_no_direct_print_except_modelhub_json(self):
        offenders = []
        json_prints = []
        for rel, path in self._sources():
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Name)
                        and node.func.id == "print"):
                    continue
                if rel == "videosub/modelhub/__main__.py" and self._is_json_print(node):
                    json_prints.append(f"{rel}:{node.lineno}")
                else:
                    offenders.append(f"{rel}:{node.lineno}")
        self.assertEqual(offenders, [])
        self.assertEqual(len(json_prints), 1, json_prints)

    def test_no_util_log_or_hr_import_or_attribute_references(self):
        offenders = []
        for rel, path in self._sources():
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
            util_aliases = {"util"}
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.endswith("utils.util"):
                            util_aliases.add(alias.asname or alias.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom):
                    module = node.module or ""
                    is_util_module = module == "util" or module.endswith(".util")
                    is_utils_pkg = module == "utils" or module.endswith(".utils")
                    for alias in node.names:
                        if alias.name in ("log", "hr") \
                                and (is_util_module or is_utils_pkg):
                            offenders.append(f"{rel}:{node.lineno}: {alias.name}")
                        if alias.name == "util" \
                                and (is_util_module or is_utils_pkg or not module):
                            util_aliases.add(alias.asname or "util")

            def is_util_ref(expr):
                if isinstance(expr, ast.Name):
                    return expr.id in util_aliases
                return isinstance(expr, ast.Attribute) and (
                    expr.attr == "util" or is_util_ref(expr.value))

            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr in ("log", "hr") \
                        and is_util_ref(node.value):
                    offenders.append(f"{rel}:{node.lineno}: {ast.unparse(node)}")
        self.assertEqual(offenders, [])

    def test_logger_messages_have_no_old_bracket_prefix(self):
        offenders = []
        for rel, path in self._sources():
            if rel == "videosub/utils/log.py" or rel.startswith("videosub/migrations/"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not node.args:
                    continue
                func = node.func
                is_logger = (
                    isinstance(func, ast.Attribute)
                    and func.attr in ("info", "warn", "error")
                ) or (isinstance(func, ast.Name) and func.id == "log")
                if not is_logger:
                    continue
                text = self._message_start(node.args[0])
                if text is not None and self.OLD_LABEL_RE.match(text):
                    offenders.append(f"{rel}:{node.lineno}: {text[:40]!r}")
        self.assertEqual(offenders, [])

    def test_media_raw_ffmpeg_echo_uses_sys_stdout_write(self):
        rel = "videosub/services/media.py"
        path = self.ROOT / rel
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        writes = []
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "write"):
                continue
            base = node.func.value
            if isinstance(base, ast.Attribute) and base.attr == "stdout" \
                    and isinstance(base.value, ast.Name) and base.value.id == "sys":
                writes.append(node.lineno)
        self.assertTrue(writes, "media.py must echo raw ffmpeg tail via sys.stdout.write")


class ExitSummaryTests(unittest.TestCase):
    def test_migrate_check_not_ready_emits_error_summary(self):
        from cli import migrate as migrate_cli

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "space # 中文.db"
            path.write_bytes(b"")
            for flag, expected in (("--check", 1), ("--status", 0)):
                with self.subTest(flag=flag):
                    with mock.patch.object(
                            sys, "argv", ["migrate.py", flag, "--db", str(path)]), \
                            mock.patch.object(
                                migrate_cli.db, "connect_readonly",
                                return_value=mock.MagicMock()), \
                            mock.patch.object(
                                migrate_cli.migrate, "status",
                                return_value={"0000_a.sql": "applied",
                                              "0001_b.sql": "pending"}), \
                            captured() as (out, err):
                        rc = migrate_cli.main()
                    self.assertEqual(rc, expected)
                    self.assertRegex(
                        out.getvalue(),
                        r"(?m)^\d{2}:\d{2}:\d{2} \[迁移\] 库: .*space # 中文\.db$")
                    self.assertIn("pending", out.getvalue())
                    if expected:
                        self.assertRegex(
                            err.getvalue(),
                            r"(?m)^\d{2}:\d{2}:\d{2} \[错误\] 迁移未全部执行或账本不一致",
                        )
                    else:
                        self.assertEqual(err.getvalue(), "")

    def test_modelhub_db_sync_missing_emits_error_summary(self):
        from videosub.modelhub import __main__ as mh

        def fake_sync(*, log=None):
            log.info("模型表 3 条：找到 1，缺失 2 → /tmp/x.db")
            return {"total": 3, "found": 1, "missing": 2}

        with mock.patch.object(mh.models_db, "sync", side_effect=fake_sync), \
                captured() as (out, err):
            rc = mh.main(["db", "sync"])
        self.assertEqual(rc, 1)
        self.assertRegex(
            out.getvalue(),
            r"(?m)^\d{2}:\d{2}:\d{2} \[模型\] 模型表 3 条：找到 1，缺失 2 → /tmp/x\.db$")
        self.assertRegex(
            err.getvalue(),
            r"(?m)^\d{2}:\d{2}:\d{2} \[错误\] 模型表同步完成，但缺少 2 个模型文件",
        )

        with mock.patch.object(mh.models_db, "sync",
                               return_value={"total": 1, "found": 1, "missing": 0}), \
                captured() as (out, err):
            rc = mh.main(["db", "sync"])
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(err.getvalue(), "")

    def test_modelhub_db_list_empty_emits_error_summary(self):
        from videosub.modelhub import __main__ as mh

        with mock.patch.object(mh.models_db, "rows", return_value=[]), \
                mock.patch.object(mh.models_db, "missing", return_value=[]), \
                captured() as (out, err):
            rc = mh.main(["db", "list"])
        self.assertEqual(rc, 1)
        self.assertRegex(
            out.getvalue(),
            r"(?m)^\d{2}:\d{2}:\d{2} \[模型\] 库里没有记录，先跑 python -m videosub\.modelhub db sync$")
        self.assertRegex(
            err.getvalue(),
            r"(?m)^\d{2}:\d{2}:\d{2} \[错误\] 模型表为空，没有可列出的记录",
        )

        with mock.patch.object(mh.models_db, "rows", return_value=[{"name": "x"}]), \
                mock.patch.object(mh.models_db, "missing", return_value=[]), \
                captured() as (out, err):
            rc = mh.main(["db", "list", "--missing"])
        self.assertEqual(rc, 0)
        self.assertRegex(
            out.getvalue(),
            r"(?m)^\d{2}:\d{2}:\d{2} \[模型\] 没有符合条件的记录$")
        self.assertEqual(err.getvalue(), "")


class CatalogLoadFailureTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[2]

    def _run_with_blocked_catalog(self, args):
        with tempfile.TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "sitecustomize.py"
            blocker.write_text(
                "import importlib.abc, sys\n"
                "class _BlockCatalog(importlib.abc.MetaPathFinder):\n"
                "    def find_spec(self, fullname, path=None, target=None):\n"
                "        if fullname == 'videosub.modelhub.catalog':\n"
                "            raise SystemExit('模型定义损坏')\n"
                "        return None\n"
                "sys.meta_path.insert(0, _BlockCatalog())\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["ZHSUB_HOME"] = str(Path(tmp) / "home")
            env["PYTHONIOENCODING"] = "utf-8"
            old_path = env.get("PYTHONPATH")
            env["PYTHONPATH"] = str(tmp) + (os.pathsep + old_path if old_path else "")
            return subprocess.run(
                [sys.executable, *args], cwd=self.ROOT, env=env,
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=60,
            )

    def test_model_definitions_failure_goes_through_run_cli(self):
        cases = (
            ("doctor", ["cli/doctor.py"]),
            ("fetch_models", ["cli/fetch_models.py", "hy_mt", "--dry-run"]),
            ("check_engines", ["cli/check_engines.py", "--engines", "hy_mt"]),
            ("modelhub_main", ["-m", "videosub.modelhub", "list"]),
        )
        for name, args in cases:
            with self.subTest(entry=name):
                result = self._run_with_blocked_catalog(args)
                self.assertEqual(result.returncode, 1, result.stderr)
                lines = [line for line in result.stderr.splitlines() if line.strip()]
                self.assertTrue(lines, f"{name}: expected timestamped stderr")
                for line in lines:
                    self.assertRegex(
                        line, r"^\d{2}:\d{2}:\d{2} \[(警告|错误)\] ",
                        f"{name}: unstamped stderr line: {line!r}")
                self.assertTrue(
                    any(re.match(
                        r"^\d{2}:\d{2}:\d{2} \[错误\] 模型定义损坏$", line)
                        for line in lines),
                    f"{name}: missing error summary: {result.stderr!r}",
                )


class ReviewCleanupStaticTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[2]

    def test_duplicate_old_prefix_helpers_are_removed(self):
        main_src = (self.ROOT / "videosub/pipelines/main.py").read_text(encoding="utf-8")
        doctor_src = (self.ROOT / "cli/doctor.py").read_text(encoding="utf-8")
        self.assertNotIn("_exit_message", main_src)
        self.assertNotIn("_strip_old_error", doctor_src)

    def test_check_engines_apply_uses_default_silent_logger(self):
        src = (self.ROOT / "cli/check_engines.py").read_text(encoding="utf-8")
        self.assertIn('cfg = modelhub.apply({"translate": {"engines": [name]}})', src)
        self.assertNotIn('cfg = modelhub.apply({"translate": {"engines": [name]}}, log=silent())', src)


if __name__ == "__main__":
    unittest.main()
