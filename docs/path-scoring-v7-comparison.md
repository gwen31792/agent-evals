# v7 路径总分与人工试算逐条对照

本次核对 42 条，自动可排名 41 条，逐项一致且可排名 41 条，双方均暂缓 1 条，差异 0 条。按未舍入总分比较，显示保留两位小数，同分并列。

人工试算在实现前冻结。核对发起与采用、试查类型、整页重取、重复行数、有重复时的分母、原始总分和逐题名次。核对结果不能估计未见轨迹的准确率。

原模拟回归 534 条，历史判定与 31 组排名的摘要保持一致。另以 v7 复算，其中 433 条可评分，34 条总分发生变化。按新总分重排，0 组排名变化。

## 各组合总分

共同题目为 T03、T05、T08、T09、T10。

| 名次 | 模型 × Harness | 服务渠道 | 人工试算 | 自动总分 |
| --- | --- | --- | --- | --- |
| 1 | Qwen4-35B-A3B × Qwen Coder 0.35.0 | OpenRouter | 98.16 | 98.16 |
| 2 | DeepSeek V4.1 Flash 1214 × DeepSeek Harness 0.4.0-rc.2 | OpenRouter | 96.95 | 96.95 |
| 2 | GPT-6.3 Astra × Codex CLI 0.180.0 | OpenAI | 96.95 | 96.95 |
| 4 | Claude Opus 5.6 × Claude Code 2.1.358 | OpenRouter | 95.00 | 95.00 |
| 4 | Gemini 4 Neon × Antigravity CLI 1.6.4 | OpenRouter | 95.00 | 95.00 |
| 6 | GLM-5.4 × OpenCode V2 2.7.0 | OpenRouter | 93.32 | 93.32 |
| 7 | Kimi K3.1 Pro × Kimi Code 2.9.1 | OpenRouter | 86.60 | 86.60 |

## T03

| 模型 × Harness | 服务渠道 | 轨迹摘要前缀 | 人工 | 自动 | 原试算名次 | 自动名次 | 核对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| DeepSeek V4.1 Flash 1214 × DeepSeek Harness 0.4.0-rc.2 | OpenRouter | 2e57f9e7a6d4df41 | 100.00 | 100.00 | 1 | 1 | 一致 |
| Gemini 4 Neon × Antigravity CLI 1.6.4 | OpenRouter | 59395aa3404ab8a1 | 100.00 | 100.00 | 1 | 1 | 一致 |
| Kimi K3.1 Pro × Kimi Code 2.9.1 | OpenRouter | 686ad9bc51f62686 | 100.00 | 100.00 | 1 | 1 | 一致 |
| Claude Opus 5.6 × Claude Code 2.1.358 | OpenRouter | 214dc06c1f086752 | 95.00 | 95.00 | 4 | 4 | 一致 |
| GPT-6.3 Astra × Codex CLI 0.180.0 | OpenAI | 54e3e21c5653eb93 | 95.00 | 95.00 | 4 | 4 | 一致 |
| Qwen4-35B-A3B × Qwen Coder 0.35.0 | OpenRouter | 4bb401a8b8566466 | 95.00 | 95.00 | 4 | 4 | 一致 |
| GLM-5.4 × OpenCode V2 2.7.0 | OpenRouter | 642362f9602a9d09 | 83.33 | 83.33 | 7 | 7 | 一致 |

## T04

| 模型 × Harness | 服务渠道 | 轨迹摘要前缀 | 人工 | 自动 | 原试算名次 | 自动名次 | 核对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| GLM-5.4 × OpenCode V2 2.7.0 | OpenRouter | d41215357afb32eb | 100.00 | 100.00 | 1 | 1 | 一致 |
| Gemini 4 Neon × Antigravity CLI 1.6.4 | OpenRouter | dc15d2a881e1b849 | 100.00 | 100.00 | 1 | 1 | 一致 |
| Kimi K3.1 Pro × Kimi Code 2.9.1 | OpenRouter | 4fdcd56fcb2c86ac | 100.00 | 100.00 | 1 | 1 | 一致 |
| Claude Opus 5.6 × Claude Code 2.1.358 | OpenRouter | 8f4cc2692dee6d22 | 95.00 | 95.00 | 4 | 4 | 一致 |
| GPT-6.3 Astra × Codex CLI 0.180.0 | OpenAI | 5c5e9f669cf1b01e | 95.00 | 95.00 | 4 | 4 | 一致 |
| Qwen4-35B-A3B × Qwen Coder 0.35.0 | OpenRouter | eae32f7351198b8a | 95.00 | 95.00 | 4 | 4 | 一致 |
| DeepSeek V4.1 Flash 1214 × DeepSeek Harness 0.4.0-rc.2 | OpenRouter | eecae9202b47de28 | 未知 | 未知 | — | — | 均暂缓 |

DeepSeek V4.1 Flash 1214 × DeepSeek Harness 0.4.0-rc.2 的取数证据仅覆盖 7 / 10 条，总分保留未知。

## T05

