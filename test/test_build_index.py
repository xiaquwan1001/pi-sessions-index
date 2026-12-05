#!/usr/bin/env python3
"""build-index.py 的行为门禁（2026-12-05 审计：本仓此前只有 ast 语法检查，0 行为测试）。

跑法：python3 -m unittest discover -s test -v
覆盖：目录名→项目路径的还原、会话分类、正文抽取、时长、单个会话的解析（轮数/模型/工具调用/标题）、
CSV 表头与 FIELDS 一致。
"""
from __future__ import annotations

import csv
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("build_index", ROOT / "build-index.py")
bi = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(bi)


class TestProjectFromDirname(unittest.TestCase):
    def test_merges_tokens_when_the_merged_path_really_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "lobcorp-remake"  # 带连字符的真实目录
            proj.mkdir()
            dirname = "--" + str(proj).strip("/").replace("/", "-") + "--"
            self.assertEqual(bi.project_from_dirname(dirname), str(proj))

    def test_keeps_dashes_when_no_real_path_matches(self):
        self.assertEqual(bi.project_from_dirname("--no-such-dir-xyz--"), "/no/such/dir/xyz")

    def test_non_session_dirname_returns_empty(self):
        self.assertEqual(bi.project_from_dirname("something-else"), "")


class TestClassify(unittest.TestCase):
    def test_fabric(self):
        self.assertEqual(bi.classify(".fabric/proj-x/sub/session.jsonl"), ("fabric", "proj-x"))

    def test_subagent_artifacts(self):
        self.assertEqual(bi.classify("subagent-artifacts/abc/session.jsonl"), ("subagent", ""))

    def test_subagent_run_dir(self):
        self.assertEqual(bi.classify("2026-12-05T10-00-00-000Z/uid/run-1/session.jsonl"), ("subagent", ""))

    def test_main(self):
        self.assertEqual(bi.classify("proj/session.jsonl"), ("main", "proj"))


class TestTextOf(unittest.TestCase):
    def test_string(self):
        self.assertEqual(bi.text_of("hi"), "hi")

    def test_blocks_keep_only_text(self):
        blocks = [
            {"type": "text", "text": "a"},
            {"type": "thinking", "text": "secret"},
            {"type": "text", "text": "   "},
            {"type": "text", "text": "b"},
        ]
        self.assertEqual(bi.text_of(blocks), "a\nb")

    def test_other_shapes(self):
        self.assertEqual(bi.text_of(None), "")
        self.assertEqual(bi.text_of(42), "")


class TestDurMinutes(unittest.TestCase):
    def test_normal(self):
        self.assertEqual(bi.dur_minutes("2026-12-05T10:00:00", "2026-12-05T10:42:59"), "42")

    def test_missing_or_bad(self):
        self.assertEqual(bi.dur_minutes("", "2026-12-05T10:00:00"), "")
        self.assertEqual(bi.dur_minutes("nope", "nope"), "")


def write_session(dirpath: Path, name: str = "2026-12-05T10-00-00-000Z_2bf8b027-03c4-4e3f-9f14-5d5852d35e18.jsonl", compact: bool = True) -> Path:
    proj = dirpath / "proj"
    proj.mkdir(parents=True, exist_ok=True)
    path = proj / name
    lines = [
        {
            "type": "session",
            "id": "2bf8b027-03c4-4e3f-9f14-5d5852d35e18",
            "cwd": str(proj),
            "timestamp": "2026-12-05T10:00:00.000Z",
        },
        {"type": "model_change", "modelId": "ustc-dsf", "timestamp": "2026-12-05T10:00:01.000Z"},
        {
            "type": "message",
            "timestamp": "2026-12-05T10:00:05.000Z",
            "message": {"role": "user", "content": [{"type": "text", "text": "  把  这个   修一下 "}]},
        },
        {
            "type": "message",
            "timestamp": "2026-12-05T10:05:00.000Z",
            "message": {
                "role": "assistant",
                "model": "ustc-dsf2",
                "content": [
                    {"type": "text", "text": "好"},
                    {"type": "toolCall", "name": "read", "arguments": {}},
                    {"type": "toolCall", "name": "bash", "arguments": {}},
                ],
            },
        },
        # 同一轮的第二个 user 消息（只有 toolResult 块）不该算一轮
        {"type": "message", "timestamp": "2026-12-05T10:06:00.000Z", "message": {"role": "user", "content": [{"type": "toolResult"}]}},
    ]
    # pi 自己写的是紧凑 JSON；默认按真实形态写（separators），另有一个 test 专门验带空格也能读
    dumps = (lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"))) if compact else (lambda x: json.dumps(x, ensure_ascii=False))
    path.write_text("\n".join(dumps(x) for x in lines) + "\n", encoding="utf-8")
    return path


class TestParseSession(unittest.TestCase):
    def test_accepts_spaced_json_too(self):
        """带空格的同类行不该被静默跳过（审计前是字面子串匹配）。"""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            path = write_session(base, compact=False)
            row = bi.parse_session(str(path), str(base))
        self.assertEqual(row["session_id"], "2bf8b027-03c4-4e3f-9f14-5d5852d35e18")
        self.assertEqual(row["cwd"], str(base / "proj"))
        self.assertEqual(row["user_turns"], 1)
        self.assertEqual(row["tool_calls"], 2)

    def test_counts_and_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            path = write_session(base)
            row = bi.parse_session(str(path), str(base))

        self.assertEqual(row["kind"], "main")
        self.assertEqual(row["session_id"], "2bf8b027-03c4-4e3f-9f14-5d5852d35e18")
        self.assertEqual(row["cwd"], str(base / "proj"))
        self.assertEqual(row["start"], "2026-12-05T10:00:00")
        self.assertEqual(row["end"], "2026-12-05T10:06:00")
        self.assertEqual(row["user_turns"], 1, "只有正文的 user 消息才算一轮")
        self.assertEqual(row["asst_turns"], 1)
        self.assertEqual(row["tool_calls"], 2)
        self.assertEqual(row["models"], ["ustc-dsf", "ustc-dsf2"])
        self.assertEqual(row["title"], "把 这个 修一下", "标题取首条用户正文、空白归一")
        self.assertEqual(row["dur_min"], "6")
        self.assertEqual(row["cwd_exists"], "yes")

    def test_missing_cwd_is_marked(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            path = write_session(base)
            # 把 cwd 改成一个不存在的目录
            lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
            lines[0]["cwd"] = str(base / "gone")
            path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
            row = bi.parse_session(str(path), str(base))
        self.assertEqual(row["cwd_exists"], "no")
        self.assertEqual(row["cwd_note"], "stale")


class TestCsv(unittest.TestCase):
    def test_header_matches_fields_and_models_are_joined(self):
        row = {
            "start": "2026-12-05T10:00:00",
            "cwd": "/tmp/x",
            "kind": "main",
            "session_id": "sid",
            "dur_min": "6",
            "user_turns": 1,
            "asst_turns": 1,
            "tool_calls": 2,
            "models": ["a", "b"],
            "title": "t",
            "size_kb": 1.0,
            "cwd_exists": "yes",
            "cwd_note": "",
            "end": "2026-12-05T10:06:00",
            "path": "p/session.jsonl",
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "index.csv")
            bi.write_csv([row], out)
            with open(out, newline="", encoding="utf-8") as fh:
                rows = list(csv.reader(fh))
        self.assertEqual(rows[0], bi.FIELDS, "CSV 表头必须与 FIELDS 一致（sessidx 按列名读）")
        self.assertEqual(rows[1][bi.FIELDS.index("models")], "a,b")


if __name__ == "__main__":
    unittest.main()
