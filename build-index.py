#!/usr/bin/env python3
"""build-index.py —— 给所有 pi 会话建可检索索引（只读扫描，不改任何会话文件）。

扫描 ~/.pi/agent/sessions/**/*.jsonl，为每个会话抽：
  项目(cwd) / 会话 id / 起止时间 / 时长 / 用户轮数 / 助手轮数 / 工具调用数 /
  用过的模型 / 首条用户提问（标题）/ 文件大小 / 相对路径

输出（默认目录 = 本脚本所在目录）：
  index.csv   一行一个会话，UTF-8，可直接 grep / 丢给 python / pandas
  index.md    按项目分组的可读索引（新→旧）
  stats.md    汇总统计（按项目、按月）

用法:
  ./build-index.py                # 全量重建
  ./build-index.py --out DIR      # 指定输出目录
  ./build-index.py --since 2026-10-20   # 只看该日期之后开始的会话（增量预览）
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

# 2026-11-02 起：项目可把会话放在 <repo>/.pi/sessions（项目内 pi/settings.json sessionDir）。
#
# 会话目录解析（2026-12-05 审计 §2.5）：这里原先硬编码了本机两个仓库路径，换机/加删项目都要改代码。
# 现在的顺序是「显式 > 设置文件 > 已扫描到的 cwd 反推」，一级有值就不再往后猜：
#
#   ① PI_PROJECT_SESSION_DIRS（冒号分隔）—— 显式清单，整体覆盖下面各级的项目目录；
#   ② 设置文件里的 sessionDir —— <agentDir>/settings.json 的用户级 sessionDir，以及每个已知 cwd 的
#      <cwd>/.pi/settings.json（pi 的 configuration.md：项目 sessionDir 在项目信任判定之前读取）；
#   ③ 已扫描到的会话 cwd 反推 —— 该 cwd 下存在 <cwd>/.pi/sessions 就扫它。
#
# 一条项目会话目录都找不到时**只扫全局目录**（PI_SESSION_DIR，默认 <agentDir>/sessions），不臆测路径。
GLOBAL_SESSION_ENV = "PI_SESSION_DIR"
PROJECT_SESSION_ENV = "PI_PROJECT_SESSION_DIRS"
TITLE_MAX = 90
# pi 自己写的是紧凑 JSON，但这些标记原本按字面子串匹配（`"role":"user"`），
# 任何带空格的同类行（别的工具改写过、或 json.dumps 默认 separators）都会被静默跳过。
# 2026-12-05 审计：改成容忍空白的正则，行为不变但不再依赖“恰好紧凑”。
_LINE_HINT = re.compile(r'"role"\s*:\s*"(user|assistant)"')
_SESSION_HINT = re.compile(r'"type"\s*:\s*"session"')
_MODEL_HINT = re.compile(r'"type"\s*:\s*"model_change"')
_MODEL_ID = re.compile(r'"modelId"\s*:\s*"([^"]+)"')


def _home(env) -> str:
    return env.get("HOME") or os.path.expanduser("~")


def _resolve_path(raw: str, base: str, env) -> str:
    """展开 ~ 与相对路径（pi 的规则：相对路径按工作目录 / 项目根解析）。"""
    if raw.startswith("~"):
        rest = raw[1:].lstrip("/")
        return os.path.normpath(os.path.join(_home(env), rest)) if rest else os.path.normpath(_home(env))
    if os.path.isabs(raw):
        return os.path.normpath(raw)
    return os.path.normpath(os.path.join(base, raw))


def _dedupe(paths) -> list[str]:
    seen, out = set(), []
    for p in paths:
        key = os.path.normpath(p)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def agent_dir(env) -> str:
    """pi 的 agent 目录（与 pi-session-lock / pi-auto 等口径一致）。"""
    return _resolve_path(env.get("PI_CODING_AGENT_DIR") or "~/.pi/agent", os.getcwd(), env)


def settings_session_dir(settings_path: str, base: str, env) -> str:
    """读一个 pi settings.json 的顶层 sessionDir；文件不存在/无该键/不是字符串都返回 ""。"""
    try:
        with open(settings_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return ""
    value = raw.get("sessionDir") if isinstance(raw, dict) else None
    if not isinstance(value, str) or not value.strip():
        return ""
    return _resolve_path(value.strip(), base, env)


def global_session_dir(env) -> str:
    return _resolve_path(env.get(GLOBAL_SESSION_ENV) or os.path.join(agent_dir(env), "sessions"), os.getcwd(), env)


def project_session_dirs(env, probe_cwds=()) -> list[str]:
    """项目会话目录：① 显式清单 > ② 设置文件 > ③ 已扫描到的 cwd 反推。"""
    explicit = [p.strip() for p in (env.get(PROJECT_SESSION_ENV) or "").split(os.pathsep) if p.strip()]
    if explicit:
        return _dedupe(_resolve_path(p, os.getcwd(), env) for p in explicit)

    found = []
    user_level = settings_session_dir(os.path.join(agent_dir(env), "settings.json"), os.getcwd(), env)
    if user_level:
        found.append(user_level)
    for cwd in probe_cwds:
        if not cwd or not os.path.isdir(cwd):
            continue
        configured = settings_session_dir(os.path.join(cwd, ".pi", "settings.json"), cwd, env)
        if configured:
            found.append(configured)
            continue
        in_project = os.path.join(cwd, ".pi", "sessions")
        if os.path.isdir(in_project):
            found.append(in_project)
    return _dedupe(found)


def session_dirs(env, probe_cwds=()) -> list[str]:
    """要扫描的会话目录：全局目录永远排第一（它也是 parse_session 的相对路径基准）。"""
    dirs = _dedupe([global_session_dir(env), *project_session_dirs(env, probe_cwds)])
    return [d for d in dirs if os.path.isdir(d)] or [dirs[0]]


def project_from_dirname(d: str) -> str:
    """--home-xuqianhui-lobcorp-remake-- → /home/xuqianhui/lobcorp-remake

    目录名把 / 换成了 -，所以不能简单地把所有 - 还原成 /（会造出 lobcorp/remake）。
    这里按「能拼成真实存在的路径就合并」贪心还原；拼不出来就保留 - 原样。
    """
    if not d.startswith("--"):
        return ""
    toks = d.strip("-").split("-")
    if not toks or not toks[0]:
        return ""
    segs, cur = [], toks[0]
    for t in toks[1:]:
        cand = "/".join(segs + [cur + "-" + t])
        if os.path.isdir("/" + cand):
            cur = cur + "-" + t
        else:
            segs.append(cur)
            cur = t
    segs.append(cur)
    return "/" + "/".join(segs)


def classify(path: str) -> tuple[str, str]:
    """返回 (kind, 用于兜底 cwd 的项目目录名)

    kind: main        —— 正常交互会话
          fabric      —— fabric_exec 子代理会话（.fabric/ 下）
          subagent    —— 子代理 run 目录 / worker transcript
    """
    parts = path.split(os.sep)
    if parts[0] == ".fabric":
        return "fabric", (parts[1] if len(parts) > 1 else "")
    if parts[0] == "subagent-artifacts":
        return "subagent", ""
    # ./<sessionid>/<uuid>/run-N/session.jsonl
    if len(parts) > 2 and re.match(r"^\d{4}-\d\d-\d\dT", parts[0]):
        return "subagent", ""
    return "main", (parts[0] if len(parts) > 1 else "")


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for b in content:
            if isinstance(b, dict) and b.get("type") == "text":
                t = b.get("text") or ""
                if t.strip():
                    parts.append(t)
        return "\n".join(parts)
    return ""


def parse_session(path: str, base: str | None = None) -> dict:
    st = os.stat(path)
    base = base or session_dirs(os.environ)[0]
    rel = os.path.relpath(path, base)
    kind, proj_dir = classify(rel)
    row = {
        "kind": kind,
        "session_id": "",
        "cwd": "",
        "start": "",
        "end": "",
        "user_turns": 0,
        "asst_turns": 0,
        "tool_calls": 0,
        "models": [],
        "title": "",
        "size_kb": round(st.st_size / 1024, 1),
        "path": rel,
        "root": base,
        "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds"),
    }
    models = set()
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                head = line[:120]
                # 会话头：只解析前若干行里的 session 记录
                if _SESSION_HINT.search(line):
                    try:
                        o = json.loads(line)
                    except Exception:
                        o = None
                    if o and o.get("type") == "session":
                        row["session_id"] = o.get("id") or row["session_id"]
                        row["cwd"] = o.get("cwd") or row["cwd"]
                        row["start"] = (o.get("timestamp") or "")[:19]
                        continue
                if _MODEL_HINT.search(line):
                    m = _MODEL_ID.search(line)
                    if m:
                        models.add(m.group(1))
                    continue
                if not _LINE_HINT.search(line):
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") != "message":
                    continue
                msg = o.get("message") or {}
                role = msg.get("role")
                ts = (o.get("timestamp") or msg.get("timestamp") or "")[:19]
                if ts:
                    row["start"] = row["start"] or ts
                    row["end"] = ts
                if role == "user":
                    txt = text_of(msg.get("content"))
                    if txt.strip():
                        row["user_turns"] += 1
                        if not row["title"]:
                            row["title"] = " ".join(txt.split())[:TITLE_MAX]
                elif role == "assistant":
                    row["asst_turns"] += 1
                    if msg.get("model"):
                        models.add(msg["model"])
                    c = msg.get("content")
                    if isinstance(c, list):
                        row["tool_calls"] += sum(
                            1 for b in c if isinstance(b, dict) and b.get("type") == "toolCall"
                        )
    except OSError as e:
        row["title"] = f"<读取失败: {e}>"
    if not row["session_id"]:
        m = re.search(r"_([0-9a-f]{8}-[0-9a-f-]{27})\.jsonl$", os.path.basename(path))
        row["session_id"] = m.group(1) if m else os.path.basename(path)[:8]
    if not row["start"]:
        m = re.match(r"(\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d)", os.path.basename(path))
        if m:
            row["start"] = m.group(1).replace("T", "T").replace("-", "-", 2)
            row["start"] = m.group(1).replace("T", " ").replace("-", "-", 2)
            # 文件名形如 2026-10-13T07-18-16 → 只把「时间部分」的 - 换回 :
            d, _, t = row["start"].partition(" ")
            row["start"] = d + " " + t.replace("-", ":")
    if not row["cwd"]:
        row["cwd"] = project_from_dirname(proj_dir)
    row["models"] = sorted(models)
    row["dur_min"] = dur_minutes(row["start"], row["end"])
    row["cwd_exists"] = "yes" if row["cwd"] and os.path.isdir(row["cwd"]) else "no"
    # cwd 备注：历史 home 改名（/home/xuqianhui1001 → /home/xuqianhui）的会话标 moved，
    # 其余不存在的标 stale，方便区分「旧家目录」和「真删掉的目录」
    note = ""
    if row["cwd_exists"] == "no" and row["cwd"]:
        alt = row["cwd"].replace("/home/xuqianhui1001", "/home/xuqianhui", 1)
        if alt != row["cwd"] and os.path.isdir(alt):
            note = "moved:" + alt
        else:
            note = "stale"
    row["cwd_note"] = note
    return row


def dur_minutes(a: str, b: str) -> str:
    if not a or not b:
        return ""
    try:
        fmt = "%Y-%m-%dT%H:%M:%S"
        ta = datetime.strptime(a[:19], fmt)
        tb = datetime.strptime(b[:19], fmt)
        return str(int((tb - ta).total_seconds() // 60))
    except Exception:
        return ""


FIELDS = [
    "start", "cwd", "kind", "session_id", "dur_min", "user_turns", "asst_turns",
    "tool_calls", "models", "title", "size_kb", "cwd_exists", "cwd_note", "end", "path", "root",
]
# `path` 相对各自的扫描根（`root`）：全局会话的 root 就是全局 sessions 根，项目会话的 root 是
# 项目会话目录（2026-12-05：读方以前一味用全局根拼，~25% 的项目会话拼不出真实路径）。


def collect(bases, since: str | None = None):
    rows, seen = [], set()
    for base in bases:
        for root, _dirs, names in os.walk(base):
            for n in sorted(names):
                if not n.endswith(".jsonl"):
                    continue
                p = os.path.join(root, n)
                key = os.path.realpath(p)  # 嵌套目录（项目目录落在全局目录里）只算一次
                if key in seen:
                    continue
                seen.add(key)
                r = parse_session(p, base)
                if since and (r["start"] or "9999") < since:
                    continue
                rows.append(r)
    rows.sort(key=lambda r: (r["start"] or "", r["session_id"]), reverse=True)
    return rows


def write_csv(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            d = dict(r)
            d["models"] = ",".join(r["models"])
            w.writerow(d)


def write_md(rows, path, total_files, dirs):
    main = [r for r in rows if r["kind"] == "main"]
    sub = [r for r in rows if r["kind"] != "main"]
    by_proj = defaultdict(list)
    for r in main:
        by_proj[r["cwd"] or "<未知>"].append(r)
    lines = [
        "# pi 会话索引",
        "",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 会话总数：**{len(rows)}**（扫描 {' + '.join(f'`{d}`' for d in dirs)}，共 {total_files} 个 .jsonl）",
        f"  - 主会话 {len(main)}（按项目分组，见下）",
        f"  - 子代理会话 {len(sub)}（fabric {sum(1 for r in sub if r['kind']=='fabric')} / "
        f"subagent run {sum(1 for r in sub if r['kind']=='subagent')}）",
        f"- 项目数：**{len(by_proj)}**",
        "- 字段：起始时间 / 时长(min) / 用户轮 / 助手轮 / 工具调用 / 模型 / 首条提问 / 大小 / 会话 id",
        "- 精确检索用 `index.csv`（含子代理会话，带 kind 列）；原文在全局或项目 `.pi/sessions/`，用 `sess <关键词>` 搜内容",
        "",
        "## 目录",
        "",
    ]
    order = sorted(by_proj.items(), key=lambda kv: max(r["start"] or "" for r in kv[1]), reverse=True)
    for i, (proj, rs) in enumerate(order, 1):
        lines.append(f"{i}. [{proj}](#p{i}) — {len(rs)} 个会话")
    lines.append("")
    for i, (proj, rs) in enumerate(order, 1):
        stale = sum(1 for r in rs if r["cwd_note"] == "stale")
        moved = sum(1 for r in rs if r["cwd_note"].startswith("moved:"))
        mark = ""
        if stale:
            mark += f"　⚠ {stale} 个会话的 cwd 已不存在"
        if moved:
            mark += f"　↪ {moved} 个会话的 cwd 已迁到新家目录"
        lines.append(f'<a id="p{i}"></a>')
        lines.append(f"## {proj}" + mark)
        lines.append("")
        lines.append("| 起始 | 时长 | 用户轮 | 助手轮 | 工具 | 模型 | 首条提问 | 大小 | 会话 id |")
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for r in rs:
            title = (r["title"] or "(空)").replace("|", "\\|")
            models = ",".join(r["models"]) or "-"
            lines.append(
                f"| {r['start'] or '-'} | {r['dur_min'] or '-'} | {r['user_turns']} | {r['asst_turns']} "
                f"| {r['tool_calls']} | {models} | {title} | {r['size_kb']}K | `{r['session_id']}` |"
            )
        lines.append("")
    if sub:
        lines.append("## 附：子代理会话（未展开）")
        lines.append("")
        lines.append("这些是 `fabric_exec` / 子代理的转录，数量大、内容冗余，只在 `index.csv` 里保留明细。")
        lines.append("")
        lines.append("| 类型 | 项目 | 会话数 |")
        lines.append("|---|---|---|")
        cnt = Counter((r["kind"], r["cwd"] or "<未知>") for r in sub)
        for (k, p), n in cnt.most_common(40):
            lines.append(f"| {k} | {p} | {n} |")
        lines.append("")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def write_stats(rows, path):
    by_proj = Counter(r["cwd"] or "<未知>" for r in rows if r["kind"] == "main")
    by_kind = Counter(r["kind"] for r in rows)
    by_month = Counter((r["start"] or "?")[:7] for r in rows if r["kind"] == "main")
    by_model = Counter(m for r in rows for m in r["models"])
    users = sum(r["user_turns"] for r in rows)
    tools = sum(r["tool_calls"] for r in rows)
    size = sum(r["size_kb"] for r in rows) / 1024
    lines = ["# pi 会话统计", "",
             f"- 会话 {len(rows)}，用户轮 {users}，工具调用 {tools}，磁盘 {size:.0f} MiB", ""]
    for name, c in (("按类型", by_kind), ("按项目（仅主会话）", by_proj),
                    ("按月（仅主会话）", by_month), ("按模型", by_model)):
        lines += [f"## {name}", "", "| 键 | 会话数 |", "|---|---|"]
        for k, v in c.most_common(40):
            lines.append(f"| {k} | {v} |")
        lines.append("")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--since", default=None, help="只保留 start >= YYYY-MM-DD 的会话")
    a = ap.parse_args()
    env = os.environ
    bases = session_dirs(env)
    if not any(os.path.isdir(d) for d in bases):
        sys.exit(f"找不到会话目录 {bases}")
    rows = collect(bases, a.since)
    # ③ 已扫描到的会话 cwd 反推：会话自己指向的项目若另有会话目录，补扫一遍。
    # 只有真发现新目录才重扫（collect 按 realpath 去重，重扫结果与增量合并等价且排序正确）。
    derived = [d for d in project_session_dirs(env, sorted({r["cwd"] for r in rows if r["cwd"]})) if d not in bases]
    extra = [d for d in derived if os.path.isdir(d)]
    if extra:
        bases = bases + extra
        rows = collect(bases, a.since)
    total = sum(1 for b in bases for _r, _d, ns in os.walk(b) for n in ns if n.endswith(".jsonl"))
    os.makedirs(a.out, exist_ok=True)
    write_csv(rows, os.path.join(a.out, "index.csv"))
    write_md(rows, os.path.join(a.out, "index.md"), total, bases)
    write_stats(rows, os.path.join(a.out, "stats.md"))
    print(f"会话 {len(rows)} 个（目录内共 {total} 个 .jsonl）→ {a.out}/index.csv, index.md, stats.md")


if __name__ == "__main__":
    main()
