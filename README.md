# pi 会话索引

把 `~/.pi/agent/sessions/` 里所有 pi 会话（主会话 + fabric/subagent 转录）抽成可检索索引。

![sessidx](docs/demo.png)

*实机截图：`sessidx -p pi-plugins -n 6` —— 时间/时长/轮数/字节/cwd/标题/会话 id/模型一眼看到。*

## 文件

| 文件 | 内容 |
|---|---|
| `build-index.py` | 扫描器：只读，不修改任何会话文件；约 3 s 扫完 1.8k 会话 / 1.1 GiB |
| `index.csv` | 一行一个会话（`start,cwd,kind,session_id,dur_min,user_turns,asst_turns,tool_calls,models,title,size_kb,cwd_exists,end,path`） |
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

## 已知口径

- `kind`：`main` 正常交互 / `fabric` fabric_exec 子代理（`.fabric/`）/ `subagent` 子代理 run 目录与 worker transcript。
- `cwd` 优先取会话头里的 `cwd`；缺失时按目录名 `--home-user-proj--` 还原（按真实目录贪心合并，避免把 `lobcorp-remake` 拆成 `lobcorp/remake`）。
- `cwd_exists=no` + `cwd_note=moved:/新路径` 表示旧家目录 `/home/xuqianhui1001` 已改名为 `/home/xuqianhui`（969 个会话）；`cwd_note=stale` 表示目录真的没了（25 个）。
- `dur_min` = 首末消息时间差，不等于实际工作时长（跨天会话会很大）。
- 会话文件本身 1.1 GiB，删旧会话前先看 `stats.md`。
