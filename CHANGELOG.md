# Changelog

## 0.2.0 — 2026-12-05

- 补上第一批**行为测试**（16 条，`python3 -m unittest discover -s test`）：目录名→项目路径还原、
  会话分类（main/fabric/subagent）、正文抽取、时长、单个会话解析（轮数/模型/工具调用/标题）、
  CSV 表头与 `FIELDS` 一致。此前 `npm run check` 只做 ast 语法检查，0 行为测试。
- 解析器不再靠字面子串认标记：`"type":"session"` / `"type":"model_change"` / `"role":"user"` 改为
  容忍空白的正则 —— 原本任何被别的工具改写成带空格 JSON 的会话都会被**静默跳过**（轮数/模型全空）。
- `package.json` 补 `scripts.test` / `scripts.validate`。

## 0.1.0

- 把 4k+ 会话抽成 `index.csv` / `index.md` / `stats.md`，配查询 CLI `sessidx`。
