#!/usr/bin/env python3
"""会话目录解析的行为门禁（2026-12-05 审计 §2.5：build-index.py 原先硬编码两个本机仓库路径）。

覆盖三级来源与「找不到就不猜」的退化：
  ① PI_PROJECT_SESSION_DIRS（显式清单，整体覆盖）；
  ② pi settings.json 的 sessionDir（<agentDir>/settings.json 用户级、<cwd>/.pi/settings.json 项目级）；
  ③ 已扫描到的会话 cwd 反推（<cwd>/.pi/sessions 存在就扫）；
  ④ 一条项目来源都没有 ⇒ 只扫全局目录。

所有用例都在临时目录里合成（HOME / PI_CODING_AGENT_DIR 指向临时目录），不读本机真实数据。
"""
from __future__ import annotations

import contextlib
import csv
import importlib.machinery
import importlib.util
import io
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

# sessidx 是无扩展名的脚本（靠软链调用），用 SourceFileLoader 直接按模块加载。
_loader = importlib.machinery.SourceFileLoader("sessidx", str(ROOT / "sessidx"))
_spec = importlib.util.spec_from_loader("sessidx", _loader)
assert _spec is not None
sx = importlib.util.module_from_spec(_spec)
_loader.exec_module(sx)

SID_A = "aaaaaaaa-1111-4111-8111-111111111111"
SID_B = "bbbbbbbb-2222-4222-8222-222222222222"


def write_session(base: Path, sid: str, cwd: Path, name: str = None) -> Path:
    """在 base 下造一个最小可解析的会话文件（session 头 + 一条 user 消息）。"""
    base.mkdir(parents=True, exist_ok=True)
    path = base / (name or f"2026-12-05T10-00-00-000Z_{sid}.jsonl")
    lines = [
        {"type": "session", "id": sid, "cwd": str(cwd), "timestamp": "2026-12-05T10:00:00.000Z"},
        {
            "type": "message",
            "timestamp": "2026-12-05T10:00:05.000Z",
            "message": {"role": "user", "content": [{"type": "text", "text": f"hello from {sid[:4]}"}]},
        },
    ]
    path.write_text(
        "\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in lines) + "\n",
        encoding="utf-8",
    )
    return path


def env_for(home: Path, **extra) -> dict:
    """隔离的 env：HOME 与 agent 目录都指向临时目录，不残留本机覆盖变量。"""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PI_SESSION", "PI_PROJECT_SESSION", "PI_CODING_AGENT"))}
    env["HOME"] = str(home)
    env["PI_CODING_AGENT_DIR"] = str(home / ".pi" / "agent")
    env.update({k: v for k, v in extra.items() if v is not None})
    for k, v in extra.items():
        if v is None:
            env.pop(k, None)
    return env


class TestSessionDirSources(unittest.TestCase):
    def test_env_list_overrides_everything(self):
        """① PI_PROJECT_SESSION_DIRS：显式清单生效，且不再看 settings.json / cwd 推导。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            global_dir = home / ".pi" / "agent" / "sessions"
            write_session(global_dir, SID_A, home / "proj")
            explicit = home / "elsewhere" / "sessions"
            write_session(explicit, SID_B, home / "proj")

            env = env_for(home, PI_PROJECT_SESSION_DIRS=str(explicit))
            dirs = bi.session_dirs(env, probe_cwds=[home / "unused-project"])
            self.assertEqual([Path(d) for d in dirs], [global_dir, explicit])

            rows = bi.collect(dirs)
            self.assertEqual(sorted(r["session_id"] for r in rows), sorted([SID_A, SID_B]))

    def test_user_settings_session_dir(self):
        """② <agentDir>/settings.json 的 sessionDir 被扫到（文件不存在时不报错）。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write_session(home / ".pi" / "agent" / "sessions", SID_A, home / "proj")
            configured = home / "custom-sessions"
            write_session(configured, SID_B, home / "proj")
            agent = home / ".pi" / "agent"
            (agent / "settings.json").write_text(
                json.dumps({"sessionDir": str(configured)}), encoding="utf-8"
            )

            env = env_for(home)
            dirs = bi.session_dirs(env)
            self.assertIn(configured, [Path(d) for d in dirs])
            self.assertEqual(sorted(r["session_id"] for r in bi.collect(dirs)), sorted([SID_A, SID_B]))

    def test_project_settings_session_dir_relative_to_project(self):
        """② 项目级 <cwd>/.pi/settings.json 的 sessionDir（相对路径按项目根解析）。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write_session(home / ".pi" / "agent" / "sessions", SID_A, home / "proj")
            project = home / "proj"
            write_session(project / "store" / "sessions", SID_B, project)
            (project / ".pi").mkdir(parents=True, exist_ok=True)
            (project / ".pi" / "settings.json").write_text(
                json.dumps({"sessionDir": "store/sessions"}), encoding="utf-8"
            )

            env = env_for(home)
            dirs = bi.session_dirs(env, probe_cwds=[str(project)])
            self.assertIn((project / "store" / "sessions"), [Path(d) for d in dirs])

    def test_cwd_derivation_from_dot_pi_sessions(self):
        """③ 从已扫描到的 cwd 反推 <cwd>/.pi/sessions。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write_session(home / ".pi" / "agent" / "sessions", SID_A, home / "proj")
            project = home / "proj"
            write_session(project / ".pi" / "sessions", SID_B, project)

            env = env_for(home)
            dirs = bi.session_dirs(env, probe_cwds=[str(project)])
            self.assertEqual([Path(d) for d in dirs], [home / ".pi" / "agent" / "sessions", project / ".pi" / "sessions"])

    def test_no_project_source_scans_only_global(self):
        """④ 找不到项目来源 ⇒ 只有全局目录，不猜任何仓库路径。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            global_dir = home / ".pi" / "agent" / "sessions"
            write_session(global_dir, SID_A, home / "proj")
            # 一个没配 sessionDir、也没有 .pi/sessions 的项目
            bare = home / "bare"
            bare.mkdir()

            env = env_for(home)
            self.assertEqual([Path(d) for d in bi.session_dirs(env, probe_cwds=[str(bare)])], [global_dir])
            self.assertEqual([Path(d) for d in bi.project_session_dirs(env, [str(bare)])], [])
            self.assertEqual(sorted(r["session_id"] for r in bi.collect(bi.session_dirs(env, [str(bare)]))), [SID_A])

    def test_build_index_end_to_end_scans_both_sources(self):
        """端到端：跑 build-index.py 的 main()，env 来源与 cwd 反推来源的会话都进索引。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            write_session(home / ".pi" / "agent" / "sessions", SID_A, home / "proj")
            project = home / "proj"
            write_session(project / ".pi" / "sessions", SID_B, project)
            out = home / "out"

            env = env_for(home)
            saved_env, saved_argv = dict(os.environ), list(sys.argv)
            os.environ.clear()
            os.environ.update(env)
            sys.argv = ["build-index.py", "--out", str(out)]
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    bi.main()
            finally:
                os.environ.clear()
                os.environ.update(saved_env)
                sys.argv = saved_argv

            index_csv = (out / "index.csv").read_text(encoding="utf-8")
            self.assertIn(SID_A, index_csv)
            self.assertIn(SID_B, index_csv, "③ 从 cwd 反推的项目会话目录也要被扫到")
            index_md = (out / "index.md").read_text(encoding="utf-8")
            self.assertIn(str(project / ".pi" / "sessions"), index_md)


