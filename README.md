# pi 会话索引

把 `~/.pi/agent/sessions/` 里所有 pi 会话（主会话 + fabric/subagent 转录）抽成可检索索引。

![sessidx](docs/demo.png)

*实机截图：`sessidx -p pi-plugins -n 6` —— 时间/时长/轮数/字节/cwd/标题/会话 id/模型一眼看到。*

## 文件

| 文件 | 内容 |
|---|---|
| `build-index.py` | 扫描器：只读，不修改任何会话文件；约 3 s 扫完 1.8k 会话 / 1.1 GiB |
| `index.csv` | 一行一个会话（`start,cwd,kind,session_id,dur_min,user_turns,asst_turns,tool_calls,models,title,size_kb,cwd_exists,cwd_note,end,path,root`） |
| `index.md` | 按项目分组的可读索引（仅主会话；子代理会话只给汇总表） |
| `stats.md` | 按类型 / 项目 / 月 / 模型 的计数 |
| `sessidx` | 查询 CLI（软链到 `~/.local/bin/sessidx`） |

## 用法

```bash
sessidx                          # 最近 20 个主会话
sessidx 稳定                      # 标题/项目/模型里含「稳定」
sessidx -p y700-elden 崩溃        # 限定项目 + 关键词
sessidx --since 2026-10-20 -n 50
sessidx --id 01a19c09 --path     # 打印原文路径，可直接 read/cat
sessidx --all                    # 含子代理会话
sessidx --rebuild                # 先重建索引
```

重建：`./build-index.py`（或 `sessidx --rebuild`）。
想看**内容**而不是标题，用 `sess <关键词>`（扫原文，慢）。

## 扫哪些目录

除了全局目录（`PI_SESSION_DIR`，默认 `<agentDir>/sessions`，`agentDir` = `PI_CODING_AGENT_DIR` 或 `~/.pi/agent`），
项目把会话放在仓内时（`sessionDir` 或 `<repo>/.pi/sessions`）按下面三级找，**不内置任何本机路径**：

| 级 | 来源 | 说明 |
|---|---|---|
| ① | `PI_PROJECT_SESSION_DIRS` | 冒号分隔的显式清单，设了就**只用它**（不再看 ②③） |
| ② | `settings.json` 的 `sessionDir` | 用户级 `<agentDir>/settings.json`，以及每个已知 cwd 的 `<cwd>/.pi/settings.json`（相对路径按项目根解析） |
| ③ | 已扫描到的会话 cwd 反推 | 会话头里的 `cwd` 指向的项目若存在 `<cwd>/.pi/sessions`，补扫一轮 |

一条项目来源都找不到时**只扫全局目录**，不猜别的仓——换机/新建项目不需要改代码。

## 已知口径

- `kind`：`main` 正常交互 / `fabric` fabric_exec 子代理（`.fabric/`）/ `subagent` 子代理 run 目录与 worker transcript。
- `cwd` 优先取会话头里的 `cwd`；缺失时按目录名 `--home-user-proj--` 还原（按真实目录贪心合并，避免把 `lobcorp-remake` 拆成 `lobcorp/remake`）。
- `cwd_exists=no` + `cwd_note=moved:/新路径` 表示旧家目录 `/home/xuqianhui1001` 已改名为 `/home/xuqianhui`（969 个会话）；`cwd_note=stale` 表示目录真的没了（25 个）。
- `path` 是**相对各自扫描根**的相对路径，`root` 就是那个扫描根（全局会话的 `root` = 全局 sessions 根，项目会话的 `root` = 项目会话目录），所以 `sessidx --path` 拼出来的是真实路径；旧 `index.csv`（没有 `root` 列）仍按全局根拼（兼容）。
- `dur_min` = 首末消息时间差，不等于实际工作时长（跨天会话会很大）。
- 会话文件本身 1.1 GiB，删旧会话前先看 `stats.md`。
