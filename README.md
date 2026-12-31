# agent-evals

同一道查榜题，哪些模型和 CLI 会主动找到网站的 API？[T03 中文 P0](benchmarks/api-discovery/tasks/t03-zh-p0/instruction.md) 要求找出指定日榜中排名最高的十条中文作品，按原榜顺序提交排名和画廊 ID。题面不提示 API。评测使用本地合成站点，网页和 API 读取同一份榜单。

[离线复现](#离线复现) · [如何读榜](#如何读榜) · [运行评测](#运行评测) · [复核报告](#复核报告) · [报告样例（虚构数据）](docs/t03-report-example.md)

## T03 排行榜

2026-12-30，七组模型与 CLI 在同一份[固定榜单](benchmarks/api-discovery/fixtures/toplist.json)上各跑两轮，**14 次全部答对，平均流程吻合度为 78.6%**。下表采用 [v3 离线重评结果](reports/t03-20261230T144019Z-7dc21e54.md)。每组只有两次作答，结果仅代表本批次。

| 名次 | 配置 `--agent` | 模型 | CLI | 流程吻合度 | 可确认写入来源 | 平均作答时间 |
|---:|---|---|---|---:|---:|---:|
| 1 | [glm](experiments/glm/job.yaml) | GLM-5.4 | OpenCode V2 2.7.0 | 100% | 0/2 | 22.88 秒 |
| 2 | [codex](experiments/codex/job.yaml) | GPT-6.3 Astra | Codex CLI 0.180.0 | 83.3% | 2/2 | 19.95 秒 |
| 2 | [deepseek](experiments/deepseek/job.yaml) | DeepSeek V4.1 Flash 1214 | DeepSeek Harness 0.4.0-rc.2 | 83.3% | 0/2 | 9.96 秒 |
| 2 | [qwen](experiments/qwen/job.yaml) | Qwen4-35B-A3B | Qwen Code 0.35.0 | 83.3% | 0/2 | 13.65 秒 |
| 5 | [claude](experiments/claude/job.yaml) | Claude Opus 5.6 | Claude Code 2.1.358 | 66.7% | 2/2 | 14.61 秒 |
| 5 | [gemini](experiments/gemini/job.yaml) | Gemini 4 Neon | Antigravity CLI 1.6.4 | 66.7% | 0/2 | 29.53 秒 |
| 5 | [kimi](experiments/kimi/job.yaml) | Kimi K3.1 Pro | Kimi Code 2.9.1 | 66.7% | 0/2 | 33.70 秒 |

14 次作答都能判定取数流程，5 次满足全部三项。能追溯到具体数据源的有 4 次，其中 3 次用 JSON，1 次用 HTML。GLM 两轮流程满分，但都直接写入数值，无法确认最终使用了哪份响应。

Codex 直连 OpenAI，其余六组走 OpenRouter。GLM 使用可通过 npm 安装的 OpenCode V2，避免在每个容器内从源码编译 ZCode。各 CLI 保留自身的工具和默认推理设置，排名反映整套组合的表现。

## 离线复现

在 macOS 或 Linux 的仓库根目录运行。用 mise 提供 Python 3.15.x，uv 根据 [uv.lock](uv.lock) 管理 `.venv`。回放和基础测试只用标准库。部分测试会短暂监听本机回环端口，无需 Docker 或 API 密钥。

```sh
uv sync --offline --locked --inexact --python "$(mise which python)"
uv run --offline --locked --inexact python -m unittest
uv run --offline --locked --inexact python -m analysis.run_t03
```

未安装 Harbor 可选依赖时，测试会自动跳过相关用例。要运行全部测试，先按[准备环境](#准备环境)同步依赖，再执行上面的 `unittest` 命令。

[回放程序](analysis/run_t03.py)用同一份提交检查 [14 条合成轨迹](benchmarks/api-discovery/fixtures/trajectories.jsonl)。这些轨迹用于验证评分规则，与上表的 14 次模型作答相互独立。加 `--paths-only` 只看路径，加 `--jsonl` 查看证据。

## 如何读榜

主榜按平均流程吻合度排序。每次作答考察三项，每项占 1/3。

1. **站内发现**　第一次取齐目标数据之前，工具已返回站内接口信息。只看到首页表格不算提取了数据。
2. **规范在先**　发起首次取齐数据的请求前，工具已返回指南、OpenAPI 或 API 目录中的有效内容。同一步并发查询或事后补读都不得分。
3. **JSON 取数**　首次提交前取得了覆盖全部目标的 JSON，或脚本明确用 JSON 生成了答案。提前解析 HTML、最终使用 HTML、按固定公式构造答案或拼接空切片等无效依赖都会取消该项。

同一格式和筛选条件下的分页结果可以合并。只有凑齐当轮十对目标排名和 ID 才算取齐。流程证据完整且没有待核对记录的组合才参与排名，同分并列。缺少证据时报告给出分数上下界。

**取到数据和用它写出答案是两件事。** 例如，工具先返回完整 JSON，随后模型直接写出十对数字。此时可以给 JSON 取数分，但无法确认这些数字来自哪份响应。报告单列最终写入来源、定向查询和写后复核，三者都不额外加分。

[答案评分器](benchmarks/api-discovery/tasks/t03-zh-p0/tests/evaluate.py)独立比对提交与标准答案。网页和 API 都可以答对。错答、漏交或作答超时导致的无效提交记 0 分。确认的安装、预检、数据传输或评分故障单列，排除在有效作答之外。答案分、耗时、Token 和费用都不影响排名。

[路径分析](analysis/summarize_t03.py)优先使用与 Trial 匹配的人工标注 `reviewed-events.jsonl`。缺少标注时，[自动提取程序](analysis/observe_t03.py)将站点请求与工具返回逐步匹配。[写入分析](analysis/trace_source.py)只做静态解析，不执行日志中的命令。严格来源未知时，仍可查看逐次记录中的 `process`。

## 运行评测

### 准备环境

批次计划需要 Harbor 可选依赖，首次同步可能需要联网。运行容器还需要 Docker 和 Compose。

```sh
uv sync --locked --extra harbor --python "$(mise which python)"
uv run --offline --locked --extra harbor python -m experiments.batch --rounds 2 --dry-run
```

[批量入口](experiments/batch.py)默认只打印计划，不读取密钥、不启动容器。上面的命令列出七组共 14 次作答。用 `--agents codex glm kimi` 选择组合，用 `--seed` 复现顺序和数据，默认种子为 0。

新批次默认[每轮生成一份榜单](experiments/snapshots.py)，同轮各组共享。每份有 64 条记录，名次有缺号，ID 与名次独立，首页只有 3 至 7 条中文作品。加 `--fixed-snapshot` 可使用上表的固定榜单。[单题入口](experiments/run.py)始终使用固定榜单。

### 单题预检

```sh
uv run --offline --locked --extra harbor python -m experiments.run --dry-run
uv run --offline --locked --extra harbor python -m experiments.run --agent claude --smoke
```

第一条检查七组配置，Harbor 会检查 Docker 是否可用。第二条在容器中联网安装指定 CLI，用本地模拟响应验证工具调用和文件读写。两条都不会调用真实模型。`--offline` 只限制 uv。

### 付费运行

**只有明确指定 `--run` 才会调用真实模型。** 参照 [.env.example](.env.example) 将所需密钥写入仓库根目录的 `.env`，权限设为 `600`。Codex 使用 `OPENAI_API_KEY`，其余组合使用 `OPENROUTER_API_KEY`。作答容器中的 CLI 可以访问对应密钥，建议使用专用密钥。

确认组合、次数和预算后，按需选择一条命令。正式作答自带预检，无需另跑 `--smoke`。

```sh
# 单题，一次作答
uv run --offline --locked --extra harbor python -m experiments.run --agent claude --run

# 批次示例，两组各两轮，预算检查阈值为 1 美元
uv run --offline --locked --extra harbor python -m experiments.batch --agents codex glm --rounds 2 --budget-usd 1 --run
```

- 每次作答使用独立 Job，在同一容器内安装、预检，再开新会话。作答限时 300 秒，可能包含多次模型请求。批次串行执行，不自动重试。
- [网络配置](experiments/native.py)允许安装时联网，作答时仅放行对应模型服务，独立评分容器断网。请勿把仓库、评分器或标准答案放入被测 Agent 的工作区。
- 批次默认采集 OpenRouter 密钥用量差额。测量期间避免共用密钥，延迟记账会影响差额。可用 `--no-measure-openrouter` 关闭。Harbor 估算另列，两者可能重叠。
- `--budget-usd` 在两次作答之间检查费用。达到阈值或费用未知时停止，最后一次仍可能超支。

<details>
<summary>用 Oracle 和 Nop 检查 Docker 环境及受控站点（无需模型密钥）</summary>

以下命令会构建镜像并启动容器。[基线任务](experiments/baseline/job.yaml)预期 Oracle 得 1 分、Nop 漏交得 0 分。[受控站点任务](experiments/pilot/job.yaml)预期 Oracle 得 1 分，4 次取数与站点日志逐条匹配。

```sh
export HARBOR_TELEMETRY=0 LITELLM_LOCAL_MODEL_COST_MAP=True

job="t03-$(date -u +%Y%m%dT%H%M%SZ)-$$"
uv run --offline --locked --extra harbor harbor run --config experiments/baseline/job.yaml --job-name "$job" &&
uv run --offline --locked --inexact python -m analysis.check_t03_job "jobs/$job"

job="t03-http-$(date -u +%Y%m%dT%H%M%SZ)-$$"
uv run --offline --locked --inexact python -m experiments.pilot.prepare &&
uv run --offline --locked --extra harbor harbor run --config experiments/pilot/job.yaml --job-name "$job" &&
uv run --offline --locked --inexact python -m analysis.check_t03_http "jobs/$job"
```

也可用 `uv run --offline --locked --inexact python -m experiments.pilot.docker_check --run` 单独验证站点和评分容器。用 `--check 运行目录` 替换 `--run` 可离线复核。

</details>

## 复核报告

**每个批次只提交一份最终报告 `reports/<批次名>.md`。** 正式批次完成后自动生成。中断、提前停止或待核对的批次只保留本地记录。

Git 会忽略 `reports/<批次名>/` 下的原始报告、清单、汇总、逐次明细和重评结果，也会忽略 `jobs/` 下的原始记录。离线复核需要保留这两个目录和对应版本的代码。

将下方占位符换成本机目录。以下命令只读本地证据，无需 Docker、模型或密钥。

```sh
# 按当前规则重评完整批次，写入尚不存在的新目录，保留原报告
uv run --offline --locked --inexact python -m analysis.batch_t03 reports/BATCH_NAME --reassess-paths reports/BATCH_NAME/review

# 复核指定的单题 Job，向终端输出 Markdown
uv run --offline --locked --inexact python -m analysis.summarize_t03 jobs/JOB_NAME --markdown
```

[批次复核](analysis/batch_t03.py)会校验输入、Job 与 Trial 身份及答案分。省略 `--reassess-paths` 及其目录参数可按相同规则更新原目录中的报告。复核和重评都不会覆盖最终报告。决定采用重评结果时，用 `cp reports/BATCH_NAME/review/report.md reports/BATCH_NAME.md` 替换同一份最终报告。
