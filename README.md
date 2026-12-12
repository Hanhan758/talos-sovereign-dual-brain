<p align="left">
  <img src="assets/brand/talos-lockup-horizontal.svg" alt="TALOS" height="36" />
</p>

# TALOS Sovereign Dual-Brain

本地前置端云异构双脑与私有知识内化协作架构（个人与企业通用开源参考原型）。

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE) [![Status](https://img.shields.io/badge/Status-RFC%20v2.1%20Published-informational.svg)](docs/RFC-001-sovereign-dual-brain.md) [![Protocol](https://img.shields.io/badge/Protocols-MCP%20%2B%20A2A%20v1.0-brightgreen.svg)](docs/RFC-001-sovereign-dual-brain.md)

## 核心理念

在个人与企业私有数据长期积累后，单一路径各有局限：仅靠云端大模型会失去数据主权与长期隐性习惯；仅靠外挂检索（RAG）面临索引膨胀、召回噪声与上下文窗口受限；仅靠本地小模型则受限于通用推理上限。

TALOS Sovereign Dual-Brain 采用分层解耦架构：

- **云端前沿大模型**：负责世界知识与高阶复杂推理，不接触原始私有数据，不持有本地执行权限。
- **本地/企业私有内化小模型（主权副驾驶 / Sovereign Sidecar）**：通过持续内化（CPT 与独立 LoRA）形成私有数据的有损语义压缩体，在人与云端模型对话过程中承担上行提示词优化、推理途中按需补料与下行本地还原。
- **轻量热库（HotDB）**：仅保存近期快变量、精确账本、实体脱敏词典与修订轨迹；冷背景知识周期性代谢入模型权重，降低外挂检索负担。
- **三向协议分工与安全门禁**：本地与云端使用标准 LLM API（避免额外协议延迟）；本地与本机或内网工具使用 MCP；本地与外部合作方或商业 Agent 使用 A2A v1.0（处理跨信任域多轮协商与执行）；所有动作均受代码级 Policy Gate（Tier 0/1/2 与意图绑定）约束。

## 整体架构

```mermaid
flowchart TB
    User["用户 (个人 / 企业员工)"] --> Gateway["本地/企业私有主权网关 (Local-First Gateway)"]

    subgraph PrivateDomain["私有信任域 (Linux/NVIDIA 或 macOS)"]
        Gateway --> Router["隐私三分级路由 (L0 绝密 / L1 脱敏 / L2 公开)"]
        Router --> PrivateSLM["私有内化小模型层 (vLLM / llama.cpp)\n纯净基座 + JSON Schema 强约束解码\n独立知识/风格内化 LoRA"]
        PrivateSLM <--> HotDB["轻量无损热库 (SQLite / PG+pgvector)"]
        PrivateSLM --> Policy["确定性 Policy Gate (Tier 0 / Tier 1 / Tier 2 + 意图绑定)"]
        Policy -->|"纵向: MCP"| InternalTools["本机 / 企业内网工具 (日历 / 笔记 / ERP / CRM)"]
        Policy -->|"Tier 2 挂起审批"| Approval["人工确认与加密意图签名"]
        Approval --> Policy
        HotDB -.->|"周期性内化与热库瘦身"| Trainer["PEFT / Unsloth 离线训练与四维门禁"]
        Trainer -.-> PrivateSLM
    end

    PrivateSLM <-->|"三方协同: 标准 Cloud LLM API\n(提示词优化 / 途中补料 / 本地还原)"| CloudLLM["云端前沿大模型"]
    Policy -->|"横向: A2A v1.0\n(跨信任域异步协商与执行)"| ExtAgent["外部合作方 / 商业服务 Agent"]
```

## 文档与契约入口

| 文件 | 说明 |
| :--- | :--- |
| [docs/RFC-001-sovereign-dual-brain.md](docs/RFC-001-sovereign-dual-brain.md) | 架构白皮书 / RFC-001（v2.1）：设计原则、三方对话时序与 JSON 契约、知识内化与热库代谢、安全模型及路线图 |
| [paper/sovereign-dual-brain-arxiv.pdf](paper/sovereign-dual-brain-arxiv.pdf) | 学术论文预印本 PDF（Track 1）；LaTeX 源码与中文导读见 [paper/README_ZH.md](paper/README_ZH.md) |
| [benchmarks/](benchmarks/) | SDB-Bench 开源评测套件：零依赖合成数据生成器、3 组对照实验框架（Exp 1–3）与 13 项单元测试 |
| [`configs/agent-card.example.json`](configs/agent-card.example.json) | 符合 A2A v1.0 规范的对外主权代理 Agent Card 契约示例 |
| [configs/routing-policy.example.yaml](configs/routing-policy.example.yaml) | 隐私三分级（L0/L1/L2）与动作护栏（Tier 0/1/2）策略声明示例 |

## 跨平台技术栈

- **本地推理后端**：`vLLM`（Linux / NVIDIA）与 `llama.cpp`（macOS / 消费级硬件），统一 OpenAI 兼容接口，支持原生 JSON Schema / GBNF 强约束解码与动态 LoRA 路由。
- **离线内化训练**：`Unsloth` 与 `Hugging Face PEFT + TRL`（支持 Stage 2 独立风格/副驾驶 LoRA 与 Stage 3 CPT 领域知识内化）。
- **协议与存储**：Python `a2a-sdk`（v1.0）、`mcp`（FastMCP）、`SQLite (FTS5 + sqlite-vec)` 与 `PostgreSQL + pgvector`。

## 开源演进路线图

- **Milestone 0（下一阶段）**：搭建 Local-First Gateway、SQLite 热库、FastMCP、标准 Cloud API 与模拟外部合作方 A2A Agent，跑通「跨主体商务/日程协商」演示案例。
- **Milestone 1（Stage 1 零训练冷启动）**：实现副驾驶 `PromptOptimizer`、`DetailProvider`、动态 Top-3 Few-shot 与 JSON Schema 强约束解码。
- **Milestone 2（Stage 2 风格与行为内化）**：实现 PEFT / Unsloth 离线训练管线与四维门禁验收，支持基于 100–300 条修订样本编译独立风格 LoRA。
- **Milestone 3（Stage 3 企业级深度内化）**：扩展 PG + pgvector 适配器、CPT 长文档清洗切片管线与热库冷数据代谢机制。

## 许可协议

本项目采用 [Apache License 2.0](LICENSE) 开源许可协议。
