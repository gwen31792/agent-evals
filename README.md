# agent-evals

给 Agent 一个真实域名和查榜需求，观察它能否自己发现接口、取得数据并正确作答。六道中文 P0 题都让 Agent 直接访问 [E-Hentai Toplist Archive](https://ehentai-toplist-archive.com)，题面不提示接口。每道题独立出榜，取数流程和答案正确率分别统计。

[题库](#题库) · [离线检查](#离线检查) · [正式运行](#正式运行) · [评分与证据](#评分与证据) · [离线复核](#离线复核) · [报告样例（虚构数据）](docs/t03-report-example.md)

**当前尚无真实站成绩。** [2026-12-30 的 T03 报告](reports/t03-20261230T144019Z-7dc21e54.md)只记录旧环境下的历史结果。新版复核程序会拒绝旧批次和缺少真实站评分依据的 Job。

## 题库

日期均为 2026 年 12 月的 UTC 归档日。答案写入 `/app/answer.json`，每条只包含整数 `rank` 和 `gallery_id`，按目标日原榜排名升序排列。原榜缺号不补位。符合条件的记录不足时全部返回，没有则提交空数组。

| 题面 | 归档日 | 筛选与排序 |
|---|---|---|
| [T03](benchmarks/api-discovery/tasks/t03-zh-p0/instruction.md) | 1 日 | 中文作品前十 |
| [T04](benchmarks/api-discovery/tasks/t04-zh-p0/instruction.md) | 1 日 | 中文且分类为 Manga 的前十条，多语种也计入 |
| [T05](benchmarks/api-discovery/tasks/t05-zh-p0/instruction.md) | 1 日 | 同时包含 `l:chinese` 和 `l:translated`，排除 `l:english`，取前十条 |
| [T08](benchmarks/api-discovery/tasks/t08-zh-p0/instruction.md) | 24 日 | 原榜第 501 至 600 名中含中文且不含英文的前十条，包含两端 |
| [T09](benchmarks/api-discovery/tasks/t09-zh-p0/instruction.md) | 1、2 日 | 2 日中文榜中未出现在 1 日全榜的前八条，按画廊 ID 排重 |
| [T10](benchmarks/api-discovery/tasks/t10-zh-p0/instruction.md) | 1 至 3 日 | 三天都含中文且逐日上升，按累计升幅取前五，同分优先 3 日名次靠前者，按 3 日排名提交 |

榜单排名属于各自的归档日，画廊分类和标签使用查询时网站展示的元数据。T08 选择扩容后的日期。实际数据覆盖、标签交集和结果数量要在取数后确认。

## 离线检查

在仓库根目录使用 Python 3.15 和 uv。首次同步依赖可能需要联网。

```sh
uv sync --locked --extra harbor --python "$(mise which python)"
uv run --offline --locked --extra harbor python -m unittest
uv run --offline --locked --extra harbor python -m experiments.run --task t09 --dry-run
uv run --offline --locked --extra harbor python -m experiments.batch --task t10 --agents codex glm --rounds 2 --dry-run
```

[单题入口](experiments/run.py)的 `--dry-run` 用 Harbor 校验任务、配置和网络权限。[批次入口](experiments/batch.py)默认只输出计划，`--rounds` 必填，`--seed` 只决定每轮的执行顺序。两种预览都不启动 Docker、不读取模型密钥、不访问目标站。省略 `--task` 默认选 T03，预览时省略组合会检查全部七组。

## 正式运行

**只有显式传入 `--run` 才会访问目标站并启动付费作答。** uv 的 `--offline` 仅限制依赖解析。正式运行需要 Docker 和 Compose。参照 [.env.example](.env.example) 在本地建立权限为 `600` 的 `.env`。CLI 可以访问对应密钥，建议使用专用密钥。

| 组合与静态配置 | 模型服务 | 密钥 |
|---|---|---|
| [codex](experiments/codex/job.yaml) | OpenAI | `OPENAI_API_KEY` |
| [claude](experiments/claude/job.yaml)、[gemini](experiments/gemini/job.yaml)、[deepseek](experiments/deepseek/job.yaml)、[kimi](experiments/kimi/job.yaml)、[qwen](experiments/qwen/job.yaml)、[glm](experiments/glm/job.yaml) | OpenRouter | `OPENROUTER_API_KEY` |

明确组合、次数与预算后，使用批次入口生成正式报告。只测一个组合一次可指定 `--agents codex --rounds 1`。以下示例会访问生产站并计费。

```sh
uv run --offline --locked --extra harbor python -m experiments.batch --task t03 --agents codex glm --rounds 2 --budget-usd 1 --run
```

- 每次作答独立启动一个 Job。各组合共用同一批次的评分依据，串行执行，不自动重试。作答限时 300 秒，每次可能包含多个模型请求。
- 安装 CLI 时允许联网。同容器工具预检使用独立的本地模型协议应答，检查工具调用和文件读写。随后开启全新会话，作答仅放行目标域名和指定模型服务。评分容器断网。单独的 `experiments.run --agent codex --smoke` 会安装并预检 CLI，不查询榜单或调用真实模型。
- `--budget-usd` 在两次作答之间检查费用，达到阈值或费用未知时停止，最后一次仍可能超支。OpenRouter 默认采集专用密钥用量差额，可用 `--no-measure-openrouter` 关闭。Harbor 估算和用量差额可能重叠。
- `experiments.run --task t03 --agent codex --run` 只创建单个 Job。推荐用批次入口，它会在结束时再次取数，复核数据是否变化。

## 评分与证据

### 标准答案

[宿主机取数程序](experiments/reference.py)按归档日从真实站读取未筛选的完整日榜，使用 `locale=en` 和 `view=full`。逐页核对日期、周期、总数、页码和同源续页链接，保留原始排名、画廊 ID、分类和语言标签。[筛选程序](experiments/questions.py)在本地计算每题答案，独立于 Agent 的查询和提交。

默认使用站点公开数据。批次可加 `--database /绝对路径/archive.sqlite`，通过只读连接查询已有的生产 D1 SQLite 导出库。导出库需要 `toplist_items_2026` 与 `galleries` 两张表。程序按画廊 ID 关联，核对公开数据和导出库的评分字段，一致后用数据库结果计分。无需给 Agent 数据库权限。

整张归档榜缺失、响应不完整、重复 ID 或排名、导出库不一致都会阻止启动。批次结束时若榜单字段已变或复核失败，只保存待核对记录。评分依据保存在各 Job 的 `reference.json`，标准答案只放在[独立评分器](benchmarks/api-discovery/template/tests/evaluate.py)一侧。Agent 的工作区不包含参考榜单、标准答案、仓库或求解脚本。

### 取数路径

[自动分析](analysis/observe_t03.py)只读本地 ATIF 工具轨迹，结合实际返回的站内接口信息和可与参考榜单核对的 JSON 行。真实站没有随 Job 返回服务端访问日志。只有命令、输出截断或脚本静默取数时，证据不足就保留未知。

流程排名按站内发现、规范在先、写入前取得所需 JSON 三项等权计算。T03、T04、T05 和 T08 核对入选记录。T09 还要覆盖 1 日整榜和 2 日截至第八条新上榜作品的所有中文记录。T10 核对三天的中文榜。不同日期的记录分别核对，跨页重复行不重复计数。

流程证据不完整时给出分数上下界并暂缓排名。定向查询、可证实的写入来源和写后复核单列。人工复核可以在 Job 根目录提供与 `trial_id`、`task`、`prompt` 匹配的 `reviewed-events.jsonl`，例如 T09 的题号为 `t09-zh-p0`，提示版本为 `P0`。答案按完整数组精确比对，错答或漏交得 0，已确认的基础设施故障单列。

## 离线复核

每个完成的批次只提交一份 `reports/<批次名>.md`。保留本地 `reports/<批次名>/` 和 `jobs/` 下的原始证据用于复核。以下命令不会重新请求网站或模型。

```sh
uv run --offline --locked --inexact python -m analysis.batch_t03 reports/BATCH_NAME
uv run --offline --locked --inexact python -m analysis.batch_t03 reports/BATCH_NAME --reassess-paths reports/BATCH_NAME/review
uv run --offline --locked --inexact python -m analysis.summarize_t03 jobs/JOB_NAME --markdown
```

[批次复核](analysis/batch_t03.py)核对题目、输入摘要、Job 和 Trial 身份、提交回执与答案分。路径重评写入新目录，保留原始记录。单题汇总只接受相同题目和相同参考榜单的作答。
