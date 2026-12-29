# agent-evals 实施计划 · 榜单 API 发现实验

**当前进度（2026-12-30）**　T03 离线样题已完成。下一步用同一份合成榜单验证参考解和评分脚本能否配合工作。这一步无需 Docker 或真实模型。

[离线复现](../README.md#离线复现) · [分阶段验收](#分阶段验收) · [下一步](#下一步) · [实验设计](#实验设计) · [新对话启动提示词](#新对话启动提示词)

> 本文只供评测维护者阅读。被测 Agent 只接收对应的任务说明和实验允许的工具。不要把本文、评分代码、标准答案或整个评测仓库放进被测环境。

## 分阶段验收

| 阶段 | 状态 | 交付与通过条件 |
|---|---|---|
| 0 · 方案复核 | 已完成 | 已核对仓库、Python 与工具边界。真实模型的可用性留到阶段 3 验证 |
| 1 · 离线样题 | 已完成 | T03 的基础榜单、缺号榜单、独立真值、正反例、答案评分和路径分类均已落地。28 项测试通过，已在干净目录离线复现 |
| 2A · 本地自检 | **下一步** | 参考解从合成原榜独立得出答案。评分脚本能区分正确、答错、漏交和评分异常 |
| 2B · Harbor 自检 | 待实施 | 锁定 Harbor 并核验 CLI 配置。用 Docker 独立评分，Oracle 得 1，Nop 漏交得 0。确认答案未提前暴露，按 Trial ID 可找回产物 |
| 3 · 一组真实试跑 | 待实施 | 确定调用权限、预算、Harness 和模型。先校准一题，核对原生日志、ATIF、实际网络证据、答案分、耗时与费用，再决定是否扩大到 10 次 |
| 4 · 交叉对照 | 待实施 | 验证共同模型组合，预先冻结口径、固定快照、随机顺序，保留全部异常与重试记录。人工抽查各类路径，输出分组报告和可追溯的失败案例 |
| 5 · 复现实验 | 待实施 | 新环境按锁文件复建，历史材料可重新评分。再开展站点消融、工具返回值对照和保留题验证 |

阶段 1 的 [14 条合成轨迹](../benchmarks/api-discovery/fixtures/trajectories.jsonl)中，12 条可以确认路径，另 2 条分别因历史截断和多源归因不明而保留为未知。[回放测试](../tests/test_replay.py)验证了两个对照。换入口可以改变路径判定，换答案只改变答案分和依赖答案分的指标。这些结果只用于校准评分规则。

## 下一步

### 2A · 在本地验证参考解和评分脚本

从 [T03 任务目录](../benchmarks/api-discovery/tasks/t03-zh-p0/) 开始。以下是建议的实施顺序，脚本尚未创建。

- [ ] 按 [README](../README.md#离线复现) 复跑现有测试，记录基线。保留现有题面、独立真值和路径规则。
- [ ] 新增 `solution/solve.sh`。让参考解读取 [合成原榜](../benchmarks/api-discovery/fixtures/toplist.json)，筛选中文标签，按原榜名次升序取十条，写入临时目录的 `answer.json`。参考解不得读取 `expected.json` 或现成答案。
- [ ] 新增 `tests/test.sh`，复用 [evaluate.py](../benchmarks/api-discovery/tasks/t03-zh-p0/tests/evaluate.py)。将数值 `correct` 写入 `reward.json`，将 `reason` 和 `index` 留作诊断。现有评分器在答错时也正常退出，不能只看进程退出码。
- [ ] 在仓库根目录的 [tests/](../tests/) 补充脚本联测。分别验证参考解得 1、[先限名次的错误答案](../benchmarks/api-discovery/fixtures/answers/rank-limit.json)得 0、漏交得 0、真值损坏时报告评分异常且不产生成绩。每次用独立临时目录，避免复用上一次输出。
- [ ] 复跑全部测试，更新本表和 README 的复现命令。本地验证通过后，仍需独立验证 Harbor 的产物传递与容器隔离。

### 2B · 接入 Harbor 和 Docker

此阶段需要另行安排容器运行，仍不需要真实模型。先对照 [Python 环境](#python-环境) 和 [Harbor 使用](#harbor-使用) 验证依赖与配置，再执行自检。

- [ ] 将 Harbor 加入项目依赖，更新并核验 `uv.lock`，用锁定版本检查任务与 Job 配置。准备记录运行产物前，检查 `jobs/`、私有材料和凭据的忽略规则。
- [ ] 补齐 `task.toml`、`environment/Dockerfile`、`experiments/baseline/job.yaml`。明确合成数据的提供方式，禁止误连生产站点。参考解只用于 Oracle，普通 Agent 环境不得包含参考解或真值。
- [ ] 独立运行 Oracle 和 Nop。按 Trial ID 核对提交文件、`artifacts/manifest.json` 和评分结果。确认漏交才计 0 分，产物传输失败或评分器异常应单列。详见 [Harbor 产物收集](https://docs.harborframework.com/jobs/artifact-collection)。
- [ ] 记录版本、运行标识、验收结果和未解决的问题。进入阶段 3 前，再确认真实调用范围与预算。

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

榜单网站此前已完成 API 发现入口改造，详见[站点基线](#站点基线)。网站历史验收与评测工程的合成样本分别记录。当前仓库的[答案评分器](../benchmarks/api-discovery/tasks/t03-zh-p0/tests/evaluate.py)只读取提交和独立真值，[路径分类器](../analysis/classify_path.py)只读取归一化事件，[回放程序](../analysis/run_t03.py)负责合并结果。尚未接入 Harbor、Docker、原始 ATIF 或真实模型。

**仍待验证或选择** 的有 Harbor 实际锁定版本、Python 3.15 完整依赖兼容性、可交叉运行的模型和 CLI、网络与浏览器能力、首批预算和观测覆盖率。尚未落地的目录、任务编号、字段和试验规模均为建议值。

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
│       │       │   └── solve.sh     # 供 Oracle 自检
│       │       └── tests/
│       │           ├── test.sh
│       │           ├── evaluate.py
│       │           └── expected.json  # 仅限可公开样题
│       ├── fixtures/               # 合成数据、固定网页和响应样本
│       └── verifiers/              # 可复用的答案和路径判定逻辑
├── experiments/
│   └── baseline/
│       ├── job.yaml                # 仅放 Harbor 识别的 Job 配置
│       └── protocol.md             # 假设、控制变量、排除规则、预算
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
| 项目运行时 | uv 基于 mise 的解释器建立根目录 `.venv`，按 [uv.lock](../uv.lock) 同步。现有锁文件仅包含本项目 |
| 项目形态 | [pyproject.toml](../pyproject.toml) 设置 `package = false`、`python-downloads = "never"` 和 `python-preference = "only-system"`。当前无第三方依赖，测试使用标准库 `unittest` |
| 后续依赖 | 阶段 2B 计划把 Harbor 作为项目依赖。Ruff 和 pytest 是可选工具，现有离线测试不依赖它们 |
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
uv sync --offline --locked --python "$PY"
uv sync --offline --locked --check --python "$PY"
uv pip check --offline --python .venv/bin/python
.venv/bin/python -c 'import os, sys; assert os.path.samefile(sys._base_executable, sys.argv[1])' "$PY"
uv run --offline --locked python -m unittest -v
uv run --offline --locked python -m analysis.run_t03
```

**阶段 2B 新增 Harbor 时**　以下是后续操作示例，尚未执行。修改依赖后才更新锁文件，检查版本和变更范围。首次解析或同步可能需要联网。

```sh
PY="$(mise which python)"
uv lock --python "$PY"
uv lock --check --python "$PY"
uv sync --locked --python "$PY"
uv sync --locked --check --python "$PY"
uv pip check --python .venv/bin/python
.venv/bin/python -c 'from importlib.metadata import version; print(version("harbor"))'
uv run --locked harbor --help
```

有正确的 `UV_PYTHON` 时可简化成 `uv sync --locked`。Windows 原生环境将虚拟环境入口换成 `.venv\Scripts\python.exe` 并使用对应 Shell 语法。不要提交虚拟环境、机器绝对路径或 PDM 文件。[uv 锁定与同步](https://docs.astral.sh/uv/concepts/projects/sync/) · [uv CLI](https://docs.astral.sh/uv/reference/cli/)

接入时核对 [Harbor 的发布元数据](https://pypi.org/project/harbor/)和锁定版本对 Python 的要求，再验证 Python 3.15 下的完整依赖、当前平台和 Docker 最小任务。如果遇到兼容问题，保留第一个失败包和错误，先分清解析、构建或运行阶段。确实需要改 Python 版本时，在本项目单独调整版本文件、范围和锁文件，保留其他项目现有配置。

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

以下内容用于规划阶段 2B 及后续实验。仓库目前尚无 Harbor 任务配置或容器镜像，示例命令须在完成相应准备后使用。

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
3. Agent 在沙箱中完成任务，写出 `/app/answer.json`。任务结束后，收集产物并交给评分环境。建议第一版启用独立评分，Agent 镜像不含答案、评分脚本或主机项目挂载。
4. Linux 下由 `tests/test.sh` 启动答案校验，写 `/logs/verifier/reward.json`。代码必须处理缺失或损坏的答案，区分作答失败和评分器异常。评分依赖放在独立镜像或使用已确认可用的标准库。
5. Trial 完成后，在评测端按 Trial ID 关联答案分、ATIF、HTTP 证据与费用。路径规则稳定后，可考虑用 [自定义 Verifier](https://docs.harborframework.com/jobs/custom-verifiers) 集成。自定义验证器接管验证流程，需显式保留原本的验收逻辑。

建议的 `task.toml` **局部片段**如下。完整配置根据锁定版 Harbor 的任务模板生成。声明产物要放在顶层，独立容器会把文件恢复到原始路径。评分脚本还应检查文件缺失的情形，先用空白基线确认当前版本的产物收集行为。[Artifacts](https://docs.harborframework.com/tasks/artifacts) · [独立评分环境](https://docs.harborframework.com/tasks/separate-verifier)

```toml
artifacts = ["/app/answer.json"]

[verifier]
environment_mode = "separate"
```

独立评分容器不会自动拿到全部 `/logs/agent/`。若要在容器中评轨迹，确认文件确实存在于 Agent 环境，并按实际版本显式传入。若轨迹由宿主侧在运行后生成，就沿用离线分析，避免评分时读到半份日志。

### Job 配置、自检与真实运行

下面是第一题的 **Oracle 自检示意**，不含付费模型。Oracle 需要独立参考解 `solution/solve.sh`，由它根据公开样本完成任务。不要让参考解直接复制预期答案。Nop 不执行解题操作，用于检查评分器能否拒绝空白提交。[参考解](https://docs.harborframework.com/tasks/solution) · [Job 配置](https://docs.harborframework.com/jobs/configs)

```yaml
job_name: api-discovery-oracle
tasks:
  - path: benchmarks/api-discovery/tasks/t03-zh-p0
agents:
  - name: oracle
n_samples: 1
n_concurrent_trials: 1
retry:
  max_retries: 0
environment:
  type: docker
```

示例建议保存为 `experiments/baseline/job.yaml`。下面是以后允许构建和运行容器时的操作顺序，按锁定版 CLI 的帮助和 schema 复核。配置检查不会替你验证镜像构建、网站可达性或真实工具表现。首次容器运行仍可能获取镜像和安装依赖。

```sh
uv run --locked harbor job schema
uv run --locked harbor run --dry-run --config experiments/baseline/job.yaml
uv run --locked harbor run --config experiments/baseline/job.yaml
uv run --locked harbor run -p benchmarks/api-discovery/tasks/t03-zh-p0 -a nop -e docker
uv run --locked harbor view jobs
```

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

当前 T03 的评测样例为公开合成数据和手工标注事件。区分本地评分测试、Harbor 容器自检、真实模型试验。除非另行明确要求，不安装或启动容器，不调用真实模型，不批量请求网站，不提交、推送、部署或修改生产数据。维护者文档不得放入被测 Agent 的上下文。
```
