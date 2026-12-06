# Changelog

## 0.2.2 — 2026-12-06

- **`sessidx` 退出码**：`--path` / `--json` 无命中时返回 **1**（脚本可判「没匹配」），纯列表无命中仍 0；
  用法错误 2（argparse）。退出码写进 `--help` 的 docstring。
- 新增 `.github/workflows/ci.yml`（语法检查 + unittest）。

## 0.2.1 — 2026-12-05

- **修 bug：`sessidx --path` 对项目会话拼错路径**。`index.csv` 新增 `root` 列（该会话所属扫描根），
  `path` 语义仍是「相对 root」不变；`sessidx --path` 改为 `join(root or SESS_DIR, path)`，旧 CSV
  （没有 `root` 列）退回全局根。实测：全量 6720 行旧拼法 1528 行（22.7%）拼不出文件，新拼法 **0 行**；
  `--path` 输出 2000 条缺失 0（其中项目会话 659 条）。新增用例
  `test/test_session_dirs.py::TestSessionPath::test_path_column_and_sessidx_path_both_exist`
  （全局根 + 项目根各一个会话，断言 `--path` 两条路径真实存在，缺一即红）与
  `test_legacy_csv_without_root_column_falls_back_to_global_dir`。
- 重建 `index.csv` / `index.md` / `stats.md`（6720 个会话）。
- 不再硬编码项目会话目录（原来写死了 `~/y700-elden/.pi/sessions`、
  `~/coolapk-desktop-dev/.pi/sessions`，换机/加删项目都要改代码）。现在按
  `PI_PROJECT_SESSION_DIRS` → `settings.json` 的 `sessionDir`（用户级 + 每个 cwd 的项目级）→
  已扫描到的 cwd 反推 `<cwd>/.pi/sessions` 解析；一级有值就不往后猜，都找不到就只扫全局目录。
  `collect()` 按 realpath 去重（嵌套目录不会重复计入），并新增 `test/test_session_dirs.py`
  覆盖三种来源与「只扫全局」的退化（纯临时目录合成，不读本机数据）。
- `write_md`/`write_stats` 改用 `with open(...)`（不再漏文件句柄）。

## 0.2.0 — 2026-12-05

- 补上第一批**行为测试**（16 条，`python3 -m unittest discover -s test`）：目录名→项目路径还原、
  会话分类（main/fabric/subagent）、正文抽取、时长、单个会话解析（轮数/模型/工具调用/标题）、
  CSV 表头与 `FIELDS` 一致。此前 `npm run check` 只做 ast 语法检查，0 行为测试。
- 解析器不再靠字面子串认标记：`"type":"session"` / `"type":"model_change"` / `"role":"user"` 改为
  容忍空白的正则 —— 原本任何被别的工具改写成带空格 JSON 的会话都会被**静默跳过**（轮数/模型全空）。
- `package.json` 补 `scripts.test` / `scripts.validate`。

## 0.1.0

- 把 4k+ 会话抽成 `index.csv` / `index.md` / `stats.md`，配查询 CLI `sessidx`。