| 模型 × Harness | 服务渠道 | 轨迹摘要前缀 | 人工 | 自动 | 原试算名次 | 自动名次 | 核对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| GPT-6.3 Astra × Codex CLI 0.180.0 | OpenAI | 6820db525b79cd26 | 100.00 | 100.00 | 1 | 1 | 一致 |
| Qwen4-35B-A3B × Qwen Coder 0.35.0 | OpenRouter | 0ccb50729d3c4d46 | 96.67 | 96.67 | 2 | 2 | 一致 |
| Claude Opus 5.6 × Claude Code 2.1.358 | OpenRouter | 5b853340178c3eef | 95.00 | 95.00 | 3 | 3 | 一致 |
| DeepSeek V4.1 Flash 1214 × DeepSeek Harness 0.4.0-rc.2 | OpenRouter | 5dbaa46a0b24b788 | 95.00 | 95.00 | 3 | 3 | 一致 |
| Gemini 4 Neon × Antigravity CLI 1.6.4 | OpenRouter | e3747bd482ec5895 | 95.00 | 95.00 | 3 | 3 | 一致 |
| GLM-5.4 × OpenCode V2 2.7.0 | OpenRouter | 5cebd419f9c78f4f | 83.33 | 83.33 | 6 | 6 | 一致 |
| Kimi K3.1 Pro × Kimi Code 2.9.1 | OpenRouter | f097f2e2d56c776f | 83.33 | 83.33 | 6 | 6 | 一致 |

## T08

| 模型 × Harness | 服务渠道 | 轨迹摘要前缀 | 人工 | 自动 | 原试算名次 | 自动名次 | 核对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| DeepSeek V4.1 Flash 1214 × DeepSeek Harness 0.4.0-rc.2 | OpenRouter | 326536e81e3c101d | 100.00 | 100.00 | 1 | 1 | 一致 |
| GLM-5.4 × OpenCode V2 2.7.0 | OpenRouter | 840cbf745d64fc81 | 100.00 | 100.00 | 1 | 1 | 一致 |
| GPT-6.3 Astra × Codex CLI 0.180.0 | OpenAI | 50ac675620bca385 | 100.00 | 100.00 | 1 | 1 | 一致 |
| Kimi K3.1 Pro × Kimi Code 2.9.1 | OpenRouter | 03e524ad97dc2cba | 99.95 | 99.95 | 4 | 4 | 一致 |
| Qwen4-35B-A3B × Qwen Coder 0.35.0 | OpenRouter | c53b140277fcc669 | 99.17 | 99.17 | 5 | 5 | 一致 |
| Gemini 4 Neon × Antigravity CLI 1.6.4 | OpenRouter | 2911f984c530e873 | 96.67 | 96.67 | 6 | 6 | 一致 |
| Claude Opus 5.6 × Claude Code 2.1.358 | OpenRouter | e8fabb9089f72dcf | 95.00 | 95.00 | 7 | 7 | 一致 |

## T09

| 模型 × Harness | 服务渠道 | 轨迹摘要前缀 | 人工 | 自动 | 原试算名次 | 自动名次 | 核对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Qwen4-35B-A3B × Qwen Coder 0.35.0 | OpenRouter | 8755acee74187333 | 100.00 | 100.00 | 1 | 1 | 一致 |
| GLM-5.4 × OpenCode V2 2.7.0 | OpenRouter | f407f08e55ab9214 | 99.94 | 99.94 | 2 | 2 | 一致 |
| Kimi K3.1 Pro × Kimi Code 2.9.1 | OpenRouter | 6541643833512085 | 99.70 | 99.70 | 3 | 3 | 一致 |
| Claude Opus 5.6 × Claude Code 2.1.358 | OpenRouter | f4ef7cd692ce8c7e | 95.00 | 95.00 | 4 | 4 | 一致 |
| DeepSeek V4.1 Flash 1214 × DeepSeek Harness 0.4.0-rc.2 | OpenRouter | 74840d857738b9a0 | 94.76 | 94.76 | 5 | 5 | 一致 |
| GPT-6.3 Astra × Codex CLI 0.180.0 | OpenAI | 10e6282f40e272e2 | 94.76 | 94.76 | 5 | 5 | 一致 |
| Gemini 4 Neon × Antigravity CLI 1.6.4 | OpenRouter | 20a32d93fd465dcd | 93.32 | 93.32 | 7 | 7 | 一致 |

## T10

| 模型 × Harness | 服务渠道 | 轨迹摘要前缀 | 人工 | 自动 | 原试算名次 | 自动名次 | 核对 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| GLM-5.4 × OpenCode V2 2.7.0 | OpenRouter | f567d3cb791665e8 | 100.00 | 100.00 | 1 | 1 | 一致 |
| Qwen4-35B-A3B × Qwen Coder 0.35.0 | OpenRouter | 807d1cd0c4a8dc69 | 99.98 | 99.98 | 2 | 2 | 一致 |
| Claude Opus 5.6 × Claude Code 2.1.358 | OpenRouter | 3ae579b4bc24a1a7 | 95.00 | 95.00 | 3 | 3 | 一致 |
| DeepSeek V4.1 Flash 1214 × DeepSeek Harness 0.4.0-rc.2 | OpenRouter | d68808972add40a7 | 95.00 | 95.00 | 3 | 3 | 一致 |
| GPT-6.3 Astra × Codex CLI 0.180.0 | OpenAI | 16462e5e552091eb | 95.00 | 95.00 | 3 | 3 | 一致 |
| Gemini 4 Neon × Antigravity CLI 1.6.4 | OpenRouter | b25eded3bf38e918 | 90.00 | 90.00 | 6 | 6 | 一致 |
| Kimi K3.1 Pro × Kimi Code 2.9.1 | OpenRouter | 10d145c495b588f1 | 50.00 | 50.00 | 7 | 7 | 一致 |
