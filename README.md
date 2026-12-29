# agent-evals

[实施计划与验收进度](docs/agent-evals-handoff.md#分阶段验收) · [下一步](docs/agent-evals-handoff.md#下一步)

T03 离线评分和路径分类已完成。接下来先在本地验证参考解和评分脚本，再接入 Harbor 与 Docker 做独立容器自检。

## T03 · 同一份答案，不同的取数路径

[公开样题](benchmarks/api-discovery/tasks/t03-zh-p0/instruction.md)要求找出指定日榜中排名最高的十条中文作品。这里用合成榜单和手工标注的事件校准评分规则。回放过程只读本地文件，不访问题面网站，不运行 Harbor、Docker 或模型。

### 离线复现

在仓库根目录运行。需要 mise 已安装 Python 3.15.x 和 uv。项目仅使用标准库，uv 不下载或管理 Python。

```sh
uv sync --offline --locked --python "$(mise which python)"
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