class TestSessionPath(unittest.TestCase):
    """`sessidx --path` 必须把 `path` 拼回它真正所属的扫描根（2026-12-05 实测 ~25% 拼错）。"""

    def _build_two_root_index(self, home: Path, out: Path) -> Path:
        """造「全局根 + 项目根」各一个会话，产出 index.csv。"""
        global_dir = home / ".pi" / "agent" / "sessions"
        write_session(global_dir, SID_A, home / "proj")
        project = home / "proj"
        write_session(project / ".pi" / "sessions", SID_B, project)

        saved = dict(os.environ)
        os.environ.clear()
        os.environ.update(env_for(home))
        sys.argv = ["build-index.py", "--out", str(out)]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                bi.main()
        finally:
            os.environ.clear()
            os.environ.update(saved)
        return out / "index.csv"

    def test_path_column_and_sessidx_path_both_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            out = home / "out"
            csv_path = self._build_two_root_index(home, out)

            with open(csv_path, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertIn("root", rows[0], "index.csv 必须带 root 列")
            self.assertEqual(len(rows), 2)
            # path 仍是“相对 root”的相对路径（不改语义，外在 grep/脚本不受影响）
            for row in rows:
                self.assertFalse(os.path.isabs(row["path"]), "path 不得变成绝对路径")
                self.assertTrue(os.path.isabs(row["root"]))

            # 真实跑 `sessidx --path --all`，两条路径都必须存在（缺一即红）
            saved_csv, saved_argv = sx.CSV_PATH, list(sys.argv)
            sx.CSV_PATH = str(csv_path)
            sys.argv = ["sessidx", "--all", "--path", "-n", "100"]
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    sx.main()
            finally:
                sx.CSV_PATH = saved_csv
                sys.argv = saved_argv
            printed = [line for line in buf.getvalue().splitlines() if line.strip()]
            self.assertEqual(len(printed), 2, f"应打印两条原文路径，实际: {printed}")
            missing = [p for p in printed if not os.path.isfile(p)]
            self.assertEqual(missing, [], f"--path 拼出的路径必须真实存在，缺失: {missing}")
            self.assertTrue(any(SID_A in p for p in printed))
            self.assertTrue(any(SID_B in p for p in printed))

    def test_legacy_csv_without_root_column_falls_back_to_global_dir(self):
        """旧 CSV（没有 root 列）行为不变：退回全局 sessions 根。"""
        row = {"path": "proj/session.jsonl"}  # 没有 root 键
        self.assertEqual(sx.session_path(row), os.path.join(sx.SESS_DIR, "proj/session.jsonl"))
        self.assertEqual(sx.session_path({"path": "a/b.jsonl", "root": ""}), os.path.join(sx.SESS_DIR, "a/b.jsonl"))


if __name__ == "__main__":
    unittest.main()
