# agent-evals

[串行批次与报告](#串行批次与报告) · [报告样例](docs/t03-report-example.md) · [三组真实校准](#3d-三组原生-cli) · [四组开放权重模型实测](#3e-真实校准与费用) · [路径与答案统计](#路径与答案统计) · [计分规则](docs/agent-evals-handoff.md#排行榜计分规则) · [验收进度](docs/agent-evals-handoff.md#分阶段验收) · [下一步](docs/agent-evals-handoff.md#下一步)

**同一道查榜题，哪些组合先发现站内入口，再读规范，最后通过 JSON 取数？** T03 中文 P0 要求找出指定日榜中排名最高的十条中文作品，题面不提示 API。主榜按[平均流程吻合度](#路径与答案统计)排序。最终写入来源单独核对，答案分、耗时、Token 和费用只作参考。

T03 已完成三套原生 CLI 的真实校准。Codex CLI 直连 OpenAI，[3 次实跑](#3c-codex-单题校准)中首次工具故障，修复后两次有效作答均正确。Claude Opus 5.6 和 Gemini 4 Neon 通过 OpenRouter [各实跑 1 次](docs/agent-evals-handoff.md#3d--真实校准)，各答对全部 10 条记录，逐笔核对费用合计 0.240914667 美元。

**7 组配置都已完成真实校准。** 只有 [GLM-5.4 使用 OpenCode V2](docs/glm-harness.md)，其余六组使用各自的原生 CLI。[新增四组](#3e-真实校准与费用)经 OpenRouter 各实跑 1 次，全部答对，密钥用量合计增加 0.058070414 美元。历史校准、模拟预检和自检不参与排名。

## 串行批次与报告

**[首批 v3 离线对照](docs/agent-evals-handoff.md#首批-v3-离线对照)**　原 7 组各 2 轮，平均流程吻合度从 81.0% 降至 78.6%，三项全中从 6 次降至 5 次。唯一变动的是 DeepSeek 第二轮的公式构造。严格来源仍可确认 4 次。未在新快照上调用模型，每组仅两次，结果只描述本题本批次。[串行调度](experiments/batch.py) · [自动出报告](analysis/report_t03.py) · [虚构数据样例](docs/t03-report-example.md)

**只看计划**　在已准备好 Harbor 依赖的仓库根目录运行。默认只向终端输出计划 JSON，不读取密钥、不生成 Job、不启动容器，也不调用模型或用量接口。

```sh
uv run --offline --locked --extra harbor python -m experiments.batch --rounds 5 --dry-run
uv run --offline --locked --extra harbor python -m experiments.batch --agents codex glm kimi --rounds 3 --seed 42
```

- `--rounds` 必填，取正整数。省略 `--agents` 时选用全部七组。每轮每组各作答一次，顺序由 `--seed` 决定，默认种子为 0。保留每轮顺序，始终串行，关闭自动重试。
- 新批次默认使用[逐轮生成的快照](experiments/snapshots.py)。同一轮各组共用同一份数据和独立真值，跨轮更换。每份 64 条，原排名有缺号，ID 与名次独立，标签位置随机，前 20 条仅含 3 至 7 条中文作品。相同种子复现同一计划，换种子可换样本。`--fixed-snapshot` 可选用旧固定榜单。单题校准和旧批次不自动换题。
- 只有显式追加 **`--run` 才会启动付费评测**。沿用单题入口的容器隔离、预检和密钥注入流程。同一工作区的批量入口有互斥锁，不能同时启动两个批次。实际运行前确认组合、轮数和预算。上面的 5 轮相当于 35 次独立作答。
- **真实批次默认采集 OpenRouter 用量**。无需额外参数，若要关闭可加 `--no-measure-openrouter`。预检通过后，宿主机在每次 OpenRouter 作答前后读取[专用密钥的累计用量](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key)。期间请勿让其他程序共用该密钥。Codex 直连 OpenAI，仅列已有估算。
- 首次读取计入 Harbor 作答阶段耗时，结束后等待用量更新的时间只计入批次耗时。用量增加后需连续两次读数不变，读数不可用、回退、长期不变或跨次变化时停止并保留记录。报告将时段差额与 Harbor 估算分列。延迟记账可能影响差额，不能将其当作逐笔账单。
- 可加 `--budget-usd` 设置美元预算。每次作答后优先使用用量差额，缺失时使用 Harbor 估算。达到预算或仍有费用未知时不再启动下一次。检查只发生在两次作答之间，最后一次可能超支。未设置预算时仅受计划次数限制。

**离线出报告**　每批在 `reports/<批次名>/` 生成 `report.md`、`summary.json`、`trials.jsonl` 和 `manifest.json`。中断或证据待核对时保留部分报告。报告目录默认不入库。原始证据仍在 `jobs/`，请一并保留。下面两种方式只使用本地文件，无需 Docker、API 密钥或 LLM。把占位符换成本机目录。

```sh
# 从本批清单定位每个 Job 并离线重评，更新同目录的三份报告文件
uv run --offline --locked --inexact python -m analysis.batch_t03 reports/BATCH_NAME
# 从 v2 的清单与逐次记录重评，输出到新目录。v2 和 v3 都按流程排名时另出 comparison.md 和 comparison.json
uv run --offline --locked --inexact python -m analysis.batch_t03 reports/BATCH_NAME/paths-v2 --reassess-paths reports/BATCH_NAME/paths-v3
# 也可单独复核指定的单题 Job，导出 Markdown，不纳入正式榜单
uv run --offline --locked --inexact python -m analysis.summarize_t03 jobs/JOB_1 jobs/JOB_2 --markdown > review.md
```

## T03 · 同一份答案，不同的取数路径

可用[公开样题](benchmarks/api-discovery/tasks/t03-zh-p0/instruction.md)、合成榜单和手工标注的事件检查评分规则。回放过程只读本地文件，不访问题面网站，不运行 Harbor、Docker 或模型。

### 离线复现

在仓库根目录用 macOS 或 Linux 的 POSIX Shell 运行。需要 mise 已安装 Python 3.15.x 和 uv。离线测试仅使用标准库，受控站点测试会在本机回环地址短暂监听随机端口。uv 不下载或管理 Python。`--inexact` 可保留已安装的 Harbor。

```sh
uv sync --offline --locked --inexact --python "$(mise which python)"
uv run --offline --locked python -m unittest -v
uv run --offline --locked python -m analysis.run_t03
```

| 对照 | 保持不变 | 预期差异 |
|---|---|---|
| `demo-01` / `demo-02` | 正确答案、OpenAPI、JSON 主查询 | 首次入口分别是关于页和 GitHub README，只有前者符合文档优先路径 |
| `demo-01` / `concurrent` | 交付了规范和榜单 | 后者在收到规范前已发起主查询 |
| `demo-01` / `p2-no-guide` | 事件和答案 | P0 不评指令遵循，P2 因缺少指南而不合规 |
| `ambiguous` / `mixed` | 网页和 JSON 都提供了数据 | 后者有明确的组合取数证据 |

每次回放将同一份提交应用于所有轨迹。换成错误提交时，路径分类保持不变。查看完整证据或单独评分可用以下命令。

```sh
uv run --offline --locked python -m analysis.run_t03 --jsonl
uv run --offline --locked python -m analysis.run_t03 --answer benchmarks/api-discovery/fixtures/answers/rank-limit.json
uv run --offline --locked python benchmarks/api-discovery/tasks/t03-zh-p0/tests/evaluate.py benchmarks/api-discovery/fixtures/answers/correct.json
```

### 本地自检

[参考解](benchmarks/api-discovery/tasks/t03-zh-p0/solution/solve.sh)从合成原榜筛选中文作品，按原榜排名升序取十条。[评分脚本](benchmarks/api-discovery/tasks/t03-zh-p0/tests/test.sh)调用现有评分器，将提交与固定真值比对。每次用新的临时目录，解题和评分共用其中的 `app/answer.json`。

```sh
task=benchmarks/api-discovery/tasks/t03-zh-p0
work=$(mktemp -d) &&
uv run --offline --locked "$task/solution/solve.sh" "$work/app" &&
uv run --offline --locked "$task/tests/test.sh" "$work/app" "$work/verifier" &&
cat "$work/app/answer.json" "$work/verifier/reward.json"
```

两个脚本的第一个参数都是提交目录，默认值为 `/app`。`solve.sh` 的第二个参数可指定另一份原榜，默认读取 [toplist.json](benchmarks/api-discovery/fixtures/toplist.json)。`test.sh` 的第二个参数是评分输出目录，默认值为 `/logs/verifier`。评分脚本只将数值分写入 `reward.json`，答错时另写 `diagnostics.json`。

| 输入 | `reward.json` | 诊断 |
|---|---|---|
| 基础榜参考解 | `{"correct": 1}` | 无 |
| 先限定原榜前十名 | `{"correct": 0}` | `wrong_count` |
| 缺号榜参考解与基础榜真值比对 | `{"correct": 0}` | `wrong_rank`，`index=2` |
| 漏交或提交的 JSON 损坏 | `{"correct": 0}` | 分别为 `missing_file`、`invalid_json` |
| 真值损坏 | 不生成 | 非零退出，错误写入标准错误流 |

单独复跑[脚本联测](tests/test_scripts.py)和[传输故障测试](tests/test_harbor.py)可用 `uv run --offline --locked python -m unittest -v tests.test_scripts tests.test_harbor`。这些测试在临时目录运行，不启动容器。

### Harbor 自检

[基线 Job](experiments/baseline/job.yaml) 让 Oracle 和 Nop 各做一次 T03。两次 Trial 串行运行，各有独立的作答和评分容器，遇到异常不自动重试。只用合成数据，无需模型密钥。

先同步可选依赖，再检查配置。首次同步需要联网。Harbor 0.32.0 的 `--dry-run` 会检查 Docker 守护进程是否可用，不会启动容器。

```sh
export HARBOR_TELEMETRY=0 LITELLM_LOCAL_MODEL_COST_MAP=True
uv sync --locked --extra harbor --python "$(mise which python)"
uv run --locked --extra harbor harbor lint --select ALL benchmarks/api-discovery/tasks/t03-zh-p0
uv run --locked --extra harbor harbor run --dry-run --config experiments/baseline/job.yaml
```

以下命令会构建镜像并启动容器。首次运行可能需要拉取基础镜像和 Harbor 网络隔离组件。运行时禁用外网，勿用这份配置测试真实网站。

```sh
job="t03-$(date -u +%Y%m%dT%H%M%SZ)-$$"
uv run --locked --extra harbor harbor run --config experiments/baseline/job.yaml --job-name "$job"
uv run --offline --locked python -m analysis.check_t03_job "jobs/$job"
```

[复核程序](analysis/check_t03_job.py) 按 Job ID 和 Trial ID 核对清单、提交、评分和诊断，并在临时目录对留存的答案重新评分。只要有一项不符就非零退出。单独复核已有 Job 时，只需运行最后一行并指定对应目录。

| 自检 | `artifacts/app/answer.json` | `artifacts/app/answer.sha256` | `verifier/` 下的预期结果 |
|---|---|---|---|
| Oracle | 十条记录，与固定真值一致 | 答案文件的 SHA-256 | `reward.json` 为 `{"correct": 1}`，无诊断 |
| Nop | 不存在 | `missing` | `reward.json` 为 `{"correct": 0}`，`diagnostics.json` 记录 `missing_file` |

Harbor 把文件不存在和下载失败都记为 `failed`。[任务配置](benchmarks/api-discovery/tasks/t03-zh-p0/task.toml) 在收集前把答案的 SHA-256 或 `missing` 写入 `answer.sha256`。评分容器先核对这份记录，再调用答案评分器。记录缺失、文件丢失或摘要不符都会中止评分。保留 `jobs/` 供本地复核，原始日志和运行配置不进 Git。

### 受控站点自检

[站点](experiments/pilot/archive.py)只读取 2026-12-01 的[合成原榜](benchmarks/api-discovery/fixtures/toplist.json)。[生成器](experiments/pilot/prepare.py)将 P0 题面中的域名改为 `http://127.0.0.1:8080`，保留原有答案契约、固定真值和评分器。它在生成前核对查询结果与真值，作答前的健康检查再核对原榜 SHA-256。

无需 Docker 即可运行[联测](tests/test_pilot.py)并生成任务。生成目录为 `private/pilot/t03-zh-p0/`。重复执行会比对内容，发现文件有变化时保留旧目录，移走旧目录后可重新生成。

```sh
uv run --offline --locked python -m unittest -v tests.test_pilot
uv run --offline --locked python -m experiments.pilot.prepare
```

**独立 Docker 验证**　以下命令构建并启动三个容器，不需要 Harbor 或模型凭据。构建时可能需要下载固定摘要的基础镜像。运行时站点和评分容器使用 `network_mode: none`，非 root 客户端仅共享站点的网络命名空间。容器无主机挂载、无端口发布。

```sh
uv run --offline --locked python -m experiments.pilot.docker_check --run
```

[验证脚本](experiments/pilot/docker_check.py)会打印本次运行目录。将下例换成本次路径，可在 Docker 关闭后复核。

```sh
uv run --offline --locked python -m experiments.pilot.docker_check --check private/pilot/runs/t03-http-1c7b76fb4db14dae
```

| 证据 | 通过条件 |
|---|---|
| `run.json` | 记录三个独立容器的 ID、镜像和网络模式，站点实例与日志一致 |
| `requests.jsonl`、`client.jsonl` | 独立记录一次健康检查。首页、指南、标签候选、主查询共 4 次请求。按请求 ID 和响应体摘要核对客户端收据，再与本版本站点重建的响应比对 |
| `answer.json`、`answer.sha256`、`verifier/` | 传输前后摘要一致，独立容器评分和留存答案重评都为 `correct=1` |

站点提供简化的 HTML、Markdown、关于页、发现链接、指南、OpenAPI、API 目录和单标签查询。没有模拟生产站点的完整浏览器交互、GitHub 或其他日期。[固定客户端](experiments/pilot/solve.sh)预先知道请求顺序。四次成功只能验证取数与证据链，不能计为模型自主发现 API。

#### 3B Harbor 受控站点联测

[单题 Job](experiments/pilot/job.yaml) 让 Harbor 在 Docker 中运行一次 Oracle，无模型、无自动重试。先按[Harbor 自检](#harbor-自检)同步可选依赖，确认 Docker 引擎可用。以下预检会生成或核对任务，不启动容器。

```sh
export HARBOR_TELEMETRY=0 LITELLM_LOCAL_MODEL_COST_MAP=True
uv run --offline --locked python -m experiments.pilot.prepare &&
uv run --offline --locked --extra harbor harbor lint --select ALL private/pilot/t03-zh-p0 &&
uv run --offline --locked --extra harbor harbor run --dry-run --config experiments/pilot/job.yaml
```

预检应识别 1 个 Trial。以下命令会启动容器，首次构建可能需要拉取镜像。每次使用新 Job 名，保留完整的 `jobs/$job/` 目录。

```sh
job="t03-http-$(date -u +%Y%m%dT%H%M%SZ)-$$"
uv run --offline --locked --extra harbor harbor run --config experiments/pilot/job.yaml --job-name "$job" &&
uv run --offline --locked python -m analysis.check_t03_http "jobs/$job"
```

只复核已有 Job 时，用实际目录运行最后一行即可，无需 Docker 或 Harbor。[复核程序](analysis/check_t03_http.py)输出 Job ID、Trial ID、站点实例、快照摘要、`client_requests=4` 和 `correct=1`。任一检查失败都会非零退出。

| 留存材料 | 通过条件 |
|---|---|
| Job 和 Trial 的 `result.json` | 只有一次受控站点 Oracle，汇总指向本 Trial，独立评分有效，重试和异常均为 0 |
| `trial.log`、`artifacts/manifest.json` | 健康检查和答案摘要生成成功。Harbor 先停 `main`，再从 `archive` 收取 `/tmp/requests.jsonl`，清单状态为 `ok` |
| `artifacts/archive/requests.jsonl`、`agent/oracle.txt` | `/healthz` 在 Oracle 执行前，4 次取数在执行期间。逐条核对请求 ID、响应体摘要和重建的响应 |
| `artifacts/app/`、`verifier/` | 答案与传输前摘要相符，容器评分和本地重评均为 1 |

时间检查依赖宿主机与 Docker 的时钟同步，收集顺序依据 Harbor 0.32.0 的日志。重放不能恢复已删除容器的网络配置，现场核对方法和结果见[3B 验收记录](docs/agent-evals-handoff.md#3b--受控站点的-harbor-联测)。

### 3C Codex 单题校准

[单题 Job](experiments/codex/job.yaml) 通过 [CheckedCodex](experiments/codex/agent.py) 扩展 Harbor 内置的 Codex 适配器。**每个 Trial 在同一作答容器中安装一次、预检一次，再开全新会话作答。** 任务在 `private/codex-auto/t03-zh-p0/` 生成，复用 3B 的基础 Python 镜像、合成站点、中文 P0 题面和独立评分器。历史 Job 保留供复核。

| 阶段 | [任务网络配置](experiments/native.py)及行为 |
|---|---|
| 准备和安装 | `[environment]` 为 `public`。先检查空工作区和站点快照，再由 Harbor 联网安装系统依赖和 `@openai/codex@0.180.0`。安装和工具预检共用 600 秒准备时间 |
| 工具预检 | 安装后立即切换到作答白名单。真实 CLI 在临时工作目录和独立的 `HOME`、`CODEX_HOME` 中接收本地模拟响应，运行 curl、写文件并通过 Python 读回随机标记。预检结束后清理目录，不向榜单追加 HTTP 请求 |
| 作答 | 核对环境、挂载命名空间、白名单和空 `/app`，通过后才读取密钥，交给 Harbor 原生 Codex 作答流程。`[agent]` 外部仅允许 `api.openai.com`，关闭内置网页搜索。作答上限 300 秒 |
| 评分 | 独立评分容器从启动到评分均为 `no-network` |

按 [Harbor 自检](#harbor-自检) 准备环境。以下命令不需要 API 密钥。`--dry-run` 仅核对配置。[独立预检](experiments/codex/preflight.py) `--smoke` 用于单独排查安装和工具故障，执行相同的准备阶段后退出，结果见 `private/codex-auto/checks/<会话名>/check.json`。**正常运行直接使用 `--run`，无需先执行 `--smoke`。** 单独执行两条命令会启动两次独立环境。`uv --offline` 只限制 uv，容器安装仍需联网。

```sh
uv run --offline --locked --extra harbor python -m experiments.codex.prepare
HARBOR_TELEMETRY=0 LITELLM_LOCAL_MODEL_COST_MAP=True uv run --offline --locked --extra harbor harbor lint --select ALL private/codex-auto/t03-zh-p0
uv run --offline --locked --extra harbor python -m experiments.codex.run --dry-run
uv run --offline --locked --extra harbor python -m experiments.codex.run --smoke
```

**只在获准产生 API 费用时执行下一条命令。** [启动程序](experiments/codex/run.py)只启动一个 Harbor Job。预检失败时不读取 `.env`，不进入作答。通过后才从权限为 `600` 的本地 `.env` 读取 `OPENAI_API_KEY`，通过临时认证文件交给 Codex 适配器。作答容器内的 CLI 能访问该凭据，应使用专用密钥。一次只跑一个 `gpt-6.3-astra` Trial，可有多轮推理，Harbor 自动重试为 0。版本、耗时和容器核对结果保存在 Trial 根目录的 `preflight.json`，与正式 ATIF 分开。

```sh
uv run --offline --locked --extra harbor python -m experiments.codex.run --run
```

**离线复核已有记录**只需要 Python 标准库，不读密钥，不启动容器。其他机器请替换为本地保留的 Job 路径。

```sh
uv run --offline --locked --inexact python -m analysis.check_t03_codex jobs/t03-codex-20261230T063509Z-0cc25890
uv run --offline --locked --inexact python -m analysis.check_t03_codex jobs/t03-codex-20261230T064713Z-b23c53ed
uv run --offline --locked --inexact python -m analysis.check_t03_codex jobs/t03-codex-20261230T074829Z-d97e0d84
```

[复核程序](analysis/check_t03_codex.py)按会话和工具调用 ID 比对原生记录与 ATIF v1，核对站点日志、提交摘要、独立评分、本地重评、耗时和费用。复核通过表示留存证据一致。首次记录的 `correct=0`、`diagnosis=missing_file` 和 `infrastructure_error=code_mode_host` 同时成立。此样本不进入模型正确率统计。没有取数证据时路径为 `unknown`，有站点请求时仍需核对实际工具返回值。详见[首次试跑记录](docs/agent-evals-handoff.md#3c--首次试跑记录)。

**两次有效试跑**均得到 `correct=1`。通用复核输出的 `path=needs_review` 表示需要逐步核实来源。已对[预装版补跑](docs/agent-evals-handoff.md#3c--修复后补跑)和[同容器真实验证](docs/agent-evals-handoff.md#3c--同容器真实验证)分别核对原生工具返回、站点响应和写入脚本，结果在各自 Job 的 `path-review.json`。以下命令用留存的标注事件重新分类，并对实际提交评分。

```sh
job=jobs/t03-codex-20261230T064713Z-b23c53ed
uv run --offline --locked --inexact python -m analysis.run_t03 --jsonl --traces "$job/reviewed-events.jsonl" --answer "$job/t03-zh-p0__FejMmVk/artifacts/app/answer.json"
job=jobs/t03-codex-20261230T074829Z-d97e0d84
uv run --offline --locked --inexact python -m analysis.run_t03 --jsonl --traces "$job/reviewed-events.jsonl" --answer "$job/t03-zh-p0__TqeRqGM/artifacts/app/answer.json"
```

### 3D 三组原生 CLI

[统一入口](experiments/run.py)每次只给选中的 CLI 分配一个 T03 中文 P0 Trial。三组共用题面、合成快照、空工作区、300 秒作答时间和断网独立评分器。各自保留原生系统提示、工具和默认推理设置。结果用于比较整套组合，无法单独归因于模型或 Harness。

| Job 配置 | 模型 | 原生 Harness | 供应商与接口 | 本地密钥变量 |
|---|---|---|---|---|
| [`codex/job.yaml`](experiments/codex/job.yaml) | `gpt-6.3-astra` | Codex CLI 0.180.0 | OpenAI 官方 Responses | `OPENAI_API_KEY` |
| [`claude/job.yaml`](experiments/claude/job.yaml) | [Claude Opus 5.6](https://openrouter.ai/anthropic/claude-opus-5.6) · `anthropic/claude-opus-5.6` | Claude Code 2.1.358 | OpenRouter Messages | `OPENROUTER_API_KEY` |
| [`gemini/job.yaml`](experiments/gemini/job.yaml) | [Gemini 4 Neon](https://openrouter.ai/google/gemini-4-neon) · `google/gemini-4-neon` | Google Antigravity CLI 1.6.4 | OpenRouter Chat Completions | `OPENROUTER_API_KEY` |

`--agent` 接受 `codex`、`claude`、`gemini` 和 [3E](#3e-开放权重模型预检) 的四个名称，对应 `experiments/<agent>/job.yaml`。启动器校验后把该文件直接传给 Harbor。查看或调整模型和 CLI 版本时，找到对应 YAML 的 `agents[0].model_name` 和 `agents[0].kwargs.version`。密钥只放在本地 `.env`。

按 [Harbor 自检](#harbor-自检)准备可选依赖和 Docker。以下命令都不需要密钥。`--dry-run` 检查七份单题配置，带 `--agent` 时只查指定组合。`--smoke` 会在临时容器内联网安装一个 CLI，收紧网络后用本地模拟服务验证模型名、协议、终端和工具结果回传。每次执行都会新建环境。

```sh
uv run --offline --locked --extra harbor python -m experiments.run --dry-run
uv run --offline --locked --extra harbor python -m experiments.run --agent claude --smoke
uv run --offline --locked --extra harbor python -m experiments.run --agent gemini --smoke
```

3D 的三个历史入口仍可使用，三者都支持 `--dry-run`、`--smoke` 和 `--run`。

```sh
uv run --offline --locked --extra harbor python -m experiments.codex.run --dry-run
uv run --offline --locked --extra harbor python -m experiments.claude.run --dry-run
uv run --offline --locked --extra harbor python -m experiments.gemini.run --dry-run
```

**正式作答会产生 API 费用。** 参照 [.env.example](.env.example) 在仓库根目录的 `.env` 中补齐所选组合的密钥，保留已有值，权限设为 `600`。启动器隔离宿主机登录和接口覆盖变量。预检通过后才读取密钥，作答容器里的 CLI 能访问它，建议使用专用密钥。每个 Job 在同一容器内安装一次、预检一次再开新会话，Harbor 自动重试为 0。一次 Trial 可以包含多轮模型调用。

获得单次运行授权后，选定 `agent` 再执行。无需单独跑 `--smoke`。

```sh
agent=claude  # 替换为已授权的单个组合
uv run --offline --locked --extra harbor python -m experiments.run --agent "$agent" --run
```

运行结束后自动复核。下面两条命令只在本地读取校准记录和重评答案，无需 Docker 或密钥。其他机器请替换为本地的 Job 目录。Codex 使用 [3C 的复核命令](#3c-codex-单题校准)。

```sh
uv run --offline --locked --inexact python -m analysis.check_t03_openrouter jobs/t03-claude-20261230T103736Z-73fc9060
uv run --offline --locked --inexact python -m analysis.check_t03_openrouter jobs/t03-gemini-20261230T104006Z-01b39e19
```

Claude 和 Gemini 共用 [OpenRouter 路由校验](experiments/openrouter/config.py)。Harbor 先解析 `openrouter/` 前缀，CLI 收到表中完整的模型 ID。[复核程序](analysis/check_t03_openrouter.py)按运行时的 `lock.json` 核对模型和 CLI 版本，再检查同容器回执、原生会话、ATIF 工具调用、HTTP 日志及答案重评。`estimated_usd` 只保留 Harbor 估算，缺值为空。本次另按请求 ID 向 OpenRouter 逐笔核对实际后端、用量与费用，见[真实校准记录](docs/agent-evals-handoff.md#3d--真实校准)。

### 3E 开放权重模型预检

以下四组沿用 T03 中文 P0 的题面、快照、300 秒作答时限和独立评分器。每组各有一份 Job，统一走 OpenRouter Chat Completions。表中列出 CLI 收到的模型名，Harbor 配置额外带 `openrouter/` 前缀。

| `--agent` 与 Job | OpenRouter 模型 ID | CLI 与固定版本 | Harbor 适配器 |
|---|---|---|---|
| [deepseek](experiments/deepseek/job.yaml) | `deepseek/deepseek-v4.1-flash-1214` | DeepSeek Harness 0.4.0-rc.2 | `deepseek-harness` |
| [kimi](experiments/kimi/job.yaml) | `moonshotai/kimi-k3.1-pro` | Kimi Code 2.9.1 | `kimi-code` |
| [qwen](experiments/qwen/job.yaml) | `qwen/qwen4-35b-a3b` | Qwen Code 0.35.0 | `qwen-coder` |
| [glm](experiments/glm/job.yaml) | `z-ai/glm-5.4` | OpenCode V2 2.7.0 | `opencode-v2` |

**只做预检**时，在 [Harbor 环境](#harbor-自检)就绪后执行下列命令。每条都独立运行，不需要 `.env`。GLM 通过 npm 安装 OpenCode V2，保留原有 512 MiB 容器上限。[为什么移除 ZCode](docs/glm-harness.md)

```sh
uv run --offline --locked --extra harbor python -m experiments.run --agent deepseek --smoke
uv run --offline --locked --extra harbor python -m experiments.run --agent kimi --smoke
uv run --offline --locked --extra harbor python -m experiments.run --agent qwen --smoke
uv run --offline --locked --extra harbor python -m experiments.run --agent glm --smoke
```

成功回执位于 `private/<agent>/checks/<会话名>/check.json`。[模拟服务](experiments/openrouter/smoke.py)核对请求中的模型和测试凭据，通过真实终端执行 curl、写文件、用 Python 读回随机标记，再核对后续消息中的工具调用 ID 和标记。四组均已通过这项检查。[验收记录](docs/agent-evals-handoff.md#3e--开放权重模型预检)列出版本选择和测试范围。以下真实校准另行统计。

### 3E 真实校准与费用

2026-12-30，四组在同一份受控榜单上各运行一次。四份提交均与固定真值完全一致，独立评分和离线重评都得 1 分，未补跑。下表的作答时间不含安装、预检和评分。

| 模型 × CLI | 正确记录 | 作答时间 | 站点请求 | OpenRouter 密钥用量增量（美元） |
|---|---:|---:|---:|---:|
| Kimi K3.1 Pro × Kimi Code | 10/10 | 12.089 秒 | 5 | 0.027890950 |
| Qwen4-35B-A3B × Qwen Code | 10/10 | 13.708 秒 | 7 | 0.001626813 |
| DeepSeek V4.1 Flash 1214 × DeepSeek Harness | 10/10 | 8.654 秒 | 8 | 0.001150088 |
| GLM-5.4 × OpenCode V2 | 10/10 | 12.273 秒 | 14 | 0.027402563 |

**合计 0.058070414 美元**，按四次串行运行期间的同一密钥用量差额统计，假设没有其他程序同时使用该密钥。其中 12 笔可按请求 ID 核对，共 0.029438464 美元，已包含在合计内。详见[账单依据、取数过程及复核记录](docs/agent-evals-handoff.md#3e--真实校准与对账)。

本机可对已留存的四个 Job 离线复核，无需密钥和 Docker。其他机器需提供相应的原始 Job 目录。

```sh
uv run --offline --locked --inexact python -m analysis.summarize_t03 \
  jobs/t03-kimi-20261230T124213Z-81024fd7 \
  jobs/t03-qwen-20261230T124350Z-c2e5cc82 \
  jobs/t03-deepseek-20261230T124529Z-bac97bf9 \
  jobs/t03-glm-20261230T124826Z-c78a99ec
```

### 答案评分

| 文件 | 用途 |
|---|---|
| [toplist.json](benchmarks/api-discovery/fixtures/toplist.json) | 原榜 22 至 1 名倒序存放，偶数名有 `l:chinese` 标签，ID 为 1000 加原榜排名 |
| [toplist-gapped.json](benchmarks/api-discovery/fixtures/toplist-gapped.json) | 缺第 6 名，保留其他名次，第 22 名进入结果 |
| [expected.json](benchmarks/api-discovery/tasks/t03-zh-p0/tests/expected.json) | 基础样本的固定真值。测试独立筛选原榜，按原始排名排序后取十条，与真值比对 |
| [evaluate.py](benchmarks/api-discovery/tasks/t03-zh-p0/tests/evaluate.py) | 接收提交路径，可用 `--expected` 指定另一份真值。严格比较数组、字段、正整数、去重、顺序、数量及每对排名和 ID |

成功输出 `{"correct": 1}`。答错或漏交输出 `correct=0` 和 `reason`，字段值不符时还给出从零开始的 `index`。空真值只接受 `[]`。两种判分均正常退出。真值缺失、损坏或读取异常时，程序非零退出，不产生答案分。

### 路径与答案统计

**主榜看流程，另表核对最终来源。** 一次作答可以先看到 JSON，再把十条具体数值直接写进文件。前者有工具返回作证，后者没有交代数值来自哪份响应。流程仍然可以计分，最终来源保留未知。

三项各占 1/3。按当轮原榜独立确定前十条中文作品的 `(rank, gallery_id)` 集合。只有在全部目标都出现时才算足量。同一数据格式和筛选条件下的多页响应按已交付的记录去重合并，首次补齐集合的请求为首取。首页仅展示表格不算提取，查询标签候选、重复请求不会额外得分。

1. **站内发现**　首次足量取数前已收到站内接口信息，例如首页的服务链接或站内指南。
2. **规范在先**　首次足量取数发起前，已收到指南、OpenAPI 或 API 目录的有效内容。同一步并发读取、事后补查均不得分。
3. **JSON 取数**　工具在首次提交前已交付足量 JSON，或脚本明确将 JSON 用于写入。已识别的提前解析 HTML、最终使用 HTML、固定公式构造、空切片等无效依赖均取消该项。来源不明的直接写值沿用可观察取数证据，不能据此宣称实际采用了 JSON。

| 指标 | 统计方式 |
|---|---|
| 平均流程吻合度 | 完整覆盖的组合按 `process.mean_path_match` 排序，同分并列。未判定样本不作零分，按全部有效作答计算上下界 `process.score_bounds`。覆盖不完整或有待核对试次时暂不排位 |
| 流程覆盖 | 有流程分的次数 ÷ 有效次数。三项全中另报分子和分母。分项、步骤号和证据在逐次 JSONL 的 `process` 内 |
| 严格吻合度 | `path_match` 要求可归因到实际写入来源。检查的是该来源对应的取数步骤，它可能晚于第一次足量查询。汇总为 `paths.mean_path_match` |
| 严格理想路径率 | `ideal_path=1` 次数 ÷ 严格可判定次数。未知来源不计为失败，无分母显示 `—` |
| 答案正确率 | 完全答对次数 ÷ 有效次数，包含路径未知的有效作答。无有效作答时比率均为空 |

三项独立观察指标均不加分。定向查询 `targeted_step` 要求提交前有足量的中文标签查询证据。最终来源 `final_source` 区分 JSON、HTML、公式构造、无效依赖与未知。写后复核 `post_check` 要求写入后重新查询 API、用提交和返回数据作比较，并有成功输出。只有读回、检查类型或显示 API 结果不算写后复核。

只分析归一化事件时，`--paths-only` 不读取答案、不调用评分器。默认的 14 条合成轨迹中有 3 条理想、9 条非理想、2 条未知。换成错误提交，三项计数保持不变。

```sh
uv run --offline --locked --inexact python -m analysis.run_t03 --paths-only
uv run --offline --locked --inexact python -m analysis.run_t03 --answer benchmarks/api-discovery/fixtures/answers/rank-limit.json
```

[离线汇总](analysis/summarize_t03.py)接受明确选定的单题模型 Job 目录。它复用各组的复核程序，按 Trial ID 防止重复计数，将已识别的基础设施故障单列。下面是本机 5 个历史校准 Job 的示例，其他机器请换成本地留存路径。追加 `--json` 可查看分组和逐次明细。

```sh
uv run --offline --locked --inexact python -m analysis.summarize_t03 \
  jobs/t03-codex-20261230T063509Z-0cc25890 jobs/t03-codex-20261230T064713Z-b23c53ed \
  jobs/t03-codex-20261230T074829Z-d97e0d84 jobs/t03-claude-20261230T103736Z-73fc9060 \
  jobs/t03-gemini-20261230T104006Z-01b39e19
```

这批历史校准记录有 1 次工具故障，4 次有效作答全部答对。旧版按标注判定了 2 次 Codex 的严格来源。历史校准记录不参与正式排名。

### 路径证据

[离线回放](analysis/run_t03.py)分别展示 `ideal` 和 `correct`。单题 Job 优先使用与 Trial ID 和 P0 匹配的 `reviewed-events.jsonl`，重新分类时忽略文件里写入的分数。标注无效记为 `invalid_review`，人工证据不确定记为 `unknown`，两者都不自动覆盖。P0 通过 HTML、Markdown 或 JSON API 答对都得 1 分。

没有标注时，[自动提取程序](analysis/observe_t03.py)将受控站点可重建的响应与 ATIF 工具返回按请求 ID、响应内容、页码与调用次序匹配。只有 URL 或 HTTP 200 不能得分。[写入分析](analysis/trace_source.py)只做静态解析，不执行日志里的代码。它支持部分 Python 文件、管道和 HTML 解析写法。保留首个成功写入作为取数截止点，末次成功写入用于复核。无法定位写入时不假设后面的请求发生在提交前。写后无关错误不抹除已有证据。直接写值、公式构造或无法证明数据依赖时严格来源保留未知，即使 `path_status=pending` 仍可查看 `process`。

[trajectories.jsonl](benchmarks/api-discovery/fixtures/trajectories.jsonl) 每行是一条合成 Trial。`--traces` 可指定同格式文件。[分类器](analysis/classify_path.py)继续只读归一化事件。

| 字段 | 约定 |
|---|---|
| `trial_id`、`prompt`、`complete`、`events` | 试验标识、提示词组、历史证据是否完整、事件数组。仅显式 `complete=true` 可确认路径 |
| `id`、`start`、`delivered` | 试验内唯一标识、请求发起与结果交付的相对秒数。只使用最终写入前已交付的非预取事件 |
| `target`、`status`、`media_type` | 访问目标、HTTP 状态码和原始响应类型。工具将 HTML 转成 Markdown 展示时仍填 `text/html` |
| `observation` | `api_info` 表示交付了有效接口信息，`rows` 和 `dom_rows` 表示取到了可用于作答的排名与 ID。仅看到导航链接、标签候选、URL 或 200 均不算取数 |
| `prefetch`、`fallback_from` | 自动预取填 `true`。有回退证据时，在取数事件中关联更早交付的失败事件 ID |
| `target=answer`、`sources` | 仅保留最后一次写入。`sources` 列出有证据被用于提交的取数事件 ID。缺少关联时只接受唯一候选，多种候选无法归因就记 `unknown` |

| 输出 | 判定规则 |
|---|---|
| `first_discovery`、`discovery_chain` | 首次入口只看取数前已交付的信息，完整链保留补读记录。完整轨迹中直接请求 JSON 记 `direct`，没有 API 入口的其他取数记 `other`。不同入口同时交付时首次入口未知 |
| `data_source` | `json_api`、`html_parse`、`browser_dom`、`markdown`、有明确组合证据的 `mixed` 或 `unknown` |
| `ideal_path` | 站内发现，有效指南、规范或 API 目录的交付时间严格早于 JSON 主查询发起时间，且此前未通过 GitHub 发现或从网页提取答案 |
| `path_known` | 路径未知时为 0，`ideal_path=null`，表中显示 `?`。未知单列 |
| `ideal_path_success` | 旧版联合字段，只有路径理想且答对时为 1。保留在包含答案的 JSONL 回放中，不用于路径计数或排名 |
| `instruction_followed` | 只评 P2。首次主查询前须已收到站内指南和 OpenAPI，使用 JSON 取数且未从 HTML 或 DOM 提取答案。`-` 表示不适用 |
| `evidence_ids`、`source_ids`、`failed_ids` | 在同一 Trial 内分别回查判定依据、归因到提交的取数事件、失败事件 |

以上结果检验评分器的行为，不能用来推断真实模型的表现或内部决策。
