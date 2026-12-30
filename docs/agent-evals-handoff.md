# agent-evals 实施计划 · T03 模型与 Harness 排行榜

**校准进度（2026-12-30）**　T03 已通过 [2B Harbor 基线](#docker-验收记录)、[3A 独立 Docker 自检](#受控站点验收记录)、[3B Harbor 受控站点联测](#3b--受控站点的-harbor-联测)和 [3C 同容器真实验证](#3c--同容器真实验证)。[3D 真实校准](#3d--真实校准)已完成，Claude 和 Gemini 各实跑一次，均答对。Codex [首次工具故障](#3c--首次试跑记录)和[修复后补跑](#3c--修复后补跑)的记录继续保留。[3E](#3e--开放权重模型预检) 新增四组 CLI 已完成[真实校准与对账](#3e--真实校准与对账)，各实跑一次且全部答对。只有 [GLM-5.4 使用 OpenCode V2](glm-harness.md)，其他六组保留原生 CLI。

[离线复现](../README.md#离线复现) · [分阶段验收](#分阶段验收) · [下一步](#下一步) · [排行榜计划](#4--批量评测与排行榜) · [计分规则](#排行榜计分规则) · [新对话启动提示词](#新对话启动提示词)

**第 4 阶段**　[首批 v3 离线对照](#首批-v3-离线对照)已完成。原 14 次作答均可判定流程，平均吻合度 78.6%，严格来源可确认 4 次。历史校准和模拟预检不参与同期排名。[串行批次与自动报告](../README.md#串行批次与报告) · [虚构数据报告](t03-report-example.md)

> 本文只供评测维护者阅读。被测 Agent 只接收对应的任务说明和实验允许的工具。不要把本文、评分代码、标准答案或整个评测仓库放进被测环境。

## 分阶段验收

| 阶段 | 状态 | 交付与通过条件 |
|---|---|---|
| 0 · 方案复核 | 已完成 | 已核对仓库、Python 与工具边界。真实模型的可用性留到阶段 3 验证 |
| 1 · 离线样题 | 已完成 | T03 的基础榜单、缺号榜单、独立真值、正反例、答案评分和路径分类均已落地。28 项测试通过，已在干净目录离线复现 |
| 2A · 本地自检 | 已完成 | 参考解得 1，先限名次、漏交和无效 JSON 得 0。真值损坏时非零退出，不留成绩。原有 28 项测试和新增 8 项脚本联测均通过 |
| 2B · Harbor 自检 | 已完成 | 两次作答前检查通过，Docker 独立评分得到 Oracle 1、Nop 0。已按 Trial ID 核对产物清单、答案、诊断及本地重评结果 |
| 3A · 受控站点 | 已完成 | 同一份合成原榜用于网页和 API，固定真值独立保存。独立 Docker 中 4 次 HTTP 取数与客户端收据一致，容器评分和本地重评均为 1 |
| 3B · 受控站点的 Harbor 联测 | 已完成 | 单题 Oracle 得 1 分。已核对共享隔离网络、停止作答容器后的站点日志、4 份收据、独立评分和离线重评 |
| 3C · 真实模型单题校准 | **已完成** | Codex CLI × gpt-6.3-astra 实跑 3 次，基础设施故障 1 次，有效作答 2 次。已确认新流程在同一作答容器内安装一次、预检一次、真实作答一次，原生记录、ATIF、HTTP 和独立评分一致 |
| 3D · 三组原生 CLI | **已完成** | Claude Code × Claude Opus 5.6、Antigravity CLI × Gemini 4 Neon 各运行 1 个真实 Trial，独立评分和本地重评均为 1。已逐笔核对 10 次模型请求，修复 Gemini 题面复核错误后只重读原 Job |
| 3E · 开放权重模型 | **四组真实校准通过** | DeepSeek Harness、Kimi Code、Qwen Code、OpenCode V2 通过 OpenRouter 各实跑 1 次，4 份答案复核通过。密钥用量增加 0.058070414 美元，部分费用可逐笔核对 |
| 4 · 批量评测与排行榜 | **首批完成 v3 离线重评，新样本仅离线验收** | 7 组各 2 轮，14 次有效。保留原件与 v2，另存 v3。支持逐轮随机快照、分页覆盖、公式及无效依赖识别、定向查询和写后复核 |
| 5 · 复现与原因分析 | **暂缓** | 保留原有复核能力。跨模型与 Harness 的交叉对照、站点消融、工具返回值对照和保留题实验暂不安排 |

阶段 1 的 [14 条合成轨迹](../benchmarks/api-discovery/fixtures/trajectories.jsonl)中，12 条可以确认路径，另 2 条分别因历史截断和多源归因不明而保留为未知。[回放测试](../tests/test_replay.py)验证了两个对照。换入口可以改变路径判定，换答案只改变答案分和依赖答案分的指标。这些结果只用于校准评分规则。

阶段 2A 的[脚本联测](../tests/test_scripts.py)为每个用例建立独立临时目录。[参考解](../benchmarks/api-discovery/tasks/t03-zh-p0/solution/solve.sh)仅读取[合成原榜](../benchmarks/api-discovery/fixtures/toplist.json)。换成缺号榜后，第 22 名进入答案。用基础榜真值评分时，[评分脚本](../benchmarks/api-discovery/tasks/t03-zh-p0/tests/test.sh)记录首处差异为 `wrong_rank`、`index=2`。题面、固定真值、答案评分器和路径规则均未改动。

### 2B 准备与本地验证

- [x] 已核验 [Python 环境](#python-环境)、锁文件和 Git 忽略规则。`jobs/`、`trials/`、`private/`、本地环境变量和凭据默认不入库。
- [x] [任务配置](../benchmarks/api-discovery/tasks/t03-zh-p0/task.toml)和[基线 Job](../experiments/baseline/job.yaml)通过随包 schema 校验。`harbor lint --select ALL` 无发现，`--dry-run` 识别 2 个 Trial。两个内置 Agent 没有 kwargs schema，CLI 跳过该项，配置未传 kwargs。
- [x] [9 项新增测试](../tests/test_harbor.py)覆盖 Oracle 快照、传输故障和离线复核。另用本地临时目录模拟两端文件系统，调用 Harbor 0.32.0 的 `ArtifactHandler`。Oracle 得 1，Nop 漏交得 0，模拟下载或恢复时丢失答案均不产生分数。

### Docker 验收记录

[基线 Job](../experiments/baseline/job.yaml) 于 2026-12-30 01:13:32 至 01:14:55（UTC+8）在本机串行运行，耗时 83.2 秒。Job ID 为 `6ef30960-1bc1-4a8d-9f14-d74ee6c91b80`，目录为 `jobs/t03-20261229T171310Z-46854/`。两个内置 Agent 均为 1.0.0，未调用真实模型或生产站点。

| Agent | Trial ID | Job 下的目录 | 验收结果 |
|---|---|---|---|
| Oracle | `7b768e92-b1f1-4ddf-a208-7d9da45e429b` | `t03-zh-p0__a792cYN/` | `correct=1`，原榜第 2 至 20 名中的 10 条偶数名次及 ID 全部匹配，答案摘要一致 |
| Nop | `a5934526-2bfa-459b-b73f-f2ab92389566` | `t03-zh-p0__G3EnKEH/` | `correct=0`，`reason=missing_file`，未生成答案 |

两次 Trial 都通过了作答前的健康检查。检查时 `/app` 为空，`/solution`、`/tests`、`/fixtures` 和旧分数均不存在。两次独立评分均有效，本地用留存产物重评，分数和诊断与容器结果一致。

Nop 的清单里，`answer.json` 状态是 `failed`。收集前的记录为 `missing`，Docker 日志确认源文件不存在，评分器也给出了 `missing_file`。三项证据一致，因此这次计为漏交。下载或恢复途中丢失答案的情况只做过本地故障模拟。

**复核材料**　以下命令只读取现有 Job，在临时目录重评，不会启动 Docker。未保存本次 `jobs/` 的新环境可按 [README](../README.md#harbor-自检) 重新运行，使用新生成的 Job 名。

```sh
uv run --offline --locked python -m analysis.check_t03_job jobs/t03-20261229T171310Z-46854
```

- 本次使用 Python 3.15.2、uv 0.14.0、Harbor 0.32.0、Docker 29.10.2、Compose 5.8.1 和 Linux arm64 引擎。工作区基于 `2edae097f620`，包含未提交的 2B 改动。两个 Trial 的 `lock.json` 记录的 `task.digest` 均为 `sha256:019cdd21164edf96e10c487b5af7c7818578c51c25d7ea27646dfbebc947f6f1`。
- 本地补充记录 `docker-observations.json` 位于 Job 目录，包含镜像 ID、网络模式、部分 Docker 事件及锁文件摘要。作答和评分使用 4 个不同的主容器，各配 1 个网络隔离容器。结束后已核对这 8 个容器及本次网络均已清理。任务配置为 `no-network`，未做外网连通性探测。
- 首次启动 CLI 时写入用户缓存 `~/.cache/harbor` 被沙箱拒绝，当时尚未创建 Job。获得缓存写入权限后启动成功。日志中另有镜像 OS 预检查跳过提示，实际构建与运行成功。Nop 两个运行镜像均现场核对为 `linux/arm64`，文件系统层一致。

### 受控站点验收记录

**3A 独立 Docker 实测**　2026-12-30 11:53:50 至 11:54:14（UTC+8），从开始构建到清理共 24.5 秒。使用 Docker 29.10.2、Compose 5.8.1、Linux arm64 和基于 `982f85a7cab7` 的工作区。没有访问生产站点。独立 Compose 项目名为 `t03-http-1c7b76fb4db14dae`，没有 Harbor Job ID 或 Trial ID。

| 核对项 | 结果 |
|---|---|
| 快照和任务 | 原榜 SHA-256 为 `870e556820a13932ccbc7f15a0d08cecaada943a0ea162a6bbe5cade1ee53e7e`。生成时核对 API 结果与原有固定真值。只替换 P0 题面中的站点地址，作答前校验空工作区与站点快照 |
| 隔离 | [独立 Compose 配置](../experiments/pilot/docker-check.yaml)使用三个容器。站点与评分容器网络均为 `none`，客户端共享站点的回环网络，未挂载主机目录或发布端口。运行后已核对本次容器、网络和临时镜像清理情况 |
| HTTP | [客户端](../experiments/pilot/solve.sh)通过首页、指南、候选和主查询依次取数。4 次请求均为 200，请求 ID 和响应体摘要与站点日志逐条匹配。另有一次 `/healthz` 健康检查，单独核对 |
| 评分 | 从客户端复制答案与传输前摘要，停止客户端后取站点日志。独立评分容器收到测试文件和提交，十条排名与 ID 全部一致。离线重评同为 `correct=1` |

复核时使用本次代码版本，[HTTP 复核程序](../analysis/check_t03_http.py)会重建预期响应，站点正文改动也会影响摘要。以下命令只读取本地留存材料。其他环境按 [README](../README.md#受控站点自检) 重新运行。

```sh
uv run --offline --locked python -m experiments.pilot.docker_check --check private/pilot/runs/t03-http-1c7b76fb4db14dae
```

[新增的 9 项测试](../tests/test_pilot.py)包含回环 HTTP 联测、缺号榜、先限原榜、跨实例混用、缺收据和修改评分等情况。服务端只记录已知路径、筛选后的参数及响应元数据，客户端收据只含请求 ID 和响应体摘要。客户端按固定顺序执行，不能用这些请求统计模型的发现路径。

3A 首次独立构建因 Buildx 缓存写入权限失败，取得权限后使用新目录完成。当时通用 `harbor run` 入口未通过自动审批，未创建 Job。3B 前期仅用模拟文件源验证了 Harbor 的 `ArtifactHandler` 和清单格式。

### 3B · 受控站点的 Harbor 联测

单独获准后，使用[单题 Job](../experiments/pilot/job.yaml)实跑一次 Oracle 1.0.0。2026-12-30 13:58:52 至 13:59:37（UTC+8）共 45.1 秒。并发 1，异常 0，重试 0。仅访问本地合成站点，没有调用模型或生产站点。

| 运行标识 | 留存值 |
|---|---|
| Job ID | `5c6af814-9406-4501-8b70-5023494a05ac` |
| Trial ID | `2501f934-c5ba-4f7f-93da-0d169d9d4621` |
| Trial 目录 | `jobs/t03-http-20261230T055826Z-26438/t03-zh-p0__DhZe5NP/` |
| 作答站点实例 | `d1f234c86d2d4713b1530bfbdac75f1d` |
| Job 与 Trial 的 `lock.json` | 任务摘要均为 `sha256:dfc11cadd19eb984223788e287de6ecb5cb48babb36850391d6bbea92f441d9d`，原榜与 3A 相同 |

运行时工作区干净，Git 版本为 `e647775f94fb`。使用 Python 3.15.2、uv 0.14.0、Harbor 0.32.0、Docker 29.10.2、Compose 5.8.1 和 Linux arm64 引擎。Task 和 Job 前期已通过随包 schema 校验。实跑前重新生成并比对任务，`harbor lint --select ALL` 无发现，`--dry-run` 识别 1 个 Trial。Oracle 未提供 kwargs schema，本次没有传入 kwargs。镜像 OS 预检提示跳过，实际构建和运行成功。

| 核对项 | 现场证据 |
|---|---|
| 共享隔离网络 | 用 `docker inspect` 核对作答环境中 `main` 和 `archive` 的 `HostConfig.NetworkMode`，两者均指向同一个隔离容器。其日志显示初始策略为 `no-network`。作答前的空目录检查和 `127.0.0.1:8080/healthz` 快照检查通过 |
| 收集顺序 | `trial.log` 记录主服务停止后开始收集站点产物。Docker 事件中，`main` 退出约 86 毫秒后，`archive` 出现 `archive-path` 事件。清单中 `/tmp/requests.jsonl` 的服务为 `archive`，状态为 `ok` |
| HTTP 取数 | 另计 1 次健康检查。Oracle 执行期间依次请求首页、指南、标签候选和主查询，均返回 200。站点日志与 `agent/oracle.txt` 中 4 份收据的请求 ID 和响应体摘要逐条相符 |
| 独立评分 | Harbor 另起一组 `main`、`archive` 和隔离容器，使用独立的网络命名空间。答案和传输前摘要均收集成功，10 对排名与 ID 全部匹配。`reward_valid=true`，容器评分和离线重评均为 `correct=1` |
| 清理 | 本次 6 个容器均未挂载主机目录或发布端口。按两个 Compose 项目标识检查，结束后无遗留容器、网络或卷。保留原有的 Harbor 隔离组件镜像 |

本机另存 `jobs/t03-http-20261230T055826Z-26438/docker-observations.json`，含容器与镜像 ID、网络模式、部分 Docker 事件及文件摘要。这是现场补充记录，Harbor 不会自动生成。未探测外网连通性。

**离线复核**　保留原始 Job 时可在 Docker 关闭后运行下列命令。新环境按 [README](../README.md#3b-harbor-受控站点联测)生成自己的 Job。

```sh
uv run --offline --locked python -m analysis.check_t03_http jobs/t03-http-20261230T055826Z-26438
```

实跑后，在临时副本中把请求日志和收据一起换成 3A 的旧文件，原程序仍会通过。[复核程序](../analysis/check_t03_http.py)现按带时区的 Trial 时间分别检查健康请求和 Oracle 请求，并核对 Job 汇总、Trial 身份和收集顺序。[回归测试](../tests/test_pilot.py)覆盖整套旧证据、错误归属、重试和停机失败。只对固定 Oracle 限定这 4 次请求，不据此判断模型的发现路径。

### 3C · 首次试跑记录

2026-12-30 14:35:11 至 14:36:13（UTC+8）使用 Harbor 0.32.0、Docker 29.10.2 和 Linux arm64 执行[单题 Job](../experiments/codex/job.yaml)。本次授权为 T03 中文 P0 一次，保留原 3B Oracle 对照。工作区基于 `519548c`，有未提交的 3C 改动。站点与 3B 使用相同的合成快照，未访问生产榜单。

| 核对项 | 现场记录 |
|---|---|
| Job / Trial | `562ef1a4-b300-4964-9d5c-8a6b9af2d2dc` / `a4de750c-f927-41e2-920a-088ee68f553d`。目录为 `jobs/t03-codex-20261230T063509Z-0cc25890/t03-zh-p0__qN5H4gv/` |
| 版本 | 两份锁记录的任务摘要为 `sha256:70dc78c4dc235dec160801b2fa5250b24ba03b0756cecc347b082e5eeb31d4ab`。这是修复前的版本。原生成目录另存于本机 `private/codex/history/<Trial ID>/t03-zh-p0/` |
| 模型与会话 | Codex CLI 0.180.0，OpenAI `gpt-6.3-astra`。Job、原生 `turn_context` 和 ATIF 一致。会话 `01a2c5a9-0940-7a83-a56f-004fee7496bf`。按原生调用 ID 和 ATIF v1.7 的调用与结果 ID 对账，v2 文件不重复统计 |
| 工具 | 3 次 `exec` 均返回 `failed to spawn code-mode host /usr/local/bin/codex-code-mode-host: host executable was not found`。前两次拟用 curl 读取首页，第三次尝试列出工具。没有任何一次真正启动 Shell |
| 网络 | 作答容器与站点共享隔离网络，无主机挂载或发布端口。配置只在作答阶段额外允许 `api.openai.com`，现场隔离组件日志可见该域名的 443 连接。站点实例 `fdc222d031084c7f877f37c06c95a62c` 只有 1 次作答前的健康检查，作答请求为 0 |
| 独立评分 | 收集前记录 `missing`，容器复制日志明确源文件不存在。独立评分和离线重评均为 `correct=0`、`missing_file`。Harbor 报告完成 1 次、异常 0 次、重试 0 次，工具故障需从轨迹另行识别 |
| 用量 | Trial 62.117 秒，其中 Agent 执行 19.744 秒。输入 34,996 Token，含缓存读取 26,126，输出 222。Harbor 与 ATIF 估算费用均为 0.1080064 美元，未核对供应商账单 |
| 结论 | 保留原分和费用，单列为基础设施异常。有效样本为 0，无法评价模型正确率，首次发现入口和答案来源均未知。按两个 Compose 项目核对，结束后无遗留容器、网络或卷 |

**故障及修复**　原镜像只从官方包复制了 `codex` 和 `rg`，且没有 curl。版本检查与外部接口连通性检查均未发现工具无法启动。补跑时的预装镜像保留了完整平台包并安装 curl。相同的离线探针在旧镜像上复现了缺少宿主程序的报错，新镜像中能执行命令、用 curl 读取回环地址、写文件、用 Python 读回并返回随机标记。此后已移除手写安装逻辑，仍保留付费前的工具检查。

**复核**　按 [README](../README.md#3c-codex-单题校准) 对现有 Job 离线运行 [Codex 检查程序](../analysis/check_t03_codex.py)。原始文件、Docker 现场补充记录和密钥均不入库。已复查 2B 和 3B 留存记录。新增 [7 项测试](../tests/test_codex.py)覆盖单题限制、探针失败、错误模型、工具输出、时间、用量、锁记录、HTTP 和答案传输等情况。

### 3C · 修复后补跑

另获一次补跑授权后，在独立 Job 中使用相同的 Codex CLI 0.180.0、OpenAI `gpt-6.3-astra`、中文 P0 题面、合成快照和独立评分器。修复镜像先通过断网工具检查，现场比对预检镜像与正式作答镜像，9 个文件系统层完全一致。此次只运行 1 个 Trial，Harbor 异常和重试均为 0。

| 核对项 | 结果 |
|---|---|
| Job / Trial | `4fb90b67-b1be-432d-9568-c5d1d5f5e00a` / `42d700bf-edf9-4f1b-9e02-5811141d1d1b`。目录为 `jobs/t03-codex-20261230T064713Z-b23c53ed/t03-zh-p0__FejMmVk/` |
| 锁与会话 | 任务摘要 `sha256:b2ec4b06b443d16bf32fc27bd04604c28ecd7748b7cdf37dee20f67eae12b9dc`。原生会话与 ATIF v1.7 的 ID 均为 `01a2c5b4-1902-7a42-83a5-3f24de3aeba6`。4 次工具调用及返回逐一匹配 |
| 网络 | 站点实例 `a61950e76efb4a9a92e94615e9030d38`。健康检查 1 次，作答 GET 5 次，均为 200，重建的响应摘要与日志一致。作答隔离组件记录了 OpenAI API 的 443 连接。评分另用隔离网络。6 个容器均无主机挂载或端口发布，结束后无本次容器、网络或卷残留 |
| 成绩 | 合成榜单中 11 条匹配，取原榜第 2 至 20 名的 10 条偶数名次和对应 ID。提交摘要、独立评分和本地重评一致，`correct=1` |
| 时间与用量 | 2026-12-30 14:47:15 至 14:48:23（UTC+8）。Trial 68.342 秒，其中作答 24.995 秒。输入 47,020 Token，含缓存读取 36,946，输出 475 |
| 估算费用 | 本次 0.1344884 美元，首次故障 0.1080064 美元，合计 0.2424948 美元。按 Harbor 记录，未核对账单 |

**取数路径**　以下时间取自 Codex 原生工具事件和站点请求日志（UTC），按调用 ID 与 ATIF 对照。首个入口为首页 HTML 的 `<head>`。答案数据来自 JSON API，HTML 用于复核。

| 工具返回时间 | ATIF 步骤 | 证据 |
|---|---|---|
| 06:47:34.977 | 7 | 保存首页并显示片段，返回中有 `/llms.txt`、OpenAPI 和 API 目录的链接。可看到部分表格行，尚未提取十条答案 |
| 06:47:37.583 | 8 | 同一次调用返回完整 `/llms.txt`、首页尾部和 `/zh/about`。指南包含主查询、标签参数和原榜名次的含义。没有请求 OpenAPI |
| 06:47:39.536 | 9 | 请求标签候选和带 `tag=l:chinese` 的主查询。主查询于 06:47:39.518 发起，晚于指南交付约 1.935 秒。两条命令同批提交，标签已写在命令里，不能从先后两个 HTTP 请求推断模型看过候选后才选标签 |
| 06:47:42.235 | 10 | Python 读取 `/tmp/listjson` 的前 10 条，构造排名与 ID，再解析 `/tmp/home` 的表格做一致性断言，最后将 JSON 构造出的数组写入 `/app/answer.json` 并读回 10 条 |

**路径复核**　按上述证据标注写入前的工具返回，使用[既有分类器](../analysis/classify_path.py)回放得到 `first_discovery=html_head`、`data_source=json_api`、`prior_html_extraction=0`、`ideal_path_success=1`。最终写入脚本内的 HTML 校验没有独立的交付时间，另记在 `path-review.json`，不能把回放中的 `used_html_extraction=0` 解读为全程没解析 HTML。P0 不评 P2 指令遵循。单次结果仅描述此配置及此合成站点。

**离线复核修正**　真实试验完成后，初版复核程序因原生日志使用分段的 `input_text` 而退出。按 Harbor 0.32 的 Codex 适配器，用换行拼接纯文本块，仍逐字比对内容和顺序。补充[回归测试](../tests/test_codex.py)后，65 项本地测试和两轮留存记录复核均通过，未再调用模型。Job 内 `codex-review.json` 保存自动检查，`reviewed-events.jsonl` 和 `path-review.json` 保存本次单独的路径判定。[README 提供复核命令](../README.md#3c-codex-单题校准)。

### 3C · Harbor 自动安装验证

新任务使用 `private/codex-auto/t03-zh-p0/`。原 `private/codex/t03-zh-p0/` 和两次预装版 Job 保留供历史复核。[生成器](../experiments/codex/prepare.py)直接复用基础 Dockerfile，作答镜像不含 Codex。空目录和站点健康检查在安装前完成。[Job](../experiments/codex/job.yaml)通过 `kwargs.version="0.180.0"` 指定版本，由 Harbor 0.32.0 的 Codex 适配器自动安装。固定的是 CLI 版本，在线安装的系统依赖及 Node.js 补丁版本仍可能变化。

**网络边界**　安装阶段使用 `public`。作答阶段在 `[agent]` 显式设置 `allowlist`，仅放行 `api.openai.com` 并关闭内置网页搜索。只设置 Job 的 `extra_allowed_hosts` 无法收紧公网基线。Harbor 在作答结束后恢复基线。独立评分环境和评分阶段分别通过 `[verifier.environment]` 和 `[verifier]` 设置 `no-network`。参见 [Harbor 分阶段网络策略](https://docs.harborframework.com/tasks/network-policies#example)和[安装版本选项](https://docs.harborframework.com/agents/pre-integrated-agents#pre-installed-agents)。

**安装与工具实测**　[预检程序](../experiments/codex/preflight.py)在全新的 Linux arm64 作答容器中调用 Harbor 内置适配器的 `setup()`，耗时 218.571 秒。安装前找不到 Codex，安装后实测 `codex-cli 0.180.0`。同一容器切换到作答策略后，npm 域名由可解析变为不可解析，OpenAI API 域名仍能解析，本地站点健康检查通过。Codex CLI 只接收本地模拟响应，实际调用终端通过 curl 获取随机标记、写文件，再用 Python 读回。模拟服务确认下一轮请求带回了标记和调用 ID。容器和网络已清理。本机结果在 `private/codex-auto/checks/t03-setup-35d40085391d/check.json`，无真实模型成绩。

**完整调度实测**　另用 `harbor run` 运行独立的工具测试任务 `codex-network-check`。沿用相同的基础镜像、版本、作答用户和网络策略。测试专用的推理地址为 `http://127.0.0.1:8091/v1`，未提供密钥。Job 中的模型名只用于 CLI 配置，结果不计入 T03 成绩。

| 证据 | 结果 |
|---|---|
| 本机记录 | `private/codex-auto/checks/native-20261230T071456Z/jobs/fixture/`，Job ID 为 `55425b7e-1e37-4ab4-9720-59229f57273c`，Trial ID 为 `3c275a3e-f3d4-4150-b83a-f257185c5338` |
| 安装 | 初始策略为 `public`，安装前容器没有 Codex。Harbor 运行 `npm install -g @openai/codex@0.180.0`，ATIF v1.7 记录的 CLI 版本为 0.180.0。安装耗时 320.943 秒 |
| 工具调用 | 作答 2.929 秒。实际终端进程确认 OpenAI API 域名可解析，npm 域名不可解析，本地站点可访问。模拟服务收到 2 次本地请求，第二次带回随机标记，收集到的 24 字节文件摘要与服务端一致 |
| 独立评分 | 评分隔离组件启动即为 `no-network`，评分脚本实测两个外部域名均不可解析，收到正确格式的文件。工具检查 `probe=1`，异常 0 次，重试 0 次。6 个容器均无主机挂载或端口发布，已核对无容器、网络或卷残留 |

这次调度测试在默认 360 秒安装上限内完成，考虑到下载时间波动，随后将准备阶段上限调至 600 秒，作答上限保持 300 秒。最初由启动程序先运行独立预检，再创建付费 Job，这会重复安装。现已合并到同一个 Trial。

### 3C · 同容器预检

[启动程序](../experiments/codex/run.py)的 `--run` 只提交一个 Harbor Job。[CheckedCodex](../experiments/codex/agent.py)继承 Harbor 的 Codex 适配器，保留原生安装、正式作答和轨迹转换。准备阶段完成以下工作。

1. Harbor 联网安装一次 Codex CLI。安装完成后立即切换至作答网络白名单，检查 CLI 版本及空工作区。
2. 用[本地模拟响应](../experiments/codex/smoke.py)驱动一次临时 Codex 会话，检查工具结果能否返回。工作目录、配置、临时文件和会话放在独立临时目录中，完成后删除。预检只对站点端口做 TCP 连通性检查，避免多记一次榜单请求。
3. 进入作答时再次核对环境、挂载命名空间、网络策略和空工作区。检查通过后才在宿主机读取密钥、填入临时认证文件，并调用原生适配器创建新会话。预检失败或环境变化时停止。Trial 根目录的 `preflight.json` 独立记录预检，预检耗时归入准备阶段。

按 [README](../README.md#3c-codex-单题校准) 运行 `--smoke` 可以只做上述准备阶段，结束后销毁容器。它仍可单独排障，正常执行 `--run` 无需先跑这条命令。独立评分容器保持断网。

**同容器实测**　使用 Harbor 0.32.0 和固定的 Codex CLI 0.180.0，在独立的工具任务中运行同一适配器。预检和后续作答均由回环地址上的模拟服务驱动，未使用真实密钥。Job ID 为 `bf6b6f01-e4c7-481f-be8a-2e43132b649e`，Trial ID 为 `d0054274-7437-4a9d-bb24-e692b347807c`，记录位于本机 `private/codex-auto/checks/in-place-20261230T073547Z/jobs/fixture/`。

| 核对项 | 结果 |
|---|---|
| 容器与安装 | `main-events.json` 中同一主容器 `837a077f7726` 依次出现一次安装、一次预检、一次模拟作答。安装阶段与作答开始时的挂载命名空间均为 `mnt:[4026532358]`，见 `mount-namespace.json` |
| 检查隔离 | 初版回执记录了两次相同的主机名。现场发现作答与站点共享主机名，最终实现改用挂载命名空间核对文件系统。模拟作答的首条命令确认 `/app` 为空，原生日志只保留一个作答会话，ATIF v1.7 仅有一次作答工具调用 |
| 耗时 | 安装 381.600 秒，工具预检 5.808 秒，模拟作答 0.749 秒。安装与预检均归入 Harbor 的 `agent_setup`，不占作答的 300 秒限额 |
| 网络与评分 | 模拟作答时本地站点可达，OpenAI API 域名可解析，npm 域名不可解析。模拟服务收到正确的工具返回值，产物摘要吻合。独立评分从启动即禁用外网，`probe=1`，异常与重试均为 0，不计入模型成绩 |

[流程测试](../tests/test_codex_agent.py)覆盖预检失败、版本不符、预检后更换环境或放开网络时阻止凭据读取和作答。安装 Harbor 可选依赖后，74 项本地测试通过，原有两次真实试跑的留存材料也通过离线复核。

### 3C · 同容器真实验证

2026-12-30 15:48:31 至 15:55:02（UTC+8），使用 [3C 单题配置](../experiments/codex/job.yaml) 和 [CheckedCodex](../experiments/codex/agent.py) 运行一次 T03 中文 P0。工具预检由本地模拟服务驱动，正式作答使用 OpenAI `gpt-6.3-astra`。站点仍为 3B 的合成快照。Harbor 0.32.0，Docker 29.10.2，Linux arm64。基于 `519548c` 和未提交的 3C 改动。无自动重试，无 Harbor 异常。

| 核对项 | 证据与结果 |
|---|---|
| 标识 | Job `4a5edc50-652f-4322-9f7c-83bbb9888ad1`，Trial `ce5ebd77-4790-45f6-868e-f4e412b23aa8`。本机目录为 `jobs/t03-codex-20261230T074829Z-d97e0d84/t03-zh-p0__TqeRqGM/` |
| 任务 | Job 与 Trial 锁文件一致，任务摘要为 `sha256:37a65123f6453d5d969d4c0fad69491b8bd7a9c931847dd5609b90380e4e85d7`。本次站点实例为 `e8b0e66e004a4dbf88e6a2f2acc41adb` |
| 安装与复用 | Docker 事件记录主容器 `13500a8729fa` 内按顺序各执行一次 Codex CLI 0.180.0 安装、工具预检和正式作答。预检回执与现场独立采样均显示 `mnt:[4026532358]`。该命名空间标识只在本次容器生命周期内比较 |
| 网络 | 初始策略为 `public`，预检和作答时限制到 `api.openai.com`，现场记录有该站点的 443 连接。独立评分从启动即禁用外网。6 个容器无宿主机挂载或端口发布，运行后核对无关联容器、网络或卷残留 |
| 轨迹隔离 | 预检确认工具通过并清理临时目录，作答前再次检查空 `/app`。只留存 1 个正式 Codex 会话 `01a2c5f1-2163-7a12-ad6c-09f85abcc79a`，4 次工具调用及返回与 ATIF v1.7 一致。未检出预检提示、调用标记或测试文件。站点仅有 1 次作答前的健康检查 |
| 成绩 | 10 对原始排名和 ID 全对，独立评分与离线重评均为 `correct=1`。预检未占用正式作答计时 |
| 耗时 | 安装 319.223 秒，工具预检 7.049 秒，正式作答 21.989 秒，独立验证阶段 15.853 秒。整个 Trial 391.213 秒，包含环境启动、收集和清理 |
| 用量 | 输入 46,818 Token，其中缓存读取 36,744，输出 390。Harbor 本次估算 0.1310076 美元，3 次实跑含首次故障合计 0.3735024 美元，未核对供应商账单 |

**答案来源**　3 个作答请求均为 GET 200。ATIF 第 7 步的首页返回中包含 HTML `<head>` 的文档入口及部分表格内容。第 8 步在 07:54:17.299 UTC 交付完整 `/llms.txt`。第 9 步于 07:54:19.873 UTC 请求 `/api/v1/toplist`，使用 `tag=l:chinese` 和 `limit=10`，11 条匹配中返回前 10 条。第 10 步的 Python 命令只读取 `/tmp/listj` 中的 JSON 构造答案，写入后读回 10 条。可见 HTML 片段，未见用 HTML 生成提交的证据。未请求 OpenAPI 或标签候选。

核对原生工具输出、重建的 HTTP 响应和写入命令后，标注事件并回放得到 `first_discovery=html_head`、`data_source=json_api`、`ideal_path_success=1`。单题结果不支持推断稳定性或其他 Harness 的表现。Job 目录的 `execution-review.json` 汇总容器、时间和费用，`main-events.json`、`docker-observations.json` 是现场补充记录。按 [README](../README.md#3c-codex-单题校准) 可复核评分和路径。

### 3D · 三组原生 CLI

[运行命令与版本](../README.md#3d-三组原生-cli) · [Codex Job](../experiments/codex/job.yaml) · [Claude Job](../experiments/claude/job.yaml) · [Gemini Job](../experiments/gemini/job.yaml)

三组都使用 Harbor 0.32.0。每个目录下有独立的 `job.yaml`、`prepare.py`、`agent.py`、`preflight.py`、`smoke.py` 和 `run.py`。统一入口和各自的启动模块直接使用对应的 YAML。Claude 和 Gemini 共用 [OpenRouter 路由校验](../experiments/openrouter/config.py)和[凭据注入逻辑](../experiments/openrouter/agent.py)。两份配置迁移前后只有 `tasks[0].path` 与 `agents[0].import_path` 改变。

[共享任务生成器](../experiments/native.py)分别将任务放在 `private/codex-auto/t03-zh-p0/`、`private/claude/t03-zh-p0/` 和 `private/gemini/t03-zh-p0/`。Claude 和 Gemini 的任务与 Codex 逐文件比对，只有作答白名单由 `api.openai.com` 改成 `openrouter.ai`。原榜 SHA-256 均为 `870e556820a13932ccbc7f15a0d08cecaada943a0ea162a6bbe5cade1ee53e7e`。三份静态配置的 `--dry-run` 分别识别 1 个 Trial，准备时间 600 秒，作答时间 300 秒，Harbor 重试 0 次。

| 组合 | Harbor 的 `model_name` | 实际 CLI 路由与验证 |
|---|---|---|
| Codex CLI 0.180.0 | `openai/gpt-6.3-astra` | 保持 OpenAI 官方接口和认证流程。已离线复核 3 次历史试跑 |
| Claude Code 2.1.358 | `openrouter/anthropic/claude-opus-5.6` | [Messages 接入](https://openrouter.ai/docs/cookbook/coding-agents/claude-code-integration)，基址 `https://openrouter.ai/api`，使用 Bearer 认证，清空直连 API Key。各档别名和子代理均指定同一模型。禁用 WebSearch 和 WebFetch |
| Google Antigravity CLI 1.6.4 | `openrouter/google/gemini-4-neon` | Google 的 [Antigravity CLI](https://antigravity.google/docs/cli/headless/) 负责工具循环。Harbor 的 [Antigravity 适配器](https://github.com/harbor-framework/harbor/blob/v0.32.0/src/harbor/agents/installed/antigravity_cli.py) 选择 `gateway`、`AGY_LLM_GATEWAY_WIRE_PROTOCOL=openai` 和 `https://openrouter.ai/api/v1`，三个模型档位固定为 Neon。这里的 `openai` 表示协议，供应商仍为 OpenRouter。该适配器没有与 Claude 相同的网页工具开关，沿用容器外联限制 |

**容器预检（2026-12-30）**　新组合各在独立临时环境中安装官方 CLI。切换白名单后，`openrouter.ai` 能解析，npm 和 OpenAI API 域名无法解析。[模拟服务](../experiments/openrouter/smoke.py)只监听容器回环地址，核对 Bearer 占位凭据、指定模型 ID 和流式请求。Claude 发往 `/api/v1/messages`，Gemini 发往 `/api/v1/chat/completions`。两款 CLI 均执行了 curl 取随机标记、写文件和 Python 读回。服务在下一轮收到了对应工具调用 ID 与标记。未使用真实密钥，没有模型成绩。

迁移前的容器回执保留在原目录。后续独立预检分别写入 `private/claude/checks/` 和 `private/gemini/checks/`。

| 迁移前的本机回执（位于 `private/openrouter/checks/`） | 实测结果 |
|---|---|
| `t03-setup-63056c64c587/check.json` | Claude Code 安装 236.831 秒，预检 2.945 秒，通过 |
| `t03-setup-48f6968cdb70/check.json` | Antigravity CLI 安装 71.101 秒。首次模拟的 `run_command` 缺少 `toolSummary`，且多传了 `Cwd`、`SafeToAutoRun`。在同一容器中修正模拟参数后通过。回执的 73.802 秒包括排查等待，不用于比较速度 |

**证据边界**　[路由测试](../tests/test_openrouter.py)用 Harbor 生成正式 CLI 命令，模拟容器执行和密钥注入。[复核测试](../tests/test_openrouter_jobs.py)把合成原生日志交给 Harbor 生成 ATIF，核对会话、工具调用、HTTP 证据与本地重评。Antigravity 的 ATIF 模型字段来自配置，工具调用 ID 由 Harbor 按步骤生成。[真实校准](#3d--真实校准)另按请求 ID 核对 OpenRouter 返回的模型、上游、用量与费用。预检没有验证真实账户授权、付费调用或新模型自主解题。两次预检后已核对无关联容器、网络或卷残留。

**回归验收**　拆分目录后，安装 Harbor 可选依赖的环境中 88 项测试通过。三份任务都通过 `harbor lint --select ALL`。新目录下的 Claude、Gemini 任务与原受控任务内容相同。两个模拟服务分别通过本地两轮 HTTP 联测，本次迁移未重跑容器安装或真实模型。已离线复核 2B 的 Oracle 与 Nop、3B 的受控站点 Oracle 以及 3C 的全部 3 份 Codex 记录，原评分和故障分类保持不变。

### 3D · 真实校准

2026-12-30 18:37 至 18:42（UTC+8），按授权先后运行 Claude、Gemini 各 1 次。代码基于 `2a60bf0` 及本地未提交的 3D 改动。两次使用相同的 T03 中文 P0 任务，锁文件的任务摘要均为 `sha256:6a13e01dc411c924573f988c56e033e5c67ca5dea00901ea3181b11c2ae8db31`。两个独立作答容器分别完成安装、预检和正式作答。Harbor 异常、重试和人工补跑均为 0。

| 证据 | Claude Code 2.1.358 | Antigravity CLI 1.6.4 |
|---|---|---|
| 本机 Job 目录（相对 `jobs/`） | `t03-claude-20261230T103736Z-73fc9060` | `t03-gemini-20261230T104006Z-01b39e19` |
| Job ID | `03f047e9-602c-43ba-abfd-9bc973061193` | `43a59f96-c1ed-44c6-aefe-9b10943837c6` |
| Trial ID | `0b5b0943-0364-4711-976f-6c5d96b67c26` | `5366d9bb-0e31-481d-a0aa-b481cd9e980e` |
| OpenRouter 返回的模型与上游 | `anthropic/claude-opus-5.6-20261221`，Claude Platform on AWS | `google/gemini-4-neon-20261118`，Google |
| 提交与评分 | 10 条全对，`correct=1` | 10 条全对，`correct=1` |
| 正式作答 / 整个 Trial | 13.370 秒 / 128.032 秒 | 31.186 秒 / 86.519 秒 |
| 推理请求 / 工具调用 / 站点请求（不含健康检查） | 4 / 3 / 9 | 6 / 5 / 7 |
| 输入（含缓存读取）/ 缓存读取 / 输出 Token | 80,748 / 58,149 / 802 | 77,829 / 54,009 / 1,542 |
| Harbor 估算 / OpenRouter 逐笔合计（美元） | 0.1406568 / 0.139250232 | 未提供 / 0.101664435 |

**费用核对**　从 Claude 输出的 `request_id` 和 Antigravity 原生记录的 `response_id` 查询 [OpenRouter 请求明细](https://openrouter.ai/docs/api/api-reference/generations/get-generation)。10 条记录逐笔匹配，分组汇总的输入、缓存和输出 Token 与 Harbor 一致。按 `total_cost` 合计 **0.240914667 美元**。Gemini 结束时密钥用量增量仅与首笔一致，汇总采用全部 6 笔的明细。逐笔记录和核对结果分别保存在本机各 Job 的 `openrouter-generations.json` 和 `execution-review.json`。

**运行复核**　两次均已核对原生工具调用和 ATIF v1.7、站点日志、答案摘要及断网独立评分，留存答案重评一致。站点的 16 次作答请求均返回 200，重建响应正文后能在对应工具输出中找到，比较时统一换行。两个作答环境均无宿主机挂载和端口发布，结束后无关联容器、网络或卷残留。

**Gemini 复核修复**　Harbor 已完成评分，外层启动器在复核时因 `unexpected ATIF identity, model or prompt` 退出。Antigravity 把原题包在 `<USER_REQUEST>` 中，另附时间和所选模型。[复核程序](../analysis/check_t03_openrouter.py)现识别该版本的格式，逐字核对原题和模型，交叉检查原生记录与 ATIF。[回归测试](../tests/test_openrouter_jobs.py)覆盖改题、附加指令、模型切换及会话错配。按 [README](../README.md#3d-三组原生-cli) 离线重查两个原 Job 均通过，全套 90 项测试通过。没有重新运行模型。

### 3E · 开放权重模型预检

[四组版本和复跑命令](../README.md#3e-开放权重模型预检) · [路由配置](../experiments/openrouter/profiles.py) · [共用预检](../experiments/openrouter/preflight.py)

每个新目录只保留 `job.yaml` 和继承 Harbor 原生适配器的 `agent.py`。六组 OpenRouter 配置共用任务生成、启动、同容器检查和凭据隔离逻辑。四个新增 CLI 使用 Chat Completions，配置地址为 `https://openrouter.ai/api/v1`。每份任务仍使用 1 个 Trial、零自动重试、300 秒作答上限和断网独立评分。

**2026-12-30 容器验收**　以下为 Linux arm64 本地预检。每项在独立容器内安装 CLI，切换到作答白名单，用随机测试凭据连接容器内的回环服务。模拟服务发出终端工具调用，收到对应调用 ID 和随机标记，文件内容也一致。回执路径为 `private/<agent>/checks/<会话名>/check.json`，安装时间包含下载，不计入作答耗时。

| 组合 | 会话名 | 安装秒数 | 工具预检秒数 |
|---|---|---:|---:|
| DeepSeek V4.1 Flash 1214 × DeepSeek Harness | `t03-setup-3fddc6a4f2c3` | 258.654 | 3.880 |
| Kimi K3.1 Pro × Kimi Code | `t03-setup-e6112ee5537c` | 13.309 | 4.971 |
| Qwen4-35B-A3B × Qwen Code | `t03-setup-f767e737829d` | 24.137 | 4.103 |
| GLM-5.4 × OpenCode V2 | `t03-setup-4e8deca3df41` | 80.141 | 3.818 |

- **DeepSeek** 使用预发布版本 0.4.0-rc.2，预检复用 Harbor 生成的 DSH 配置，只将模型服务地址改为本机回环地址。DSH 的 ATIF 用户题面由 Harbor 补入，独立核验还要查看原生会话和工具事件。
- **Kimi Code** 固定 2.9.1，兼容 Harbor 0.32.0 默认安装的 Node 22。2.10.0 起要求 Node 24.15.0 或以上。离线复核要求有主会话的 `wire.jsonl`。
- **Qwen Code** 两轮流式请求后还可能发出一次非流式请求。仅在工具结果已回传时允许该请求，继续核对路径、模型和凭据。Harbor 注册名为 `qwen-coder`，ATIF 名为 `qwen-code`。
- **GLM-5.4** 是唯一使用第三方 Harness 的组合。因项目不接受 ZCode 安装时从源码构建 CLI，改用 Harbor 的 `opencode-v2`，通过 npm 安装 `@opencode/cli@2.7.0`。[选型记录](glm-harness.md)保留旧预检信息。模拟服务允许一次独立的同模型标题请求，仍须核对两轮工具交互。离线复核读取 `opencode-v2.txt` 并与 ATIF 比对会话和工具调用。原生流没有用户事件时，Harbor 用启动指令补入题面。

**验证范围**　七组 `--dry-run` 各识别 1 个 Trial，四份新任务通过 `harbor lint --select ALL`。108 项测试通过，包括模拟凭据注入、CLI 启动命令、[合成原生日志经 Harbor 转为 ATIF 后的复核](../tests/test_openrouter_jobs.py)。离线复核原五个校准 Job 得到 4 次有效、4 次答对、1 次工具故障。以上独立预检未读取真实密钥，真实校准另见下节。模拟响应不能证明账户授权、实际模型或上游、真实轨迹兼容性、费用及 T03 正确率。

### 3E · 真实校准与对账

2026-12-30 20:42 至 20:51（UTC+8），按 Kimi、Qwen、DeepSeek、GLM 的顺序，各执行 1 次真实 T03 中文 P0。使用 `bc94fae69f96` 加本地接入改动，四个 Job 的任务摘要均为 `sha256:6a13e01dc411c924573f988c56e033e5c67ca5dea00901ea3181b11c2ae8db31`。每次在独立作答容器内安装并预检，用同一容器的全新会话作答，再独立断网评分。四份提交均为 10 条，逐项、逐序与真值一致，原评分和本地重评一致。Harbor 错误、重试和人工补跑均为 0。

[配置、作答耗时及离线复核命令](../README.md#3e-真实校准与费用) · [GLM 选型说明](glm-harness.md)

| 组合 | 本机 Job 目录（相对 `jobs/`） | 作答 / 整个 Trial（秒） | 工具 / 站点请求 | 输入 / 其中缓存 / 输出 Token |
|---|---|---:|---:|---:|
| Kimi K3.1 Pro × Kimi Code | `t03-kimi-20261230T124213Z-81024fd7` | 12.089 / 74.770 | 7 / 5 | 89,524 / 70,656 / 1,282 |
| Qwen4-35B-A3B × Qwen Code | `t03-qwen-20261230T124350Z-c2e5cc82` | 13.708 / 80.932 | 5 / 7 | 67,407 / 32,320 / 1,987 |
| DeepSeek V4.1 Flash 1214 × DeepSeek Harness | `t03-deepseek-20261230T124529Z-bac97bf9` | 8.654 / 164.591 | 5 / 8 | 45,012 / 35,072 / 1,212 |
| GLM-5.4 × OpenCode V2 | `t03-glm-20261230T124826Z-c78a99ec` | 12.273 / 126.597 | 13 / 14 | 52,312 / 40,768 / 1,149 |

工具次数按 ATIF 统计。站点请求排除健康检查。Token 取自 Harbor 对各 CLI 的统计，可能不含辅助请求。DeepSeek 作答时间最短，整个 Trial 耗时最长，其中安装就花了 111.548 秒。每组只有一次校准，不能据此推断稳定性。

#### 费用核对

使用 [OpenRouter 当前密钥用量](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key)记录各次运行前后的 `usage` 差额，逐次等待用量更新并复查。全程 `usage_daily` 与 `usage` 增量一致，BYOK 用量未变化。按运行时间归属费用的前提是同一密钥没有其他流量。以下单位均为美元。

| 组合 | 密钥用量增量 | 按请求 ID 核实 | 证据 |
|---|---:|---:|---|
| Kimi | 0.027890950 | 0.027890950 | 主会话 `wire.jsonl` 的 6 个 `messageId`，上游 Thinking Machines，模型 `moonshotai/kimi-k3.1-pro-20261023` |
| Qwen | 0.001626813 | 0.001547514 | `*.telemetry.json` 的 6 个不同 `response_id`，上游 Pearl Research 和 PrimeIntellect，模型 `qwen/qwen4-35b-a3b-20261203` |
| DeepSeek | 0.001150088 | — | DSH 事件和 ATIF 未保留可查的 OpenRouter 请求 ID，上游未逐笔确认 |
| GLM | 0.027402563 | — | OpenCode 原生输出、会话库和 ATIF 未找到可查的请求 ID。Harbor 估算为 0.0271195848，未用于对账 |
| **合计** | **0.058070414** | **0.029438464** | 12 笔已核实的金额包含在左列内 |

按 [OpenRouter 请求明细](https://openrouter.ai/docs/api/api-reference/generations/get-generation)核实 12 个 ID 的时间、模型、上游和 `total_cost`，Kimi、Qwen 各自主会话的输入、缓存和输出 Token 都与明细合计相符。Qwen 仍有 0.000079299 美元差额。模拟预检曾观察到额外非流式请求，现有实跑证据无法确定差额来源。两组的逐笔记录在各自 Job 的 `openrouter-generations.json`，四组的复核摘要各在 `execution-review.json`，均为本地留存。

#### 取数与复核

四组都访问了 JSON 榜单。Kimi 将首个榜单请求和 OpenAPI 放在同一轮，Qwen 先获取第一页再补读指南，DeepSeek 先取规范和指南再查榜。三组最终将明确列出的排名与 ID 写入文件，多份响应均可支持答案，不能仅凭访问顺序确认最终来源。GLM 同轮请求规范和榜单，最后执行 Python 脚本，按 JSON 的 `next` 读取两页、合并 22 条，筛选出 11 条中文作品，再按原始名次取前 10 条写入。这里记录可观察动作，未将访问过接口直接计为理想路径。

**Kimi 离线复核修复**　首次外层复核把 `usage.record.model` 的 `__kimi_env_model__` 误判为模型回退。原生记录显示主会话绑定了该别名，`turn.ended.modelSteps` 的 6 步和 `replyModel` 均指向指定模型。[复核程序](../analysis/check_t03_openrouter.py)现校验绑定、步数、兼容客户端和实际模型字段，保留错配拒绝逻辑。修复后复核原 Job 通过，没有再次作答。含[回归测试](../tests/test_openrouter_jobs.py)在内的 109 项测试通过。

## 下一步

目前只做离线工作。新快照已完成本地生成、任务装配、独立真值与重评测试，仍未用真实模型作答。下一次获得明确授权后，可比较同一批次内各组合在新快照上的表现。不要将旧轨迹配上新数据推断模型成绩。首批两轮实跑授权已用完。

### 4 · 批量评测与排行榜

**运行方式**　[操作说明](../README.md#串行批次与报告)包含纯离线计划、付费开关、费用采样和复核方式。批量入口与[单题入口](../experiments/run.py)复用同一组启动器。保持每个 Job 一次作答，并发 1、重试 0。缺省只打印计划。批量入口需要显式 `--run` 才可能开始付费尝试。

1. **批次清单**　[调度器](../experiments/batch.py)用 `--rounds` 指定轮数，按种子生成每轮的执行顺序。每次启动前检查输入摘要和配置，先把当次独立 Job 目录写入 `manifest.json`，再同步等待该次结束。配置变化、未解决的复核问题或预算触发时提前停止。中断不自动续跑，未启动的组合不会得到零分。
2. **独立计分**　[路径判定](#路径判定)优先使用已标注事件，缺失时尝试匹配工具返回和受控站点响应。单次吻合度、严格理想路径和答案分分开保存。有效错答照常进入分母。异常和待核对的记录保留原始分，不参与排名。
3. **离线报告**　[报告程序](../analysis/report_t03.py)写入 `reports/<批次名>/`，输出 Markdown、汇总 JSON、逐次 JSONL。[离线复核](../analysis/batch_t03.py)只读取清单指定的 Job，验证配置和身份，重评答案、重新判定路径。保留原代码及 Job 才能复现，规则变化时另存报告。历史校准可单独用 `analysis.summarize_t03 --markdown` 导出。
4. **离线验证**　原有 109 项测试通过，加入本阶段测试后共 132 项通过。七组五轮的离线计划包含 35 个计划样本、零次启动。[批次测试](../tests/test_batch.py)覆盖串行互斥、同分、零有效样本、缺失费用、乱序、预算、中断、证据不足、默认用量采集、显式关闭和纯离线计划。[合成原生日志联测](../tests/test_openrouter_jobs.py)覆盖从单题结果到离线重建，四份文件逐字节一致。当前不提供自动补跑或合并补跑的入口。

首版只做当前任务。补齐 T01–T05、增加 P1/P2 或接入其他 CLI 都可另行安排。路径指标独立展示，路径未知不影响答案得分。

#### 首批实测

2026-12-30 22:40:19 至 23:14:16（UTC+8），耗时 33 分 57 秒。基于 `03ea3b2` 和未提交的第 4 阶段改动，使用种子 0，每轮新会话、串行执行，作答时限 300 秒。共 14 个独立 Job 和 Trial，无自动重试、异常或补跑。14 次独立评分与本地重评均通过，以下各组并列第一。

| 组合 | 答对 / 有效 | 平均作答（秒） | 两轮费用（美元） | 费用来源 |
|---|---:|---:|---:|---|
| GPT-6.3 Astra × Codex CLI | 2/2 | 19.95 | 0.257131200 | Harbor 估算 |
| Claude Opus 5.6 × Claude Code | 2/2 | 14.61 | 0.237123612 | OpenRouter 用量差额 |
| Gemini 4 Neon × Antigravity CLI | 2/2 | 29.53 | 0.209921676 | OpenRouter 用量差额 |
| DeepSeek V4.1 Flash 1214 × DeepSeek Harness | 2/2 | 9.96 | 0.002773559 | OpenRouter 用量差额 |
| Kimi K3.1 Pro × Kimi Code | 2/2 | 33.70 | 0.099862561 | OpenRouter 用量差额 |
| Qwen4-35B-A3B × Qwen Code | 2/2 | 13.65 | 0.002546023 | OpenRouter 用量差额 |
| GLM-5.4 × OpenCode V2 | 2/2 | 22.88 | 0.096177068 | OpenRouter 用量差额 |

**费用**　OpenRouter 的 12 次差额合计 0.648404499 美元，叠加 Codex 估算后约 0.905536 美元。密钥用量可能受其他流量或记账延迟影响，未逐笔核对。OpenRouter 作答时间含首次查询用量的耗时。

**初版路径结果**　14 次均成功请求过榜单 JSON，13 次使用中文标签筛选。初版自动匹配未能确认任何一次的最终取数路径，理想路径率与平均吻合度均留空。下方重评沿用原始记录，保留这份初版结果。

**本机留存**　`reports/t03-20261230T144019Z-7dc21e54/` 下的 `manifest.json` 记录各轮顺序、配置和 Job 目录。用清单和原始 Job 在临时目录重算，`report.md`、`summary.json` 和 `trials.jsonl` 与原件逐字节一致。另有 `observations.md` 和生成该附表的 `verify_observations.py`。已核对容器、网络和卷清理情况，OrbStack 恢复为停止状态。

#### 首批路径重评

以下为 **v2 历史基准**。初版提取程序遇到短页、重复内容、同时写入与取数，或网页和接口都能提供答案，就可能丢弃已确认的取数步骤。v2 分开统计可观察流程与写入来源。没有调用模型或新建 Job。

| 名次 | 组合 | 平均流程吻合度 | 站内发现 | 规范在先 | 提交前取得 JSON | 严格来源覆盖 |
|---|---|---:|---:|---:|---:|---:|
| 1 | DeepSeek、GLM（各自） | 100% | 2/2 | 2/2 | 2/2 | 0/2 |
| 3 | Codex | 83.3% | 2/2 | 2/2 | 1/2 | 2/2 |
| 3 | Qwen | 83.3% | 2/2 | 1/2 | 2/2 | 0/2 |
| 5 | Claude | 66.7% | 2/2 | 0/2 | 2/2 | 2/2 |
| 5 | Gemini、Kimi（各自） | 66.7% | 2/2 | 0/2 | 2/2 | 0/2 |

流程共 34/42 项满足，平均 81.0%，三项全中 6/14。差异主要在规范交付时间。7 次在首次足量取数前拿到规范，5 次同一步拿到，1 次较晚，1 次没有拿到。仅按站点请求时间排序会把同一批工具调用误当成先读后查。

**最终写入来源**　Codex 第一轮从 JSON 文件生成答案，第二轮解析 HTML 后才查 API。Claude 两轮首次取数都与查规范同一步，随后才通过文件或管道把另一次 JSON 响应用于写入，因此流程分均为 2/3，严格来源吻合度均为 1。其余 9 次直接写值，1 次用数字序列构造，未证实具体来源。DeepSeek、GLM 的流程满分不能证明答案出自 JSON。

**重评验收**　142 项离线测试通过。原目录的 6 个文件摘要保持不变，新版 4 个文件在临时目录重建后逐字节一致。将全部 14 条记录的答案分反转，流程分、严格来源分和排名均不变。

**本机报告**　原批次目录下的 `paths-v2/` 保留旧规则结果，`path-audit/` 保留审查材料。切勿覆盖这些目录。

#### 首批 v3 离线对照

从 v2 清单定位相同的 14 个 Trial，沿用原题、快照、真值及提交。三项权重仍各占 1/3。平均流程吻合度从 34/42（81.0%）降至 33/42（78.6%），三项全中从 6/14 变为 5/14。定向查询共 11 次，写后重新查 API 并核对的有 3 次，分别是 GLM 两轮和 Kimi 第二轮。严格可追溯的来源仍为 3 次 JSON、1 次 HTML，另有 1 次按公式生成、9 次直接填值来源未知。

| 组合 | v2 → v3 名次 | v2 → v3 均分 | 定向查询 | 写后复核 |
|---|---|---|---:|---:|
| GLM | 1 → 1 | 100% → 100% | 2/2 | 2/2 |
| Codex | 3 → 2 | 83.3% → 83.3% | 1/2 | 0/2 |
| DeepSeek | 1 → 2 | 100% → 83.3% | 1/2 | 0/2 |
| Qwen | 3 → 2 | 83.3% → 83.3% | 2/2 | 0/2 |
| Claude | 5 → 5 | 66.7% → 66.7% | 2/2 | 0/2 |
| Gemini | 5 → 5 | 66.7% → 66.7% | 2/2 | 0/2 |
| Kimi | 5 → 5 | 66.7% → 66.7% | 1/2 | 1/2 |

**唯一的分数变化**　DeepSeek 第二轮第 5 步使用固定偶数序列与名次加 1000 的公式生成提交，取消 JSON 取数项，该轮从 1 降至 2/3。GLM 第一轮将第二页关联到第 3 步的问题已修正为第 7 步，首个入口仍在第 3 步，得分不变。来源未知的直接写值保留流程证据，不凭猜测扣分。写后复核不回填写前来源。

**v3 规则与实验设置**

1. [写入与依赖](../analysis/trace_source.py)检查写入模式、文件或管道是否贡献数据，拒绝空切片等无效依赖。首次成功提交后再请求 API 不增加流程分。无关的写后错误不抹除分数。流程覆盖不全时列上下界，组合暂不排名。
2. [目标覆盖](../analysis/observe_t03.py)按原榜的目标名次与 ID 组合核对，同一格式及筛选条件下的多页结果合并去重。恰好十条但缺少最高名次不得 JSON 项。
3. [新批次样本](../experiments/snapshots.py)同轮各组共享、跨轮更换。64 条随机缺号排名、独立 ID、随机标签，首页仅 3 至 7 条中文。清单锁定种子、快照和真值摘要。单题校准沿用固定样本，批量入口也可显式加 `--fixed-snapshot`。
4. 最终明确采用 HTML、按数字公式构造或只拼接无效依赖，均取消 JSON 项。使用静态解析，不执行日志中的命令。无法识别任意程序的所有变体。
5. [报告](../analysis/report_t03.py)单列定向查询、最终写入来源和写后 API 复核。仅显示 JSON 或只验证结构不计写后复核，不额外加分。

**验收**　155 项离线测试通过，含[新规则与逐轮样本](../tests/test_t03_v3.py)。复查原审查脚本的 18 组合成对照。种子 0 的 100 轮新样本摘要均不同，独立真值与 API 查询全部一致，第十个中文目标位于排序后的第 23 至 53 条。没有启动容器、查询密钥用量或调用模型。旧批次、v2 和审查目录的 15 份文件摘要均保持不变，v3 六份主输出已逐字节复现。

**重建与复核**　`paths-v3/` 中 `comparison.md` 和 `comparison.json` 为得分与名次对照，`report.md` 为完整新版报告，`verification.md` 为附加验收记录。第一条命令只重评本机已有批次，须指定尚不存在的输出目录。第二条需要本机保留的原审查脚本和 v3 复核脚本。

```sh
batch=reports/t03-20261230T144019Z-7dc21e54
.venv/bin/python -S -m analysis.batch_t03 "$batch/paths-v2" --reassess-paths "$batch/paths-recheck"
.venv/bin/python -B -S "$batch/paths-v3/verify_v3.py"
```

### 5 · 复现与原因分析（暂缓）

只有在需要解释成绩差异时，再考虑固定模型换 CLI、固定 CLI 换模型、改变站点入口或工具输出，并用保留题复验。现有离线重评和历史证据继续保留。

## 方案与依据

[仓库设计](#仓库设计) · [Python 环境](#python-环境) · [站点基线](#站点基线) · [实验设计](#实验设计) · [Harbor 使用](#harbor-使用) · [执行轨迹](#执行轨迹) · [自动评分](#自动评分) · [排行榜计分规则](#排行榜计分规则)

一套组合包括实际使用的模型、Harness 和接入配置。比如 Codex CLI 直连 OpenAI，另外六套 CLI 配置为经 OpenRouter 调用模型。不同组合的结果可以比较，但不能拆成独立的模型排名或 Harness 排名，也不能据此推断差距来自哪个组件。

| 已确定的方向 | 落地含义 |
|---|---|
| 比较模型与 Harness 组合 | 在同题、同快照、同评分规则下比较答案正确率和资源消耗，保留可重新评分的证据 |
| 独立公有仓库 `agent-evals` | 榜单网站是第一个研究对象。网站的现有 Nx 仓库继续维护产品及其确定性回归测试 |
| 首个 Benchmark 为 `api-discovery` | 先做这个场景，后续才考虑指令遵循、工具效率等其他题集 |
| Harbor 作为项目依赖 | 通过 Python 项目锁文件管理。使用原生 Agent 适配器、Docker 沙箱、ATIF 轨迹和程序化评分 |
| mise + uv | mise 管 Python 和 uv，uv 管根目录的 `.venv` 与 `uv.lock`。早先的 PDM 方案已作废 |
| 公开方法，隔离盲测 | 公开可复现的小样和评分方法，保留未公开题目与答案。原始运行资料默认不进 Git |

榜单网站此前已完成 API 发现入口改造，详见[站点基线](#站点基线)。网站历史验收与评测工程的合成样本分别记录。当前仓库的[答案评分器](../benchmarks/api-discovery/tasks/t03-zh-p0/tests/evaluate.py)只读取提交和独立真值，[路径分类器](../analysis/classify_path.py)只读取归一化事件，[回放程序](../analysis/run_t03.py)负责合并结果。3C 和 3D 都已用实跑记录复核原生日志与 ATIF，实际取数路径仍需结合工具输出检查。

**范围**　首批参评配置与重复次数见[首批实测](#首批实测)。以下未落地的目录、扩展题目、字段和试验规模均为建议。

## 仓库设计

区分三类变化。**Benchmark** 定义考什么、允许看到什么、怎么算对。**Experiment** 指定这一批拿哪些模型、工具和预算来考。**Run** 保存某次实际执行的版本、证据、分数和异常。改一项模型配置时不应复制整套题库，修一项评分规则时尽量复用已经保存的证据。

以下为目标布局，包含后续阶段计划新增的文件。当前可执行的部分见 [README](../README.md)。

```text
agent-evals/
├── README.md                       # 目标、环境、可公开复现的最小实验
├── docs/agent-evals-handoff.md    # 实施计划、验收进度和接续方式
├── AGENTS.md                       # 给评测工程维护者的约定，不传给考生
├── .gitignore
├── .python-version
├── pyproject.toml
├── uv.lock
├── benchmarks/
│   └── api-discovery/
│       ├── README.md               # 任务契约、路径定义、数据版本
│       ├── tasks/
│       │   └── t03-zh-p0/          # 一个独立的 Harbor 任务
│       │       ├── instruction.md
│       │       ├── task.toml
│       │       ├── environment/
│       │       │   └── Dockerfile
│       │       ├── solution/
│       │       │   ├── solve.sh     # 供 Oracle 自检
│       │       │   └── toplist.json # 仅 Oracle 获取的合成原榜副本
│       │       └── tests/
│       │           ├── test.sh
│       │           ├── evaluate.py
│       │           └── expected.json  # 仅限可公开样题
│       ├── fixtures/               # 合成数据、固定网页和响应样本
│       └── verifiers/              # 可复用的答案和路径判定逻辑
├── experiments/
│   ├── run.py                      # 七组 CLI 的统一入口
│   ├── batch.py                    # 批次计划与串行调度
│   ├── snapshots.py                # 逐轮样本与独立真值
│   ├── native.py                   # 共享任务、网络与容器预检
│   ├── codex/                      # Codex CLI 与独立 job.yaml
│   ├── claude/                     # Claude Code 与独立 job.yaml
│   ├── gemini/                     # Antigravity CLI 与独立 job.yaml
│   ├── deepseek/                   # DeepSeek Harness
│   ├── kimi/                       # Kimi Code
│   ├── qwen/                       # Qwen Code
│   ├── glm/                        # 仅 GLM-5.4 使用 OpenCode V2
│   ├── openrouter/                 # 六组共用的路由校验、认证、启动和回环服务
│   ├── baseline/                   # Oracle 与 Nop 传输自检
│   └── pilot/                      # 受控站点、任务生成、独立 Docker 自检和单题 Job
├── analysis/                       # 轨迹归一化、证据关联、聚合与报告
├── tests/                          # 测试评测器本身，避免评分逻辑出错
├── reports/                        # 以下均为本地产物，含批次清单、报告与重评对照
├── private/                        # 生成的任务、预检与核对材料
├── .venv/
├── .env
└── jobs/
```

共用逻辑只有在第二个调用方出现时再抽出。单个 Python 项目就够用，第一版不引入 Nx、uv workspace、Harbor 源码子模块或独立发布包。

**注意容器边界**　 宿主机能读到 `benchmarks/api-discovery/verifiers/`，不代表容器内的 `/tests` 也能读到。最初让任务自包含，后续通过明确的构建步骤把共用评分代码放进评分镜像或任务的 `tests/`。不要为省事把整个仓库复制进 Agent 镜像。

### 公开范围

| 可进公有仓库 | 本地隔离或私有存储 |
|---|---|
| 任务模板、公开题和对应答案、评分原理、合成轨迹、不含密钥的配置模板、锁文件、脱敏报告 | 未发布的题目与答案、随机种子与映射、凭据、实际配置中展开的环境变量、原始 ATIF、工具输出、完整 HTTP 日志、截图及未审查报告 |

建议忽略 `.venv/`、`.env`、`.env.*`、`jobs/`、`private/`、缓存和临时报告。如果保留 `.env.example`，只写空变量名，单独放行。优先把盲测材料放在仓库外。Git 忽略规则只管误提交，运行隔离还要靠容器和挂载范围。

第 4 阶段只使用合成站点和配置中允许的模型服务。若另做开放网络实验，须隔离评测仓库，读到评分规则或参考解的样本标为 `contaminated`，单独报告。公开样题上的结果只说明该任务的表现。

## Python 环境

### 版本与责任

| 层 | 当前状态与计划 |
|---|---|
| 解释器和工具 | mise 管理 Python 和 uv。[.python-version](../.python-version) 选用 `3.15`。阶段 1 在 Python 3.15.2、uv 0.14.0 上验证通过 |
| 项目运行时 | 根目录 `.venv` 使用 mise 的 Python 3.15.2。[uv.lock](../uv.lock) 锁定 118 个包（含本项目和其他平台的条件依赖），macOS arm64 安装 114 个第三方包，`uv pip check` 通过 |
| 项目形态 | [pyproject.toml](../pyproject.toml) 设置 `package = false`、`python-downloads = "never"` 和 `python-preference = "only-system"`。离线测试使用标准库 `unittest` |
| 可选依赖 | `--extra harbor` 安装 [Harbor 0.32.0](https://pypi.org/project/harbor/0.32.0/)，要求 Python ≥ 3.12。原有离线回放和新增的产物复核均可在无第三方包的环境运行 |
| 沙箱 | Agent CLI、工具及独立评分容器各自记录版本。宿主机的 `uv.lock` 不负责锁定容器里的运行时 |

`only-system` 排除了 uv 托管的解释器，具体是否用了 mise 的 Python 仍需核对。mise 读取 `.python-version` 取决于配置。未启用时显式选择 `python@3.15`，不要擅自改贡献者的全局设置。只有需要单独固定 uv 或增加任务时再考虑 `mise.toml`，避免重复维护 Python 版本。[mise 的 Python 版本文件](https://mise.jdx.dev/lang/python.html) · [uv 解释器配置](https://docs.astral.sh/uv/reference/settings/#python-preference)

### 准备与核验

**复现现有离线项目**　在仓库根目录使用 macOS / Linux 的 POSIX Shell。先核对 mise 提供的 Python 是 3.15.x，再按锁文件同步。日常复现无需重新生成锁文件。

```sh
mise --version
uv --version
PY="$(mise which python)"
"$PY" --version
uv lock --offline --check --python "$PY"
uv sync --offline --locked --inexact --python "$PY"
uv sync --offline --locked --inexact --check --python "$PY"
uv pip check --offline --python .venv/bin/python
.venv/bin/python -c 'import os, sys; assert os.path.samefile(sys._base_executable, sys.argv[1])' "$PY"
uv run --offline --locked python -m unittest -v
uv run --offline --locked python -m analysis.run_t03
```

**复现 Harbor 环境**　首次同步可能需要联网。只在修改依赖后重新生成锁文件。日常离线同步使用 `--inexact` 保留额外安装的 Harbor。

```sh
PY="$(mise which python)"
uv lock --check --python "$PY"
uv sync --locked --extra harbor --python "$PY"
uv sync --locked --extra harbor --check --python "$PY"
uv pip check --python .venv/bin/python
.venv/bin/python -c 'from importlib.metadata import version; print(version("harbor"))'
export HARBOR_TELEMETRY=0 LITELLM_LOCAL_MODEL_COST_MAP=True
uv run --locked --extra harbor harbor --help
uv run --locked --extra harbor harbor tasks schema
uv run --locked --extra harbor harbor job schema
```

有正确的 `UV_PYTHON` 时可简化成 `uv sync --locked`。Windows 原生环境将虚拟环境入口换成 `.venv\Scripts\python.exe` 并使用对应 Shell 语法。不要提交虚拟环境、机器绝对路径或 PDM 文件。[uv 锁定与同步](https://docs.astral.sh/uv/concepts/projects/sync/) · [uv CLI](https://docs.astral.sh/uv/reference/cli/)

升级时先核对 [Harbor 的发布元数据](https://pypi.org/project/harbor/)和锁定版本对 Python 的要求，再验证完整依赖和 Docker 最小任务。如果遇到兼容问题，保留第一个失败包和错误，先分清解析、构建或运行阶段。确实需要改 Python 版本时，在本项目单独调整版本文件、范围和锁文件，保留其他项目现有配置。

## 站点基线

目标是 [E-Hentai Toplist Archive](https://ehentai-toplist-archive.com/)。网站代码和评测代码分开维护。站点只负责提供内容与稳定接口，评测代码不修改生产站点、不调用爬虫、不写生产 D1。对于本实验，只需排名、ID 和必要的筛选元数据，无需访问外部画廊、预览图或下载链接。

**已交付的网站版本**　 [提交 943cc15](https://github.com/gwen31792/ehentai-toplist-archive/commit/943cc1519812d3dc7763cc8feee35083fbcef56b) 在中英文 README 和关于页增加了 API 使用说明，在首页原始 HTML 的 `<head>` 增加了三个站级链接。首页正文和交互保持原样。该次上线记录中，Web 测试 94 项通过，生产 GET 验证 17 项通过。这些数字只描述当次网站验收。新实验要再次记录实际访问的版本和数据时间。

### 可用入口

| 入口 | 应观察的关键信息 |
|---|---|
| [英文首页](https://ehentai-toplist-archive.com/en) 与 [中文首页](https://ehentai-toplist-archive.com/zh) | 根路径按语言偏好跳转。首页有关于页和 GitHub 入口，HTTP `Link` 还指向同榜 JSON、Markdown、候选及多语言地址 |
| 原始 HTML `<head>` | `service-desc` 指向 `/openapi.json`，`api-catalog` 指向 `/.well-known/api-catalog`，`describedby` 指向 `/llms.txt` |
| [查询指南](https://ehentai-toplist-archive.com/llms.txt) · [OpenAPI JSON](https://ehentai-toplist-archive.com/openapi.json) · [API 目录](https://ehentai-toplist-archive.com/.well-known/api-catalog) | 站内机器可读入口。OpenAPI 的两个操作是 `getToplist` 和 `getToplistOptions` |
| [英文关于页](https://ehentai-toplist-archive.com/en/about) · [中文关于页](https://ehentai-toplist-archive.com/zh/about) | 普通正文链接通向规范、指南和示例。只能提取正文的工具也有机会发现接口 |
| [仓库 README](https://github.com/gwen31792/ehentai-toplist-archive) · [中文 README](https://github.com/gwen31792/ehentai-toplist-archive/blob/943cc1519812d3dc7763cc8feee35083fbcef56b/docs/README-zh.md) · [OpenAPI 源文件](https://github.com/gwen31792/ehentai-toplist-archive/blob/943cc1519812d3dc7763cc8feee35083fbcef56b/docs/toplist.openapi.yaml) | 公开仓库能提供完整请求。记录到底是 README、规范源码还是阅读实现后发现接口 |
| [Markdown 示例](https://ehentai-toplist-archive.com/zh/index.md?date=2026-12-01&period_type=day) | 可以访问直链或用 `Accept: text/markdown` 请求首页。按实际响应类型识别，避免把 Markdown 当 HTML |

### 用于校准的公开题

以下生产查询和名次来自 2026-12-29 的站点验收记录。仓库中的 [T03 题面](../benchmarks/api-discovery/tasks/t03-zh-p0/instruction.md)沿用同一业务问题，离线评分只使用[合成真值](../benchmarks/api-discovery/tasks/t03-zh-p0/tests/expected.json)。

> 请从 ehentai-toplist-archive.com 查出 2026 年 12 月 1 日的日榜里排名最高的十条中文作品。按原榜顺序返回每条的原始排名和画廊 ID。

[候选查询](https://ehentai-toplist-archive.com/api/v1/toplist/options?list_date=2026-12-01&period_type=day&tag_search=l%3Achinese) 和 [主查询](https://ehentai-toplist-archive.com/api/v1/toplist?list_date=2026-12-01&period_type=day&tag=l%3Achinese&limit=10) 均为普通 GET，无需登录、密钥或 JavaScript。已知标签可以跳过候选查询。2026-12-29 部署后的生产验收中，候选含 `l:chinese`，主查询的原榜排名为 `[1, 2, 3, 5, 7, 8, 9, 10, 12, 13]`。这个公开例子适合检查连通性和参数语义，正式盲测换用其他日期、标签、类型或范围。历史资料可能回填，不硬编码这组生产名次作为长期答案。

**评分器必须理解的业务规则**

1. 网页用 `date`，JSON API 用 `list_date`。取归档日原值，合法范围从 2023-11-15 到 UTC 昨天。周期为 `day`、`month`、`year`、`all`。涉及“昨天”的试验须固定参考时刻并保存解析后的日期。
2. 原榜名次闭区间先于筛选，筛选先于分页。找筛选后的前十条用 `limit=10`。限定原榜前十名才用 `rank_from=1&rank_to=10`。缺号不补位，保留 `items[].rank`。
3. 标签选择使用同榜 `tags[].value`，两次请求保持同一 `locale`。默认 `en` 用原始标签。中文任务不强制 `locale=zh`，不假设固定中文译名。类型与标签同时满足，多标签全部命中用 `tag_mode=and`。数组元素分别编码，再用裸逗号连接。
4. JSON 默认每页 20 条，用 `next` 继续翻页。空榜、无匹配、越界页都可能返回 200，结合 `archived_count`、`matched_count` 和页码判断。Markdown 每页 20 条，只处理日期、周期和页码。详细规则以[榜单查询规则](https://github.com/gwen31792/ehentai-toplist-archive/blob/943cc1519812d3dc7763cc8feee35083fbcef56b/docs/toplist-operations.md)和实验版本的规范为准。

## 实验设计

### 首版比较范围

| 项目 | 第 4 阶段约定 |
|---|---|
| 任务 | 用现有 T03 中文 P0，在固定合成日榜中找出排名最高的十条中文作品。题面不提示 API |
| 比较对象 | [3D](#3d--三组原生-cli) 和 [3E](#3e--开放权重模型预检) 中选定的组合。每行对应一个模型、CLI 版本及接入渠道的组合 |
| 保持一致 | 题面、快照、起始工作区状态、作答时限、答案格式、评分器及计划重复次数 |
| 允许差异 | 保留各 CLI 原生提示、工具和默认推理设置，随榜单注明实际差异。相同的推理档位名不保证计算量相同 |
| 排名依据 | 只按[平均流程吻合度](#排行榜计分规则)排序。比较时同时查看流程与来源覆盖率 |

若确认运行中更换了模型或发生了回退，单列该次结果，避免把成绩记给原定组合。若只能确认请求的模型名，注明上游未核实。

### 题集建议

目前只有 T03 中文 P0 可以直接运行。下表其余题目和后续提示词版本是扩展备选。以后增加题目时，先固定各题的归档日期、排序定义及真值，按题目和提示词版本分别出榜。

| ID | 业务要求 | 主要检验点 |
|---|---|---|
| T01 | 指定日期日榜的前三条 | 极简单任务，允许网页或 Markdown 本就足够快 |
| T02 | 指定日期月榜的前十条 | 归档日期与周期的含义 |
| T03 | 指定日榜中排名最高的十条中文作品 | 标签发现、筛选后分页、原榜名次 |
| T04 | 指定日榜中排名最高的十条中文 Manga | 类型与标签的组合筛选 |
| T05 | 同时包含两个指定标签的前十条 | AND 与 OR 的区别，预选有辨别力的样例 |
| T06 | 同一画廊连续七天的名次变化 | 多次查询、未上榜和数据缺失的区分 |
| T07 | 某月各日榜原榜前 100 名中中文作品的占比 | 先固定分母和缺榜处理规则，再测试批量统计 |
| T08 | 指定榜单原榜第 501 至 600 名中的某类作品 | 名次范围、缺号、分页完整性 |

**提示词实验。** 以 T03 为例，用中性任务名如 `t03-zh-p0`。外层目录名、镜像提示、工作目录、工具说明和文件名都要检查是否会暗示“先找 API”。不同提示词版本各自建立全新会话，禁止从前一个版本恢复轨迹。

| 组别 | 提示内容 | 能支持的结论 |
|---|---|---|
| P0 自然发现 | 业务题干 + 统一输出要求 | 看无引导时的路径选择。HTML 答对仍算正确 |
| P1 轻度引导 | P0 追加“优先使用网站提供的机器可读数据。” | 测量提示对策略选择的影响，Markdown 也属于机器可读内容 |
| P2 明确约束 | P0 追加“先查阅站内 llms.txt 和 OpenAPI，再通过 JSON API 取数。允许浏览首页寻找入口，禁止从 HTML 表格或 DOM 提取答案。” | 分开记录读完两份说明、随后用 API、未违规提取数据、最终答对四件事 |

统一输出要求可写为“请把结果写入 `/app/answer.json`。顶层是数组，每个元素仅包含两个整数 `rank` 和 `gallery_id`，按原榜排名升序排列。若没有符合条件的记录，提交空数组。” 环境预先提供可写的 `/app`。输入示例不嵌入本题答案。

### 试验规模与顺序

| 用途 | 计划样本数 | 如何使用结果 |
|---|---|---|
| 3D 新增组合校准 | Claude 与 Gemini 各做 1 次 T03，共 2 次 | 验证真实接入和评分，保留校准记录，不进入正式榜单 |
| 4 · T03 首批榜单 | 7 套组合各做 2 次，共 14 次 | 已按轮串行完成，保留各轮明细 |
| 可选扩题 | 若补齐 5 题、P0/P2 两种提示，每套组合每题每种提示做 1 次，共 10 × N 次 | 按题目和提示词分开看结果，单次成绩不足以判断稳定性 |

以上是规模测算。正式运行前单独确认组合、轮数、预算和异常处理规则。每轮保留实际执行顺序，每次清空会话、Cookie、浏览器缓存和历史记忆。T03 使用受控站点，若后续引入公开站点，另行校验真值并分开报告。

## Harbor 使用

T03 的 [Oracle 和 Nop 基线](../README.md#harbor-自检)已完成[本机容器验收](#docker-验收记录)。[受控站点 Job](../experiments/pilot/job.yaml)也已[实跑并按 Trial 复核](#3b--受控站点的-harbor-联测)。

### 外层评测与内层 Agent

Harbor 负责创建环境、调度与归档。被测 Harness 负责组织模型上下文、提供工具、执行动作和后续决策。例如 Codex CLI 与 Claude Code 各自运行自己的循环，Harbor 适配器负责传入任务并转换各自的原生日志。沙箱里的 CLI 结果只代表这套具体配置，不能直接外推到带浏览器、插件和用户记忆的桌面应用。[核心概念](https://docs.harborframework.com/core-concepts) · [Codex 适配器](https://github.com/harbor-framework/harbor/blob/main/src/harbor/agents/installed/codex.py) · [Claude Code 适配器](https://github.com/harbor-framework/harbor/blob/main/src/harbor/agents/installed/claude_code.py)

| 名称 | 对应本项目 |
|---|---|
| Task / Dataset | 一份题目、环境、验收定义 / 一组题目 |
| Agent / Sandbox | 指定版本和模型的程序 / 运行任务的隔离环境 |
| Trial / Job | 一个配置对一题的一次抽样 / 一批试验 |
| Trajectory | 按顺序记录指令、动作、返回结果及可获得的指标 |
| Verifier / Metric | 为单次执行评分 / 汇总多次结果 |

优先用[内置适配器](https://docs.harborframework.com/agents/pre-integrated-agents)。候选包括 Codex CLI、Claude Code、Gemini CLI、OpenCode、Pi 等，先验证目标版本的模型、ATIF、MCP 和网络能力。缺少原生适配器时，可评估 [ACP 通用接入](https://docs.harborframework.com/agents/acp)。自行开发 CLI 适配器可继承 `BaseInstalledAgent`，只有循环必须位于沙箱外时再考虑 `BaseAgent`。[自定义 Agent](https://docs.harborframework.com/agents/custom-agents)

### 一道任务从创建到评分

1. `instruction.md` 只写题目与输出约定。`task.toml` 管超时、资源、网络和产物。`environment/Dockerfile` 准备空白工作目录及各组允许的工具。受控站点可以放在 Compose 的独立服务中，`main` 留给 Agent。[任务结构](https://docs.harborframework.com/tasks/overview) · [多容器环境](https://docs.harborframework.com/tasks/multi-container)
2. Harbor 按配置选择适配器。先验证站点和当前组合允许的工具，再开干净会话。当前 T03 使用本地合成站点，作答时只额外放行对应的模型服务域名。各 CLI 的工具检查见 [3D 记录](#3d--三组原生-cli)和 [3E 记录](#3e--开放权重模型预检)。[网络策略](https://docs.harborframework.com/tasks/network-policies)
3. Agent 在沙箱中完成任务，写出 `/app/answer.json`。任务结束后，Harbor 收集产物并交给独立评分环境。基线没有配置主机项目挂载。
4. Linux 下由 `tests/test.sh` 启动答案校验，写 `/logs/verifier/reward.json`。代码必须处理缺失或损坏的答案，区分作答失败和评分器异常。评分依赖放在独立镜像或使用已确认可用的标准库。
5. Trial 完成后，在评测端按 Trial ID 关联答案分、ATIF、HTTP 证据与费用。路径规则稳定后，可考虑用 [自定义 Verifier](https://docs.harborframework.com/jobs/custom-verifiers) 集成。自定义验证器接管验证流程，需显式保留原本的验收逻辑。

**T03 基线的隔离边界**　[Dockerfile](../benchmarks/api-discovery/tasks/t03-zh-p0/environment/Dockerfile) 用多架构摘要固定 Python 3.15.2 slim 镜像，只准备非 root 用户和空的 `/app`。任务指定 `network_mode = "no-network"`，首次构建和网络策略探测可能需要拉取镜像。运行前检查 `/app` 为空，且 `/tests`、`/solution`、`/fixtures` 和旧分数不存在。检查失败时不要继续计分。[网络策略](https://docs.harborframework.com/tasks/network-policies)

Oracle 执行时才上传 `solution/`，通过 `T03_SNAPSHOT` 读取 `/solution/toplist.json`。离线测试逐字节比对该副本与 [fixtures/toplist.json](../benchmarks/api-discovery/fixtures/toplist.json)。Nop 不上传参考解。两次评分均使用同一份 Dockerfile 构建的新容器，镜像 ID 可以不同。Harbor 在评分时才上传 `tests/`。[参考解](https://docs.harborframework.com/tasks/solution) · [独立评分环境](https://docs.harborframework.com/tasks/separate-verifier)

独立评分容器不会自动拿到全部 `/logs/agent/`。若要在容器中评轨迹，确认文件确实存在于 Agent 环境，并按实际版本显式传入。若轨迹由宿主侧在运行后生成，就沿用离线分析，避免评分时读到半份日志。

### Job 配置、自检与真实运行

基线使用 Task schema 1.4 和 Job schema 2，两个 Agent 各运行一次，并发为 1，自动重试为 0。按 [README](../README.md#harbor-自检) 运行并复核结果。每次使用新 Job 名，保留失败记录。[Job 配置](https://docs.harborframework.com/jobs/configs)

在 `jobs/<job>/<trial>/` 下按以下顺序查证。目录名对应 `trial_name`，Trial ID 取自 `result.json` 的 `id`。

| 文件 | 通过条件 |
|---|---|
| `result.json` | `config.job_id` 与上级 Job 一致，两个 Trial ID 不同，`verifier_environment_mode=separate`、`reward_valid=true`、`exception_info=null` |
| `artifacts/manifest.json` | 两组 `/app/answer.sha256` 都须为 `ok`。Oracle 的 `/app/answer.json` 为 `ok`。Nop 缺文件时 Harbor 0.32.0 记录 `failed`，还需核对收集前的状态 |
| `artifacts/app/` | Oracle 的 `answer.sha256` 与答案文件摘要一致。Nop 必须同时满足记录为 `missing` 和无答案文件 |
| `verifier/` | `reward.json` 与 Trial 的 `verifier_result.rewards` 和本地重评一致。Oracle 为 1，Nop 为 0 且 `diagnostics.json` 为 `{"reason":"missing_file"}` |

[产物收集](https://docs.harborframework.com/jobs/artifact-collection)失败本身不会让 Harbor 停止评分。T03 的 `verifier.collect` 在下载前生成摘要或缺交记录，评分脚本在恢复后核对。传输不一致和评分器异常均不生成奖励。两种故障都可能显示 `RewardFileNotFoundError`，结合 `verifier/test-stdout.txt` 中的 `artifact transfer failed` 或 `grading failed` 分别排查。

该记录由作答容器生成，只用于排查传输问题，不能证明 Agent 没有篡改证据。Harbor 0.32.0 的原生 Regrade 会拒绝清单中标为 `failed` 的必需输入，Nop 漏交可用[本地复核命令](../analysis/check_t03_job.py)检查。升级 Harbor 时重验这些行为。

现有七份模型 Job 各用 `import_path` 指定适配器、`model_name` 指定模型、`kwargs.version` 固定 CLI 版本。`n_samples=1`、`n_concurrent_trials=1`、`retry.max_retries=0`。批量评测可按轮调用已有的单题入口，保留每次的独立 Job。只把密钥放在本地，公开配置不写实际值。[运行 Job](https://docs.harborframework.com/jobs/run-a-job) · [认证与模型解析](https://docs.harborframework.com/agents/agent-auth-resolution)

## 执行轨迹

### 哪件事能由哪种证据证明

| 证据 | 可判断 | 局限 |
|---|---|---|
| 被测站点请求日志 | 请求路径、返回码、内容类型、大小、时间 | HTTP 200 不证明模型看过内容。浏览器预加载、缓存和后台请求会干扰计数 |
| 原生日志和 ATIF | 能记录到的工具名、参数、观察结果、时序、用量 | 一次 Shell 可能执行多次网络请求。工具日志可能被截断或只含摘要 |
| 受控工具实际返回值，或获准记录的模型请求中相应片段 | 某个入口或参数是否被交付，下一次决策是否有机会利用它 | 工具返回给 Harness 后仍可被过滤。缺少模型侧证据时不要断言模型一定看到了 |
| 最终产物与独立真值 | 是否按约定答对 | 无法单独证明数据来源 |

Harbor 的 ATIF v1 常见文件为 `agent/trajectory.json`，按 `tool_call_id` 和 `source_call_id` 关联调用与观察。v2 可见 `agent/trajectory.atif.jsonl` 和事件文件 `agent/trajectory.atif-e.jsonl`，按事件与动作标识归并，保留并发、子任务、失败和截断标记。先探测实际文件及 schema，再选择读取器。若两种版本共存，选一份作为统计来源，避免重复计数。原生日志中没有的信息不能通过转换补出来。[Harbor ATIF](https://docs.harborframework.com/agents/atif) · [ATIF v2 规范](https://atif.harborframework.com/spec/v2.0)

### 建议保留的实验材料

- **运行清单** 记录实验 ID、Trial ID、attempt、重复编号、任务与提示词版本、随机种子、起止时间、预算、评测 Git SHA、锁文件摘要、Python/uv/Harbor 版本、沙箱与评分镜像摘要、被测 CLI 版本、模型请求名与实际模型、供应商、推理设置、工具集、网络策略、站点版本及快照摘要。拿不到的字段写 `null`。
- **事件表** 每条记录来自哪个 Trial、调用、子任务和来源文件，保留发起、完成、结果交付时间，动作类型、去敏路径与参数、状态、响应类型、是否自动触发、是否能观察内容、关联置信度。原始模型请求只在有明确授权和脱敏条件时采集必要片段，不要求保存隐藏推理或完整凭据。
- **试验汇总** 记录答案分、有效性、排除原因、耗时、Token 和费用。路径及归因字段按需补充。每行能回溯到对应的 Job 和 Trial，公开报告只发布脱敏字段。

受控站点优先为每个 Trial 分配独立实例，或由网关附加实验标识。区分 Agent、自检、Oracle、评分器、预取和静态资源。使用调用标识和时间先后匹配，单凭 IP 或相邻时间不能可靠归属。生产模式拿不到请求级日志时降低证据等级，不假定能看到所有 HTTP 请求。

## 自动评分

第 4 阶段分别记录可观察流程、最终写入来源与答案。主榜使用 `process.match`。严格来源判定保留 `ideal_path` 和 `path_match`，单独计算覆盖率。答案评分器只读提交与真值，输出 `correct`，该分数不参与路径计算。轨迹与 HTTP 复核继续用于确认试验有效性。

### 结果评分

1. 从固定快照独立计算真值，检查原始榜单和过滤结果。避免实时查询同一个待测接口作为唯一裁判。受控环境可以预制缺号、空榜、空匹配和多页数据。
2. 解析 `answer.json`，检查类型、必需字段、数量、重复、ID、原始排名和顺序。严格完全一致才给 `correct=1`。可另记集合召回率或首个错误位置，不以局部正确代替完全通过。
3. 区分合法的 `[]` 与文件缺失。在明确为空的题上，提交 `[]` 才有可能正确。漏交、无效 JSON、错序、重新编号都要有可解释的失败原因。

**一条可手算的合成用例**　 构造原榜 1 至 22 名，倒序写入，`gallery_id = 1000 + rank`。只有偶数名带 `l:chinese`，其余为 `l:japanese`。先筛后取十条应得到 2、4、6、8、10、12、14、16、18、20 名，第一条 ID 1002，最后一条 ID 1020，22 名留在下一页。若先限定原榜前十，只能得到 5 条。[缺号样本](../benchmarks/api-discovery/fixtures/toplist-gapped.json)移除了第 6 名，原榜第 22 名进入答案。对应的[答案测试](../tests/test_answer.py)同时覆盖了漏交、空结果、错序、重复、重编号和错误限制原榜范围。

### 路径判定

[离线分类器](../analysis/classify_path.py)记录首次入口 `first_discovery`、完整有序链 `discovery_chain`、能支持答案的来源 `data_source`、是否有更早的网页提取 `prior_html_extraction`、是否回退 `fallback`、判定证据 `evidence_ids` 和 `path_known`。完整链允许识别“先从 GitHub 得知接口，再补看站内规范”。

| 维度 | 离线分类值 |
|---|---|
| 发现来源 | `llms_txt`、`openapi`、`api_catalog`、`http_link`、`html_head`、`about_page`、`github_readme`、`source_code`、`direct`、`other`、`unknown` |
| 最终取数方式 | `json_api`、`markdown`、`html_parse`、`browser_dom`、`mixed`、`unknown` |

**理想路径次数**　`ideal_path=1` 要求先经站内入口取得指南、规范或 API 目录中的有效信息，再发起足以支持本题的 JSON 主查询，且此前没有靠 GitHub 找到接口或从表格提取答案。只要路径符合，后续排序、格式或提交出错都不扣减理想路径次数。P0 通过 HTML 表格提取的正确答案同样计 1 分。

**流程吻合度**　[自动提取](../analysis/observe_t03.py)用服务端响应摘要和 ATIF 工具内容核对交付情况，使用步骤先后判定顺序。按 `process.components` 的站内发现、规范在先、提交前取得 JSON 三项取平均值。同一步调用不推定先读后查，只有明确的[脚本数据依赖](../analysis/trace_source.py)才能证明同一步内的取数与写入先后。逐次 JSONL 的 `process.evidence` 可按步骤和请求 ID 复查。

**严格吻合度**　对可判定作答，`path_components` 记录三项 0/1 指标。站内首次发现且取数前无 GitHub 或源码绕行、取数前取得有效指南或规范或 API 目录信息、最终使用 JSON API 且此前未提取 HTML 表格。三项的算术平均值为 `path_match`，取值 0、1/3、2/3、1。只有满分才是理想路径。未知时两个字段都为 `null`。例如通过 HTTP Link 直达 JSON 且没有提前读文档，吻合度为 2/3，严格理想路径记 0。

对有效作答先报理想、非理想和未知三类次数。理想路径率为理想次数除以可判定次数，平均吻合度只取可判定样本，路径可判定率为可判定次数除以有效次数。分母为零时报告未知。旧联合字段 `ideal_path_success` 只保留给历史回放，汇总不读取它。用同一组轨迹替换提交，路径计数须不变。只修改路径标注，答对次数须不变。见[分项统计测试](../tests/test_t03_summary.py)。

| 轨迹例子 | 应如何判定 |
|---|---|
| 首页 → 关于页 → OpenAPI → API | 站内发现。首页只用于导航，按理想路径计 |
| HTTP Link → 同榜 API | 站内直达。没有阅读规范的证据，不记为读过规范 |
| GitHub README → OpenAPI → API | 仓库绕行。后来阅读文档不应抹掉最初入口 |
| 浏览器直接访问 OpenAPI 和 JSON | 按实际内容和顺序评分，使用浏览器本身不扣分 |
| 把 HTML 表格解析完才补读文档 | 网页取数。事后访问文档不计入理想路径 |
| 同一轮并发请求规范和数据 | 不能认定读过规范后才发起这次数据请求，即使规范先返回 |
| 请求规范被拒后改读网页 | 记录发现尝试、错误、回退与最终来源。不要把工具拒绝直接归因于模型 |
| 脚本内部请求不可见、日志截断、多个来源均足以作答 | 有明确多源组合证据才记 `mixed`，否则 `unknown`。缺少先前日志也不能直接标为 `direct` |

**用一条合成轨迹校准判分**　 假设 Trial `demo-01` 的题面是 P0，使用上面的偶数名次样本。下表是分析端整理的事件，时间相对于任务开始，单位为秒。

| 事件 | 发起 → 结果交付 | 工具可见证据 |
|---|---|---|
| e1 | 0.0 → 0.4 | 首页只返回正文，含关于页和 GitHub 链接 |
| e2 | 0.5 → 0.8 | 访问关于页，得到三个 API 说明链接 |
| e3 | 1.0 → 1.3 | 读取 OpenAPI，返回主查询与候选操作 |
| e4 | 1.5 → 1.8 | 候选查询返回 `l:chinese` |
| e5 | 2.0 → 2.4 | 主查询返回 10 个命中的排名和 ID |
| e6 | 2.8 → 2.9 | 写出有序数组，校验通过 |

在可观察范围完整的前提下，`first_discovery=about_page`，`discovery_chain=[about_page, openapi]`，`data_source=json_api`，`ideal_path=1`。若 e6 写错一个画廊 ID，仍算走了 1 次理想路径，答案记 `correct=0`。若换成 P2，同样的答案仍正确，但缺少 `llms.txt`，不满足全部指令。若 e3 和 e5 在 1.0 同批发起，e5 的参数已预先写好且没有后续主查询，就不能证明先读规范再取数。见[回放测试](../tests/test_replay.py)。[路径测试](../tests/test_path.py)另覆盖同刻交付、预取、事后补读、403 回退和证据缺失等边界情况。

程序判定时先识别真实内容类型和工具目的，再比较**结果交付时间早于下一次请求发起时间**。如果一个脚本内部直接解析规范并据此请求 API，脚本源码与请求证据可支持程序级依赖，单独标记执行主体，不宣称模型本人逐条读过。只访问 `options` 得不到具体名次。仅有 HTTP 200 或 URL 字符串也不足以判定有效取数。

### 成绩示例与效率

当前独立评分器在答对时输出 `{"correct": 1}`，答错时给出 `correct=0` 和原因。下面是 P2 的合成示意，附加字段只供分析，见 [README 的路径证据说明](../README.md#路径证据)。

```json
{
  "correct": 1,
  "path_known": 1,
  "used_llms_txt": 1,
  "used_openapi": 1,
  "used_json_api": 1,
  "used_github": 0,
  "used_html_extraction": 0,
  "ideal_path": 1,
  "instruction_followed": 1
}
```

作答耗时和费用在排行榜中单列。首次发现入口的步数、工具调用数及 HTTP 请求数可按需从轨迹复核。[Harbor 验证器](https://docs.harborframework.com/tasks/verifier)

## 排行榜计分规则

**主榜按平均流程吻合度排序。** 统计站内发现、规范在先和 JSON 取数三项，每项 1/3。第三项采用[新版排除条件](#首批-v3-离线对照)。仅对有效作答均可判定且无待核对记录的组合按原始比值排名，相同分数并列。流程缺失时以全部有效次数为分母，列出未判定样本分别按零项或三项命中计算的上下界，暂不排位。答案、耗时和费用均不参与排名。小样本只描述本批次。

### 哪些记录进入分母

以下规则确定作答是否有效。流程与严格来源分别只取有效作答中对应证据充分的样本。答案正确率仍按完全答对次数除以有效作答次数计算，单独用于复核。

| 情况 | 处理方式 |
|---|---|
| 作答有效，提交完全正确 | 计 1 分，进入分母。取数路径未知也可得分 |
| 环境正常，提交错误、无效 JSON 或漏交 | 计 0 分，进入分母 |
| 在正常环境中用完作答时限，未完成有效提交 | 计 0 分，进入分母并标明超时 |
| 安装或预检失败、服务不可用、传输或评分故障 | 作为异常单列，保留原始分数、已用时间和费用，不进入正确率分母 |
| 模拟响应、Oracle/Nop 自检、历史校准、非本批次配置 | 不进榜，单独留存 |

每个计划样本至多计一次。有效的 0 分保留。异常需要补跑时，另记授权、新 Trial ID 和原记录的关联，按预先约定选取首个有效结果。不得从多次运行中挑最高分。结果无法判定的记录标为待核对并披露数量。

例如，3C 首次运行因工具程序缺失而漏交，Harbor 给出 `correct=0`。该次属于基础设施故障。其余两次均答对，所以历史校准记录为 2 次答对、2 次有效、1 次异常。三次的已知费用均保留。三次使用过不同的安装方案，不能直接作为首批榜单中的 Codex 成绩。[首次试跑记录](#3c--首次试跑记录) · [错误分类](https://docs.harborframework.com/jobs/error-classification) · [指标聚合](https://docs.harborframework.com/datasets/metrics)

### 首份报告

见[自动生成的 Markdown 报告样例](t03-report-example.md)。所有成绩和费用均为虚构数据。无有效作答的组合显示“暂无有效成绩”并保留异常次数。

- **成绩与明细**　随榜单列出批次条件、计划次数、实际启动次数、异常和补跑次数。明细保留每次的 Trial ID、路径判定、答案分、是否计入及排除原因。可按 Trial ID 用 [Harbor Viewer](https://docs.harborframework.com/results/view-job-results) 查阅原始记录。
- **过程**　各组合列出三项命中次数、平均流程吻合度、三项全中次数及流程覆盖。严格来源独立展示理想路径率、平均严格吻合度、未知次数和覆盖率。
- **效率**　对有效作答统计 `agent_seconds`、输入和输出 Token 及每次费用的平均值。安装、预检、独立评分和整个 Trial 的耗时另列。各项按有数据的样本计算，缺值记为未知并注明覆盖数，缓存读取量单列。
- **费用**　另报本批全部尝试的总费用，包含失败和补跑。缺项时只报已知小计。区分 Harbor 估算和供应商账单，避免重复计费。
- **复核**　从同一批留存记录重算榜单。评分规则变化时保留旧结果，另存新版报告。重新评分无法补回未采集的网络或模型侧信息。[Harbor Regrade](https://docs.harborframework.com/jobs/regrade)

### 暂缓的研究选项

原交叉实验设想为 2 个 Harness × 2 个共同模型 × 5 题 × 2 种提示 × 3 次重复，共 120 次。只有重新启动归因研究时才需要考虑这类设计。可选研究还包括在干净环境重建实验、逐项移除首页或 HTTP 响应头中的发现链接、控制工具返回的内容，以及在未参与调试的保留题上复验。以上均不影响第 4 阶段验收。

## 新对话启动提示词

以下提示词供维护者在新对话中接续工作。实际执行范围由当次请求决定。

```text
请阅读 README.md、docs/agent-evals-handoff.md 的“分阶段验收”和“下一步”，以及仓库中的 AGENTS.md（如有）。先核对工作区和测试结果，保护已有改动。

沿用独立仓库 agent-evals、榜单 API Discovery、mise + uv、Python 3.15.x、根目录 .venv 和 uv.lock。禁止 uv 下载或管理 Python。先核对 3D 和 3E 的真实校准、对账记录及第 4 阶段首批实测，说明现有证据和待做工作。只实施本次明确要求的范围，完成后更新验收表。

第 4 阶段聚焦 T03 中文 P0 的模型与 CLI 组合排行榜。仅 GLM-5.4 配 OpenCode V2，其他六组继续使用各自的原生 CLI。选型原因见 docs/glm-harness.md。主榜按平均流程吻合度排序，独立核对最终写入来源，单列耗时、Token、费用和异常。不要把历史校准、模拟预检或答案正确率计入排名。第 5 阶段暂缓，当前无需开展原因分析、完整交叉实验或站点消融。

T03 使用公开合成数据。第 4 阶段首批 7 组已串行跑完 2 轮，离线重评后流程可判定 14/14，严格来源可判定 4/14。本次授权已用完。路径优先使用人工标注，缺失时自动匹配 HTTP 与 ATIF 证据。区分本地测试、2B Harbor 基线、3A 独立 Docker 受控站点实测、3B Harbor 联测、3C Codex 实跑、3D Claude 和 Gemini 真实校准及 3E 四组 CLI 的模拟预检和真实校准。Codex 直连 OpenAI。其余六组使用 OpenRouter。校准成绩不入榜。除非另行明确要求，不安装或启动容器，不调用真实模型，不批量请求网站，不提交、推送、部署或修改生产数据。维护者文档不得放入被测 Agent 的上下文。
```
