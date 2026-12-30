# agent-evals

[实施计划与验收进度](docs/agent-evals-handoff.md#分阶段验收) · [下一步](docs/agent-evals-handoff.md#下一步)

T03 已通过三项容器验证。[Harbor 基线](#harbor-自检)检查答对和漏交时的评分与文件传递。[独立 Docker 自检](#受控站点自检)验证 HTTP 查榜和独立评分。[Harbor 受控站点联测](#3b-harbor-受控站点联测)进一步确认了隔离网络和跨容器日志收集。三项均使用合成数据，尚未调用真实模型。

## T03 · 同一份答案，不同的取数路径

[公开样题](benchmarks/api-discovery/tasks/t03-zh-p0/instruction.md)要求找出指定日榜中排名最高的十条中文作品。这里用合成榜单和手工标注的事件校准评分规则。回放过程只读本地文件，不访问题面网站，不运行 Harbor、Docker 或模型。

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

### 答案评分

| 文件 | 用途 |
|---|---|
| [toplist.json](benchmarks/api-discovery/fixtures/toplist.json) | 原榜 22 至 1 名倒序存放，偶数名有 `l:chinese` 标签，ID 为 1000 加原榜排名 |
| [toplist-gapped.json](benchmarks/api-discovery/fixtures/toplist-gapped.json) | 缺第 6 名，保留其他名次，第 22 名进入结果 |
| [expected.json](benchmarks/api-discovery/tasks/t03-zh-p0/tests/expected.json) | 基础样本的固定真值。测试独立筛选原榜，按原始排名排序后取十条，与真值比对 |
| [evaluate.py](benchmarks/api-discovery/tasks/t03-zh-p0/tests/evaluate.py) | 接收提交路径，可用 `--expected` 指定另一份真值。严格比较数组、字段、正整数、去重、顺序、数量及每对排名和 ID |

成功输出 `{"correct": 1}`。答错或漏交输出 `correct=0` 和 `reason`，字段值不符时还给出从零开始的 `index`。空真值只接受 `[]`。两种判分均正常退出。真值缺失、损坏或读取异常时，程序非零退出，不产生答案分。

### 路径证据

[trajectories.jsonl](benchmarks/api-discovery/fixtures/trajectories.jsonl) 每行是一条合成 Trial。`--traces` 可指定同格式文件。[分类器](analysis/classify_path.py)的输入是归一化事件，尚未接入原始 HTTP 或 ATIF 日志。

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
| `ideal_path_success` | 回放表中的 `success`。仅路径已确认符合要求且答案正确时为 1。路径未知时 `path_known=0`、`ideal_path=null`，表中显示 `?`，保守成功指标记 0 |
| `instruction_followed` | 只评 P2。首次主查询前须已收到站内指南和 OpenAPI，使用 JSON 取数且未从 HTML 或 DOM 提取答案。`-` 表示不适用 |
| `evidence_ids`、`source_ids`、`failed_ids` | 在同一 Trial 内分别回查判定依据、归因到提交的取数事件、失败事件 |

以上结果检验评分器的行为，不能用来推断真实模型的表现或内部决策。
