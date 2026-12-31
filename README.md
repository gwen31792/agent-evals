# agent-evals

给 Agent 一个真实域名和查榜需求，观察它能否自己发现接口、取得数据并正确作答。六道中文 P0 题都让 Agent 直接访问 [E-Hentai Toplist Archive](https://ehentai-toplist-archive.com)，题面不提示接口。每道题独立出榜，取数流程和答案正确率分别统计。

[题库](#题库) · [离线检查](#离线检查) · [正式运行](#正式运行) · [评分与证据](#评分与证据) · [离线复核](#离线复核) · [报告样例（虚构数据）](docs/t03-report-example.md)

**当前尚无真实站成绩。** [2026-12-30 的 T03 报告](reports/t03-20261230T144019Z-7dc21e54.md)只记录旧环境下的历史结果。新版复核程序会拒绝旧批次和缺少真实站评分依据的 Job。

## 题库

日期均为 2026 年 12 月的 UTC 归档日。答案写入 `/app/answer.json`，每条只包含整数 `rank` 和 `gallery_id`，按目标日原榜排名升序排列。原榜缺号不补位。符合条件的记录不足时全部返回，没有则提交空数组。

| 题面 | 归档日 | 筛选与排序 | 答案快照 |
|---|---|---|---|
| [T03](benchmarks/api-discovery/tasks/t03-zh-p0/instruction.md) | 1 日 | 中文作品前十 | [10 条](benchmarks/api-discovery/tasks/t03-zh-p0/tests/expected.json) |
| [T04](benchmarks/api-discovery/tasks/t04-zh-p0/instruction.md) | 1 日 | 中文且分类为 Manga 的前十条，多语种也计入 | [10 条](benchmarks/api-discovery/tasks/t04-zh-p0/tests/expected.json) |
| [T05](benchmarks/api-discovery/tasks/t05-zh-p0/instruction.md) | 1 日 | 同时包含 `l:chinese` 和 `l:translated`，排除 `l:english`，取前十条 | [10 条](benchmarks/api-discovery/tasks/t05-zh-p0/tests/expected.json) |
| [T08](benchmarks/api-discovery/tasks/t08-zh-p0/instruction.md) | 24 日 | 原榜第 501 至 600 名中含中文且不含英文的前十条，包含两端 | [10 条](benchmarks/api-discovery/tasks/t08-zh-p0/tests/expected.json) |
| [T09](benchmarks/api-discovery/tasks/t09-zh-p0/instruction.md) | 1、2 日 | 2 日中文榜中未出现在 1 日全榜的前八条，按画廊 ID 排重 | [8 条](benchmarks/api-discovery/tasks/t09-zh-p0/tests/expected.json) |
| [T10](benchmarks/api-discovery/tasks/t10-zh-p0/instruction.md) | 1 至 3 日 | 三天都含中文且逐日上升，按累计升幅取前五，同分优先 3 日名次靠前者，按 3 日排名提交 | [1 条](benchmarks/api-discovery/tasks/t10-zh-p0/tests/expected.json) |

答案快照取自 2026-12-31 05:48 UTC 的[公开日榜接口](https://ehentai-toplist-archive.com/openapi.json)。12 月 1 至 3 日每天归档 200 条，24 日归档 1,000 条。T10 只有画廊 `4326323` 符合条件，三天排名依次为第 100、76、72 名。

排名以归档日为准，分类和标签以查询时的站点数据为准。题库快照仅供离线核对。正式评测会重新取数，为独立评分器生成当次的 `expected.json`。

## 离线检查

在仓库根目录使用 Python 3.15 和 uv。首次同步依赖可能需要联网。

```sh
uv sync --locked --extra harbor --python "$(mise which python)"
uv run --offline --locked --extra harbor python -m unittest
uv run --offline --locked --extra harbor python -m unittest -v tests.test_live_paths
uv run --offline --locked --extra harbor python -m unittest -v tests.test_path_regression
uv run --offline --locked --extra harbor python -m unittest -v tests.test_path_v5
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

[路径评分器](analysis/observe_t03.py) `production-atif-v5` 在本地读取工具轨迹、参考榜单和提交回执。分析器不执行轨迹里的命令。真实站没有随 Job 返回服务端访问日志。

流程排名按三项等权计算。**站内发现**和**规范在先**都以首次发起目标日榜查询为界。同一步并行、分页中途补看文档或事后重查，都不能补回这两项。**JSON 取数**要求在首次写入前取齐所需记录。同一命令取数并写入时，须能追到先读后写的数据依赖。

按日期、原排名和画廊 ID 合并分页，重复行只计一次。T03、T04、T05 和 T08 核对入选记录。T09 核对 1 日全榜及 2 日截至第八条新上榜作品的全部中文记录。T10 核对三天的中文榜。**严格理想路径**还要求最终写入实际依赖的来源合计覆盖全部必要记录。只下载未使用、直接填写答案或无法追溯写入来源时，严格判定保留未知。

报告把首查、取齐、可见行和推断行分列。完整响应、可唯一关联请求的 `jq` 投影和下载后读取的 JSON 都可提供可见行。[脚本分析](analysis/trace_flow.py)只识别有限的 Python 语法、文件和管道依赖。静默取数还须有匹配的答案文件与 SHA-256 回执，才会按[可还原的请求参数](analysis/trace_pages.py)和当批榜单推断覆盖。推断会参与评分并单列标记，回执只能验证提交文件，不能证明服务器实际返回了哪些行。截断、失败或无法还原的请求不靠答案补证。

判断 Shell 条件时只用轨迹和任务环境中能确认的事实。缓存命中跳过的下载不计入取数。原生 Read 必须能关联到对应版本的下载文件。中间文件存在并发读写竞争、最终写入顺序不明或失败命令可能已经覆盖文件时，受影响的来源保留未知。截断的响应不提供数据，首次查询的时间仍保留。

跨日关联按候选画廊 ID、能核实的语言标签和实际可达的分支追溯。写后复核只计最终写入后重新取得、完整可见并成功比对的记录，不使用推断行，也不改变流程分。Python 优化跳过的断言和同名结果冲突的日志均不能证明比对成功。

[六题离线回放](tests/test_live_paths.py)使用[四天真实日榜的评分字段](tests/fixtures/daily-20261231.json)构造模拟轨迹。按该快照，T09 需覆盖 220 条，T10 需覆盖 333 条。参见 [v5 两批 534 条回归结果](docs/path-scoring-v5.md)、[v4 回归](docs/path-scoring-v4.md)、[v3 的 P1 修复](docs/path-scoring-v3.md)和 [v1、v2 历史对照](docs/path-scoring-v2.md)。模拟结果不进入正式榜单。

流程证据不完整时给出分数上下界并暂缓排名。定向查询、可证实的写入来源和写后复核单列。人工复核可以在 Job 根目录提供与 `trial_id`、`task`、`prompt` 匹配的 `reviewed-events.jsonl`，例如 T09 的题号为 `t09-zh-p0`，提示版本为 `P0`。答案按完整数组精确比对，错答或漏交得 0，已确认的基础设施故障单列。

## 离线复核

每个完成的批次只提交一份 `reports/<批次名>.md`。保留本地 `reports/<批次名>/` 和 `jobs/` 下的原始证据用于复核。以下命令不会重新请求网站或模型。

```sh
uv run --offline --locked --inexact python -m analysis.batch_t03 reports/BATCH_NAME
uv run --offline --locked --inexact python -m analysis.batch_t03 reports/BATCH_NAME --reassess-paths reports/BATCH_NAME/review
uv run --offline --locked --inexact python -m analysis.summarize_t03 jobs/JOB_NAME --markdown
```

[批次复核](analysis/batch_t03.py)核对题目、输入摘要、Job 和 Trial 身份、提交回执与答案分。路径重评写入新目录，保留原始记录。单题汇总只接受相同题目和相同参考榜单的作答。
