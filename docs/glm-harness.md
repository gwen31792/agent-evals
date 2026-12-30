# 为什么只有 GLM-5.4 使用 OpenCode V2

2026-12-30，项目决定移除 ZCode。保留 `--agent glm` 和 OpenRouter 的 `z-ai/glm-5.4`，仅将这套组合的 Harness 改为 OpenCode V2。其他六个模型继续使用各自的原生 CLI，不增加额外的参评组合。

## 取舍

项目维护者不接受在每个全新评测容器中拉取 ZCode 源码、安装工作区依赖并现场编译 CLI 的安装方式。[Harbor 0.32.0 的 ZCode 适配器](https://github.com/harbor-framework/harbor/blob/v0.32.0/src/harbor/agents/installed/zcode.py#L163-L199)默认执行这些步骤。此前在 512 MiB 限制下，TypeScript 编译因内存不足失败。临时将安装阶段的上限提高到 4 GiB 后，预检通过，但每次构建仍需额外管理容器资源。

旧预检 `t03-setup-bdc6c7ac13f0` 仅作历史记录。它没有产生模型成绩，也没有比较两个 Harness 的解题能力。移除 ZCode 的依据是安装方式。

## 当前实现

- [GLM Job](../experiments/glm/job.yaml) 固定 `@opencode/cli@2.7.0`。[Harbor 的 opencode-v2 适配器](https://github.com/harbor-framework/harbor/blob/v0.32.0/src/harbor/agents/installed/opencode_v2.py)通过 npm 安装已发布的 CLI。准备时限恢复为 600 秒，安装和作答均沿用 512 MiB 内存上限，不再运行 `docker update`。
- [GLM 适配器](../experiments/glm/agent.py)复用 OpenRouter 路由、凭据隔离和同容器工具检查。标题、摘要和上下文压缩也指定同一个模型。预检用本地模拟服务，标题请求独立校验，不能替代终端工具的结果回传。
- 统计和报告按 **GLM-5.4 × OpenCode V2 × OpenRouter** 标注。若以后更换 Harness，另列结果。当前验证范围和复跑方式见[验收记录](agent-evals-handoff.md#3e--开放权重模型预检)与 [README](../README.md#3e-开放权重模型预检)。
