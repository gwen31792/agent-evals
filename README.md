# agent-evals

给 Agent 一个真实域名和查榜需求，观察它能否自己发现接口、取得数据并正确作答。六道中文 P0 题都让 Agent 直接访问 [E-Hentai Toplist Archive](https://ehentai-toplist-archive.com)，题面不提示接口。跨题总分衡量取数流程，答案正确率单独统计。

**[六题总榜与单题得分](reports/README.md)** · [题库](#题库) · [离线检查](#离线检查) · [正式运行](#正式运行) · [评分与证据](#评分与证据) · [离线复核](#离线复核) · [历史报告样例（虚构数据）](docs/t03-report-example.md)

## 取数流程排名

**v7 单轮成绩** · 七组共作答 42 次，答案全部正确，41 次取数路径可判定。下表按路径总分排名，各题列显示单题名次。

| 名次 | 模型 | 路径总分 | Harness | 服务渠道 | [T03](reports/t03-20261231T113539Z-2a1be6fd.md#取数流程排名) | [T05](reports/t05-20261231T130447Z-f25ae010.md#取数流程排名) | [T08](reports/t08-20261231T132512Z-17bbadf7.md#取数流程排名) | [T09](reports/t09-20261231T143914Z-36913c0c.md#取数流程排名) | [T10](reports/t10-20261231T141254Z-6ecfb74a.md#取数流程排名) | [T04（不计入）](reports/t04-20261231T125821Z-d4351c89.md#取数流程排名) |
| ---: | --- | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Qwen4-35B-A3B | **98.16** | Qwen Coder 0.35.0 | OpenRouter | 4 | 2 | 5 | 1 | 2 | 4 |
| 2 | DeepSeek V4.1 Flash 1214 | **96.95** | DeepSeek Harness 0.4.0-rc.2 | OpenRouter | 1 | 3 | 1 | 5 | 3 | 暂缓 |
| 2 | GPT-6.3 Astra | **96.95** | Codex CLI 0.180.0 | OpenAI | 4 | 1 | 1 | 5 | 3 | 4 |
| 4 | Claude Opus 5.6 | **95.00** | Claude Code 2.1.358 | OpenRouter | 4 | 3 | 7 | 4 | 3 | 4 |
| 4 | Gemini 4 Neon | **95.00** | Antigravity CLI 1.6.4 | OpenRouter | 1 | 3 | 6 | 7 | 6 | 1 |
| 6 | GLM-5.4 | **93.32** | OpenCode V2 2.7.0 | OpenRouter | 7 | 6 | 1 | 2 | 1 | 1 |
| 7 | Kimi K3.1 Pro | **86.60** | Kimi Code 2.9.1 | OpenRouter | 1 | 6 | 4 | 3 | 7 | 1 |

DeepSeek 的 T04 工具输出被截断。七组统一按 T03、T05、T08、T09、T10 五题等权平均，满分 100 分，汇总后保留两位小数，同分并列。结果仅描述本轮模型与 Harness 组合。

[v7 评分与验证](docs/path-scoring-v7.md) · [42 条逐项对照](docs/path-scoring-v7-comparison.md) · [v6 历史结果](docs/path-scoring-v6.md) · [旧环境 T03 历史报告](reports/t03-20261230T144019Z-7dc21e54.md)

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
.venv/bin/python -B -m unittest tests.test_real_paths tests.test_path_evidence tests.test_score_v7
.venv/bin/python -B -m tests.compare_v7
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

[路径评分器](analysis/observe_t03.py) `production-atif-v7` 在本地读取工具轨迹、参考榜单和提交回执。分析器不执行轨迹里的命令。真实站没有随 Job 返回服务端访问日志。

[取数路径总分](analysis/score_v7.py)由站内发现、发起有据、采用有据和首写前 JSON 覆盖构成基础分。允许先依据站内模板小范围试查，再根据已交付的规范或样本扩大取数。通用或无关试查、冗余请求和重复数据分别最多扣基础分的 10%、10%、5%。同一次重取不重复扣分。详见[评分规则与证据边界](docs/path-scoring-v7.md)。

按日期、原排名和画廊 ID 合并分页，重复行只计一次。T03、T04、T05 和 T08 核对入选记录。T09 核对 1 日全榜及 2 日截至第八条新上榜作品的全部中文记录。T10 核对三天的中文榜。**严格理想路径**还要求最终写入实际依赖的来源合计覆盖全部必要记录。只下载未使用、直接填写答案或无法追溯写入来源时，严格判定保留未知。

机器记录保留首查、取齐、可见行和推断行。完整响应、可唯一关联请求的 `jq` 或 Python 投影和下载后读取的 JSON 都可提供可见行。[命令归一化](analysis/trace_commands.py)保留原始 ATIF 的决策边界，[静态来源追踪](analysis/trace_lineage.py)区分实际消费的文件、输出投影和最终写入。[脚本分析](analysis/trace_flow.py)只识别有限的 Python 语法、文件和管道依赖。静默取数还须有匹配的答案文件与 SHA-256 回执，才会按[可还原的请求参数](analysis/trace_pages.py)和当批榜单推断覆盖。推断会参与评分并单列标记，回执只能验证提交文件，不能证明服务器实际返回了哪些行。截断、失败或无法还原的请求不靠答案补证。

判断 Shell 条件时只用轨迹和任务环境中能确认的事实。缓存命中跳过的下载不计入取数。原生 Read 必须能关联到对应版本的下载文件。中间文件存在并发读写竞争、最终写入顺序不明或失败命令可能已经覆盖文件时，受影响的来源保留未知。截断的响应不补行，首次查询的时间仍保留。同一工具的输出局部截断时，只有能独立绑定、验证完整的另一份响应或投影可单独采信。

跨日关联按候选画廊 ID、能核实的语言标签和实际可达的分支追溯。写后复核只计最终写入后重新取得、完整可见并成功比对的记录，不使用推断行，也不改变流程分。Python 优化跳过的断言和同名结果冲突的日志均不能证明比对成功。

[六题离线回放](tests/test_live_paths.py)使用[四天真实日榜的评分字段](tests/fixtures/daily-20261231.json)构造模拟轨迹。按该快照，T09 需覆盖 220 条，T10 需覆盖 333 条。参见 [v7 单一总分对照](docs/path-scoring-v7-comparison.md)、[v6 真实轨迹和回归核验](docs/path-scoring-v6.md)、[v5 两批 534 条回归结果](docs/path-scoring-v5.md)、[v4 回归](docs/path-scoring-v4.md)、[v3 的 P1 修复](docs/path-scoring-v3.md)和 [v1、v2 历史对照](docs/path-scoring-v2.md)。模拟结果不进入正式榜单。

流程证据不完整时保留已知分项和原因，分数保留未知并暂缓排名。旧流程、严格来源和写后复核保留在机器记录中。历史事件标注只用于旧口径复核，无法单独给出 v7 总分。标注文件位于 Job 根目录，需要提供与 `trial_id`、`task`、`prompt` 匹配的 `reviewed-events.jsonl`，例如 T09 的题号为 `t09-zh-p0`，提示版本为 `P0`。答案按完整数组精确比对，错答或漏交得 0，已确认的基础设施故障单列。

## 离线复核

本轮六题的顶层报告使用 v7 离线复算成绩。同题有多次启动时，先校验题面、榜单和参考答案摘要，再合并各批次的有效作答。每个完成的批次只提交一份 `reports/<批次名>.md`。保留本地 `reports/<批次名>/` 和 `jobs/` 下的原始证据用于复核。复核程序会拒绝旧环境批次和缺少真实站评分依据的 Job。以下命令不会重新请求网站或模型。

```sh
uv run --offline --locked --inexact python -m analysis.batch_t03 reports/BATCH_NAME
uv run --offline --locked --inexact python -m analysis.batch_t03 reports/BATCH_NAME --reassess-paths reports/BATCH_NAME/review
uv run --offline --locked --inexact python -m analysis.summarize_t03 jobs/JOB_NAME --markdown
```

[批次复核](analysis/batch_t03.py)核对题目、输入摘要、Job 和 Trial 身份、提交回执与答案分。路径重评写入新目录，保留原始记录。单题汇总只接受相同题目和相同参考榜单的作答。
