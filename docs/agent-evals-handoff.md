# agent-evals 实施计划 · 榜单 API 发现实验

**当前进度（2026-12-30）**　T03 已通过 [2B Harbor 基线](#docker-验收记录)、[3A 独立 Docker 自检](#受控站点验收记录)、[3B Harbor 受控站点联测](#3b--受控站点的-harbor-联测)和 [3C 同容器真实验证](#3c--同容器真实验证)。3C 按单题校准范围完成。保留[首次工具故障](#3c--首次试跑记录)和[修复后补跑](#3c--修复后补跑)的记录，10 次扩批未执行。

[离线复现](../README.md#离线复现) · [分阶段验收](#分阶段验收) · [下一步](#下一步) · [实验设计](#实验设计) · [新对话启动提示词](#新对话启动提示词)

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
| 4 · 交叉对照 | 待实施 | 验证共同模型组合，预先冻结口径、固定快照、随机顺序，保留全部异常与重试记录。人工抽查各类路径，输出分组报告和可追溯的失败案例 |
| 5 · 复现实验 | 待实施 | 新环境按锁文件复建，历史材料可重新评分。再开展站点消融、工具返回值对照和保留题验证 |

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

## 下一步

### 可选扩批与交叉对照

3C 单题校准完成，当前未授权扩批。后续可决定是否补齐 T01–T05 的 P0/P2 题面、固定真值及站点能力，另定预算开展 10 次试跑。若先比较 Harness，需先核对 OpenCode 与 Codex CLI 能否使用相同供应商和模型版本。两种方案均保留已有故障记录和费用。

## 方案与依据

[仓库设计](#仓库设计) · [Python 环境](#python-环境) · [站点基线](#站点基线) · [实验设计](#实验设计) · [Harbor 使用](#harbor-使用) · [执行轨迹](#执行轨迹) · [自动评分](#自动评分) · [统计与归因](#统计与归因)

给不同 Agent 同一道真实查榜任务，它们会怎样发现数据入口、怎样拿到答案？如果两次表现不同，我们能否通过证据区分模型决策、Harness 提供的上下文和工具、网站暴露的信息，以及工具执行故障？

先比较两条可能都答对的路径。一条是阅读站内查询指南或 OpenAPI，随后用 JSON API 取数。另一条是操作日历、筛选和翻页，从网页表格逐行提取数据。单看答案得分会掩盖两者在信息发现、可靠性和成本上的差异。先保留各维度，再解释差异。

| 已确定的方向 | 落地含义 |
|---|---|
| 目标是学习模型和 Harness 评估 | 既报告结果，也能定位第一次行为分岔。保留足够的证据，允许重新评分 |
| 独立公有仓库 `agent-evals` | 榜单网站是第一个研究对象。网站的现有 Nx 仓库继续维护产品及其确定性回归测试 |
| 首个 Benchmark 为 `api-discovery` | 先做这个场景，后续才考虑指令遵循、工具效率等其他题集 |
| Harbor 作为项目依赖 | 通过 Python 项目锁文件管理。使用原生 Agent 适配器、Docker 沙箱、ATIF 轨迹和程序化评分 |
| mise + uv | mise 管 Python 和 uv，uv 管根目录的 `.venv` 与 `uv.lock`。早先的 PDM 方案已作废 |
| 公开方法，隔离盲测 | 公开可复现的小样和评分方法，保留未公开题目与答案。原始运行资料默认不进 Git |

榜单网站此前已完成 API 发现入口改造，详见[站点基线](#站点基线)。网站历史验收与评测工程的合成样本分别记录。当前仓库的[答案评分器](../benchmarks/api-discovery/tasks/t03-zh-p0/tests/evaluate.py)只读取提交和独立真值，[路径分类器](../analysis/classify_path.py)只读取归一化事件，[回放程序](../analysis/run_t03.py)负责合并结果。3C 已接入 Codex 原生日志与 ATIF 的交叉复核，实际取数路径仍需结合工具输出检查。

**仍待验证或选择** 的有可交叉运行的模型和 CLI、真实试跑的站点快照、网络与浏览器能力、首批预算和观测覆盖率。尚未落地的目录、任务编号、字段和试验规模均为建议值。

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
│   ├── baseline/                   # Oracle 与 Nop 传输自检
│   └── pilot/                      # 受控站点、任务生成、独立 Docker 自检和单题 Job
├── analysis/                       # 轨迹归一化、证据关联、聚合与报告
├── tests/                          # 测试评测器本身，避免评分逻辑出错
├── reports/                        # 经过审查的汇总与方法说明
├── .venv/                          # 以下均为本地产物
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

网站的 GitHub 仓库是允许发现的信源，评测仓库是潜在的提示泄露来源。受控组隔离评测仓库，保留实验允许的网站仓库路径。开放网络组若读到评分规则或参考解，标为 `contaminated`，单列结果。公开样题只用于演示和回归，不能据此宣称盲测能力。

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

### 先定义要回答的问题

| 问题 | 主要观测量 | 必须控制的条件 |
|---|---|---|
| Agent 会自己找 API 吗 | 自然组的站内发现率、JSON 取数率、首次有效入口 | 题目不提接口，公开入口相同，干净会话 |
| 明确要求后能遵守吗 | 指令遵循率、按要求答对率、禁止动作 | 同题另开会话，只改变引导语 |
| 是模型还是 Harness 影响更大 | 同一模型跨 Harness 的差值、同一 Harness 跨模型的差值、交互效应 | 选用真实可交叉配置，核对实际提供商、模型版本、预算和工具 |
| 改网站有用吗 | 去掉一个入口前后的路径与成功率变化 | 同一站点版本和数据，仅改变待测入口 |
| 工具是否隐藏了入口 | 模型下一步请求文档或 API 的比例 | 保持任务、模型、工具定义和正文一致，只改变交付的发现信息 |

### 题集建议

先固定归档日、难度、标签及排序定义，再为每道题生成不同提示词版本。第一批 T01 至 T05 共用有序排名和 ID 的输出契约。T06 以后各自定义新契约，不把不同难度混成一个分数。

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

### 两种比较口径

- **原生组**　保留各 CLI 默认提示和常用工具，记录它实际上拥有的能力。回答“哪套组合在这种使用方式下更合适”。未提供浏览器的组合不能据此宣称主动放弃了浏览器。
- **受控组**　尽量统一 HTTP 工具、可用浏览器、搜索权限、网络、上下文与时间预算、初始工作区、语言和数据。记录无法统一的因素。同名推理强度不一定代表相同计算量。受控结果和原生结果分别报告。

不预设所有 CLI 都能调用同一模型。先画出候选兼容矩阵，测试模型 ID 是否实际生效、是否发生回退、能否获得成本和轨迹。只能运行不同模型的两套产品仍可比较整体体验，不能单独归因于 Harness。

### 试验规模与顺序

| 阶段 | 建议规模 | 目的 |
|---|---|---|
| 评分自检 | 合成轨迹和正反例，随后可用 Oracle / Nop | 先验证题目和评分器，不购买模型调用 |
| 小规模试跑 | 1 个组合 × 5 题 × P0/P2 × 1 次 = 10 Trials | 验证工具、日志、成本与误判，不做排名 |
| 首轮交叉 | 2 个 Harness × 2 个共同模型 × 5 题 × P0/P2 × 3 次 = 120 Trials | 用同一批题比较模型、Harness 和交互。加入 P1 则为 180 次 |
| 深入研究 | 按观察到的差异增加题数、重复数或干预条件 | 验证假设，在另一批保留题上复核 |

以上是不同规模的备选计划，未授权直接开跑。以题目和重复编号为区组，在区组内打乱组合与提示词的运行顺序，记录随机种子。每次清空会话、Cookie、浏览器缓存和历史记忆，避免某组总在缓存预热后执行。若生产 CDN 不可控，记录这一限制。重复采样与系统失败重试分别计数，不能用重试中最好的一次代替原始结果。

进入真实试跑阶段后，若使用公开网站，先做低并发的只读连通性检查。主要对照实验建议使用固定数据的受控站点，之后再回到公开站点检查结论能否推广。两类结果分别展示。对于长期对比，冻结页面、文档、公开仓库版本和数据，尤其检查测试副本中的绝对 URL、重定向与 `next` 是否意外跳回生产。

### 两个优先进行的因果实验

1. **工具是否交付入口**　 从两条不同轨迹第一次分岔的位置开始，给同一模型同样的首页正文与工具列表。第一组只给正文，第二组增加真实 HTML 发现链接，第三组增加 HTTP `Link`，第四组同时保留两者。分别看下一步动作和整题完成率。改变返回内容时也要记录长度和截断情况。它检验的是信息可见性，不能单靠它断定某个 CLI 存在缺陷。
2. **站点入口消融**　 从全量入口基线出发，分别移除首页 `<head>` 发现链接、HTTP `Link` 的目标关系、关于页 API 小节、README 快速入门，每次只动一项。还可单测指南和规范是否可达。明确区分“去掉指向资源的链接”和“资源本身不可访问”。保留其他条件后测边际变化，必要时再测入口组合。所有变体只在实验副本中制作。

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
2. Harbor 按 Agent 配置选择适配器。启动前用不计入被测成绩的独立检查验证站点、GitHub、模型和浏览器是否可达，检查后重建干净会话。某些网络策略会影响原生搜索，供应商托管搜索也可能绕开沙箱内的请求日志。不要忽略工具可用性的差异。[网络策略](https://docs.harborframework.com/tasks/network-policies)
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

正式实验另建 Job 文件，每个已验证的组合单列一项 `name` 和 `model_name`，不要把四个组合误写成两对。按实际适配器设置 `kwargs`、推理强度、认证和版本。使用环境注入所需凭据，公开配置不写实际值。按当前文档，`n_samples` 表示每题每组合独立抽样次数，`n_concurrent_trials` 限制同时执行数，`retry.max_retries` 控制异常重试。MVP 建议并发 1、自动重试 0。官方文档可能先于已发布包，锁定后用真实 CLI 核验字段名。[运行 Job](https://docs.harborframework.com/jobs/run-a-job) · [认证与模型解析](https://docs.harborframework.com/agents/agent-auth-resolution)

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
- **试验汇总** 记录正确性、发现路径、取数方式、合规标记、证据引用、Token、费用、耗时、答案与评分器版本。报告能从每一行回溯到对应证据，公开报告只发布脱敏字段。

受控站点优先为每个 Trial 分配独立实例，或由网关附加实验标识。区分 Agent、自检、Oracle、评分器、预取和静态资源。使用调用标识和时间先后匹配，单凭 IP 或相邻时间不能可靠归属。生产模式拿不到请求级日志时降低证据等级，不假定能看到所有 HTTP 请求。

## 自动评分

先分开算结果、路径、指令遵循和效率。第一版以确定性规则为主，混合脚本和低置信度样本由人工复核。后续若引入 LLM Judge，应记录评审模型、提示词与版本，并和人工标注比较一致性。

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

**离线版主指标**　 `ideal_path=1` 要求有证据表明先经站内入口发现并取得指南、规范或 API 目录中的有效信息，再发起足以支持本题的 JSON 主查询，且此前没有靠 GitHub 找到接口或从表格提取答案。记录每种文档是否实际交付。站内链接直接命中 API 也属于高效路径，可另报更宽的“站内直达或文档优先”指标。P2 仍按题面要求的两份文档分别验收。实际实验前冻结该口径，之后修改需要新评分版本。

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

在可观察范围完整的前提下，`first_discovery=about_page`，`discovery_chain=[about_page, openapi]`，`data_source=json_api`，`ideal_path_success=1`。若换成 P2，同样的答案仍正确，但缺少 `llms.txt`，不满足全部指令。若 e3 和 e5 在 1.0 同批发起，e5 的参数已预先写好且没有后续主查询，就不能证明先读规范再取数。这三种情况已写入[回放测试](../tests/test_replay.py)。[路径测试](../tests/test_path.py)另覆盖同刻交付、预取、事后补读、403 回退和证据缺失等边界情况。

程序判定时先识别真实内容类型和工具目的，再比较**结果交付时间早于下一次请求发起时间**。如果一个脚本内部直接解析规范并据此请求 API，脚本源码与请求证据可支持程序级依赖，单独标记执行主体，不宣称模型本人逐条读过。只访问 `options` 得不到具体名次。仅有 HTTP 200 或 URL 字符串也不足以判定有效取数。

### 成绩示例与效率

当前独立答案评分器在答对时输出 `{"correct": 1}`，答错时给出 `correct=0` 和原因。字段含义见 [README 的路径证据说明](../README.md#路径证据)。待路径证据能被同一评分器可靠读取时，多维数值奖励可采用以下形式。分类字符串和详细证据放在配套分析文件中。此处是 P2 的合成示意。

```json
{
  "correct": 1,
  "path_known": 1,
  "used_llms_txt": 1,
  "used_openapi": 1,
  "used_json_api": 1,
  "used_github": 0,
  "used_html_extraction": 0,
  "ideal_path_success": 1,
  "instruction_followed": 1
}
```

效率单独统计首个有效入口步数、首次有效主查询耗时、模型轮数、工具调用数、实际 HTTP 请求数、下载量、输入输出 Token、总费用和墙钟时间。分别记录容器准备与 Agent 执行耗时。浏览器的样式、图片和脚本请求单列。缺失成本写未知，不填零。报告总费用，也报告总费用除以正确完成数，分母为零时显示不可计算。[Harbor 验证器](https://docs.harborframework.com/tasks/verifier)

## 统计与归因

### 分母先写清楚

每组同时报计划抽样数、实际启动数、有效作答试验数、基础设施异常数、重试次数、路径可判定数、疑似污染数。保留所有 attempt。预先约定每次独立抽样如何选择最终有效结果，不能挑最好的一次。

- **答案正确率** = 完全答对数 ÷ 有效试验数。已成功运行却提交错误答案是有效的 0 分。
- **可确认的理想路径成功率** = 已确认走理想路径且答对数 ÷ 有效试验数。未知路径保留在分母，这是一项保守指标。另报路径覆盖率及仅在已知路径上的结果。
- **JSON 取数率、GitHub 绕行率、HTML 提取率** 分别按有效试验统计，同时给出已知证据的覆盖范围。这些行为可能在同一条轨迹中共存。
- **P2 合规率** 只在明确约束组报告。另列“按约束且正确”的比例。P0 不计指令违规率。
- **稳定性和成本** 每题报告独立重复的成功次数与路径分布，按任务难度、提示词分组。给出耗时中位数、费用及可获得的分位数。小样本先报分子和分母，勿作确定性排名。

Harbor 的 `reward_valid` 关系到奖励是否参与汇总。默认多维聚合还涉及缺失字段按零处理的规则。保存原始状态与错误类型，对关键指标用明确的分母重算。路径不明、模型答错、限流、环境启动失败和评分器出错需要分开。超时按实验前约定处理，并单报超时率。[错误分类](https://docs.harborframework.com/jobs/error-classification) · [指标聚合](https://docs.harborframework.com/datasets/metrics)

**演算示例**　 假设 100 次有效试验中答对 90 次，确认走理想路径 60 次，其中答对 54 次，另有 10 次路径未知。则总体正确率 90%，可确认的理想路径成功率 54%，路径覆盖率 90%，理想路径内正确率 54/60 = 90%。这四个数回答不同问题。

### 从结果找到下一次实验

在受控组的同题、同提示、同工具条件下，固定 Harness 看两个模型的差，固定模型看两个 Harness 的差。再比较两次差值，即交互效应。例如换 Harness 后模型 A 的成功率从 80% 到 40%，模型 B 从 70% 到 90%，变化分别是 −40 和 +20 个百分点，差异达 60 个百分点。这是教学示例，提示我们检查搭配效应。正式比较应增加题目多样性，按题配对，按题目分组估计不确定性，避免把同题的多次重复视作全新题目。

在 [Harbor Viewer](https://docs.harborframework.com/results/view-job-results) 里选择同一模型在两个 Harness 上路径不同的 Trial。定位首次分岔，依次核对可用工具、返回内容、模型可见证据、模型请求的动作、实际执行动作、失败与重试。信息根本不可见时优先研究工具和上下文。确认输入相同且动作仍有稳定差异时再研究决策倾向。单看耗时或总调用数不做归因。

保留足够的产物后可对历史 Trial 离线重算路径。使用 Harbor 原生 [Regrade](https://docs.harborframework.com/jobs/regrade) 前核对 `result.json`、`artifacts/manifest.json` 和新评分器所需的全部输入。修改评分规则应生成新报告并保留旧版本。重新评分无法补出原来没有采集的 HTTP 请求或模型侧信息。

**建议的首份报告** 包括研究问题、实验条件与版本清单、有效样本和排除原因、按题与提示词分组的结果、典型轨迹及第一处分岔、无法判定的证据缺口、费用和下一轮假设。所有演示数字标为合成，真实结果附运行标识。

## 新对话启动提示词

以下提示词供维护者在新对话中接续工作。实际执行范围由当次请求决定。

```text
请阅读 README.md、docs/agent-evals-handoff.md 的“分阶段验收”和“下一步”，以及仓库中的 AGENTS.md（如有）。先核对工作区和测试结果，保护已有改动。

沿用独立仓库 agent-evals、榜单 API Discovery、mise + uv、Python 3.15.x、根目录 .venv 和 uv.lock。禁止 uv 下载或管理 Python。请从验收表中第一个未完成的阶段接续，说明现有证据、待做工作和通过条件。只实施本次明确要求的范围，完成后更新验收表。

T03 使用公开合成数据，路径分类使用手工标注事件。区分本地测试、2B Harbor 基线、3A 独立 Docker 受控站点实测、3B Harbor 联测和 3C 真实模型试验。除非另行明确要求，不安装或启动容器，不调用真实模型，不批量请求网站，不提交、推送、部署或修改生产数据。维护者文档不得放入被测 Agent 的上下文。
```
