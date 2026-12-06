# RFC-001：Sovereign Dual-Brain — 本地前置端云异构双脑与私有知识内化协作架构

- **版本**：v2.1（架构定稿版）
- **定位**：个人与企业通用的开源参考架构与可复用协议原型
- **核心范式**：本地前置主权网关 + 私有知识内化小模型（副驾驶）+ 轻量无损热库 + 云端通用大模型（标准 API）+ 本机 MCP 执行 + 外部 A2A v1.0 跨信任域协商

> [!IMPORTANT]
> 本架构的核心判断：在个人与企业私有数据长期沉淀的后期，单纯依赖外挂数据库（RAG）会面临索引膨胀、召回噪声与上下文窗口枯竭；而单纯依赖云端大模型又存在数据主权与隐性习惯流失。终局形态必然是**“通用智力在云端、私有知识内化在本地小模型、精确快变量留在轻量热库、跨主体动作通过 A2A 协议安全执行”**的异构协同体系。

---

## 1. 背景与核心设计原则

当前 Agent 落地存在三个互相拉扯的死结：
1. **纯云端 Agent**：推理最强，但个人/企业原始意图与私有数据在入口即暴露，且缺乏跨会话的深层隐性偏好。
2. **纯本地小模型**：数据不出端，但 7B–12B 模型的世界知识与复杂长程推理存在硬天花板。
3. **全量外挂 RAG**：把数年积灰的历史文档、行业常识、内部规范全塞进向量库，导致热存储膨胀、召回噪声激增、每次对话都要重复消耗大量 Context Token 解释背景。

本架构通过 **五条铁律** 化解上述矛盾：

| 设计原则 | 具体含义 | 解决的痛点 |
| --- | --- | --- |
| **1. 本地前置（Local-First）** | 人永远与本地/内网主权节点交互，由本地决定何时、以何种脱敏粒度求助云端 | 从源头守住意图主权，避免入口即泄漏 |
| **2. 有损语义内化 + 无损热库代谢** | 私有小模型权重承担“有损语义压缩”（长期经验、术语、风格、规律）；外挂库瘦身为“无损精确热库”（近期快变量、账本、合同条款、实体别名） | 给外挂数据库与 Context Window 减压，同时避免让权重背诵精确数字导致幻觉 |
| **3. 协议纵横三分** | 本地 ↔ 云端走**标准 LLM API**；本地 ↔ 内部工具走 **MCP**；本地 ↔ 外部/合作方 Agent 走 **A2A v1.0** | 消除单机端云套 A2A 的延迟与过度工程，将 A2A 聚焦于跨信任域多轮协商 |
| **4. 推理与微调职责解耦** | 工具调用与协议路由由**纯净基座 + JSON Schema 强约束解码**承担；**独立 LoRA** 专注风格、提示词优化与谈判话术 | 根治 7B–9B 小模型微调后的工具调用退化，并支持零样本开箱即用 |
| **5. 确定性安全护栏** | 高危写入与外部承诺绝不交由模型自行拍板，由代码级 Policy Gate 与人类意图签名强制拦截 | 抵御跨边界 *Confused Deputy* 与间接提示注入攻击 |

---

## 2. 整体架构与信任边界

```mermaid
flowchart TB
    User["用户 (个人 / 企业员工)"] --> Gateway["本地/企业私有主权网关 (Local-First Gateway)"]

    subgraph PrivateDomain["私有信任域 (个人工作站 或 企业内网 GPU 集群)"]
        Gateway --> Router["隐私三分级与端云路由 (L0 绝密 / L1 脱敏 / L2 公开)"]

        subgraph PrivateSLM["私有内化小模型层 (vLLM / llama.cpp)"]
            BaseSLM["纯净基座 + JSON Schema 强约束解码 (MCP/A2A 路由与脱敏)"]
            DomainSLM["私有知识内化模型 (CPT + 风格/提示词 LoRA)"]
        end

        Router --> PrivateSLM
        PrivateSLM <--> HotDB["轻量无损热库 (SQLite / PG+pgvector)"]

        PrivateSLM --> Policy["确定性 Policy Gate (Tier 0 / Tier 1 / Tier 2 + 意图绑定)"]
        Policy -->|"纵向: MCP (stdio/local)"| InternalTools["本地 / 企业内网工具 (日历 / 笔记 / ERP / CRM)"]
        Policy -->|"Tier 2 挂起审批"| Approval["本地人工确认与加密意图签名"]
        Approval --> Policy

        HotDB -.->|"周期性蒸馏归档: 热数据内化后冷备瘦身"| Trainer["PEFT / Unsloth 离线训练与四维门禁"]
        Trainer -.->|"原子切换软链接"| DomainSLM
    end

    PrivateSLM <-->|"三方协同信道: 标准 Cloud LLM API (上行优化 / 途中补料 / 下行还原)"| CloudLLM["云端前沿大模型 (高阶推理与规划)"]
    Policy -->|"横向: A2A v1.0 (跨信任域异步协商与执行)"| ExtAgent["外部合作方 / 商业服务 Agent"]
```

### 2.1 隐私三分级与自动路由策略

网关在接收用户请求后，按**确定性规则优先 + 小模型置信度兜底**执行三分级分流：

- **L0（绝密 / 全本地闭环）**：命中敏感标签、私人日程原因、财务/法务机密、未公开核心代码等。**严禁任何字节上云**，完全由本地内化小模型 + 本地 MCP 闭环完成。
- **L1（一般私有上下文 / 脱敏协同）**：需要云端前沿推理，但涉及个人/企业背景。由本地先执行实体别名化与敏感值剥离，通过标准 Cloud LLM API 发起**三方协同**，结果回传本地后再还原真实实体。
- **L2（公开 / 通用难题）**：无私有上下文的纯开放域推理或通用编程，直接路由至云端大模型 API 获取最低延迟。

---

## 3. 核心机制：三方对话协同与接口契约

当任务进入 L1 协同路径时，私有小模型作为**主权副驾驶（Sovereign Sidecar）**无缝参入人与云端大模型的对话，承担 **上行提示词优化**、**推理途中按需补料** 与 **下行本地落地** 三大职责。

```mermaid
sequenceDiagram
    participant U as 用户
    participant S as 私有小模型 (Sidecar)
    participant DB as 轻量热库 (HotDB)
    participant C as 云端前沿大模型 (API)
    participant E as 外部合作方 Agent (A2A)

    U->>S: 模糊口语指令 ("按老规矩把上周方案改给陈总，约下周聊")
    S->>DB: MCP 只读查询 (近期记录 + 别名映射 + 周三私事)
    DB-->>S: 返回精确热数据与实体别名 (陈总 -> Partner-Chen)
    S->>S: 结合权重内化常识，重写并脱敏 Prompt
    S->>C: 发送优化后的结构化脱敏 Prompt (Cloud LLM API)
    C-->>S: 途中回调: 请求补充私有细节 (如历史接口 QPS 阈值)
    S->>DB: 查精确指标并脱敏
    S-->>C: 返回最小必要脱敏细节 (Detail Provisioning)
    C-->>S: 返回高阶方案与精炼议程草案
    S->>S: 本地实体还原 + 风格 LoRA 改写
    S->>E: A2A v1.0 发起多轮时间/议题试探协商 (Tier 1 自动)
    E-->>S: 确认候选时间与附加议题
    S->>U: Policy Gate Tier 2 挂起: 展示变更 Diff 请求签名确认
    U-->>S: 微调措辞并签名放行
    S->>E: 发送 A2A 最终正式确认
    S->>DB: 写入本地日历/纪要 + 沉淀人工修订 Diff
```

### 3.1 契约 A：上行提示词优化器（`PromptOptimizer`）

将用户的极简自然语言，结合私有小模型内化常识与热库上下文，转化为高信噪比、已脱敏的结构化请求载荷。

```json
{
  "request_id": "req_20261207_001",
  "privacy_level": "L1_REDACTED",
  "optimized_prompt": "基于以下背景，为一次 30 分钟的跨团队架构联调评审设计精炼议程与待决策清单...",
  "injected_domain_context": [
    "背景规范：对方偏好先给结论与风险项，再展开技术细节，单次会议不超过 3 个核心议题。",
    "历史卡点：上周联调阻塞在鉴权超时与异步回调幂等性。"
  ],
  "redaction_map_ref": "local_session_map_9f2a",
  "allow_detail_callbacks": true,
  "max_callback_rounds": 2
}
```

### 3.2 契约 B：途中按需详细数据供给（`DetailProvider`）

云端大模型在推演中通过标准 Tool/Function Call 声明缺口，本地副驾驶按权限边界返回脱敏细节，避免一次性把海量私密文档倒给云端。

**云端回调请求（Cloud → Local Sidecar）：**
```json
{
  "callback_id": "cb_01",
  "needed_facts": [
    {
      "topic": "核心网关压测目标 QPS 与 SLA 约束",
      "granularity": "summary_metrics",
      "reason": "用于评估下周压测窗口是否需要对方提前扩容白名单"
    }
  ]
}
```

**本地脱敏响应（Local Sidecar → Cloud）：**
```json
{
  "callback_id": "cb_01",
  "status": "fulfilled",
  "provisions": [
    {
      "topic": "核心网关压测目标 QPS 与 SLA 约束",
      "source": "hot_db_exact",
      "content": "目标峰值 QPS 为 2,500，P99 延迟需 < 120ms；需合作方提前 1 个工作日开放测试环境白名单。",
      "redacted_entities": ["Partner-Chen-Env-IP"]
    }
  ]
}
```

> [!TIP]
> 若云端索要的数据命中 L0 绝密策略（例如内部财务底价或个人隐私行程原因），`DetailProvider` 直接返回 `{"status": "redacted_by_policy", "reason": "L0_RESTRICTED"}`，由云端在缺少该项的前提下给出条件分支方案，回到本地后再做最终决策。

---

## 4. 私有知识内化与热库代谢机制

### 4.1 个人与企业通用的三阶段演进

系统在数据层保持唯一真相源（Truth Source）与编译产物（Compiled Weights）分离，允许个人与企业沿同一代码底座平滑升级：

| 演进阶段 | 适用主体 | 私有小模型形态 | 起步数据量 | 热库（HotDB）定位 |
| --- | --- | --- | --- | --- |
| **Stage 1：零训练冷启动** | 新手个人 / 快速验证 | 纯净 7B–9B 基座 + JSON Schema 强约束解码 + 动态 Top-3 修订范文 Few-shot | **0 条** | 承担全部事实、偏好与案例检索 |
| **Stage 2：行为与副驾驶内化** | 重度个人 / 小团队 | 纯净基座（管工具/A2A）+ **独立 SFT/QLoRA**（管风格、提示词重写、谈判偏好） | **100–500 条**高质量修订/历史样本（每类子任务 ≥ 80 条） | 存全部事实与近期上下文，开始沉淀修订轨迹 |
| **Stage 3：深度领域知识内化** | 长期沉淀个人 / 企业级 | **CPT（增量预训练）+ SFT/LoRA**：将海量历史文档、SOP、术语与经验蒸馏进权重 | **数千至数万条**清洗语料（千万级 Token 起步） | **大幅瘦身**：已内化冷知识归档冷备，热库仅保留近 30–90 天快变量与精确账本 |

### 4.2 轻量热库四表核心结构（SQLite 单机版 / PG+pgvector 企业版）

1. `hot_memory_chunks`（+ FTS5/BM25 + 向量索引）：存近期快变量文档、精确指标、合同条款；附带 `sensitivity_level (L0/L1/L2)`、`lifecycle_state (hot / internalized_archived)`、`updated_at`。
2. `entity_aliases`：存确定性实体脱敏映射（`alias, real_value, category, auto_redact`），供 `Redactor` 双向替换。
3. `feedback_trajectories`：存标准 OpenAI `messages` 格式的修订轨迹（不含特定模型控制符），记录 `task_type`（`prompt_opt` / `style_draft` / `a2a_negotiate`）、`model_raw_output`、`user_accepted_output`、`edit_distance`。
4. `eval_golden_set`：永久锁定 30–50 条（企业版 100–200 条）人工审核难例，专供每次训练与基座换代的自动化验收。

### 4.3 防退化与基座换代四维门禁

为防止小模型内化后丧失指令遵循或发生隐私泄露，每次离线训练（全量从零重编，摒弃易漂移的连续增量续训）产出新权重后，必须通过自动化脚本的四维门禁方可原子切换软链接：

1. **结构合规率 ≥ 98%**：MCP `tool_calls` 与 A2A JSON 载荷经 Schema 校验通过（配合推理层 Grammar/JSON Schema 强约束解码兜底）。
2. **隐私零泄露（100%）**：出站文本经正则 + `entity_aliases` 扫描，零 L0 实体与未脱敏 L1 实体外泄。
3. **内化收益达标**：在 `eval_golden_set` 的提示词优化、领域常识召回与风格贴合度上，显著优于新基座零样本基线。
4. **通用能力无回退**：在未参与训练的通用逻辑/指令基准集上，准确率下降不超过 2%。

---

## 5. 安全模型：确定性 Policy Gate 与 A2A v1.0 边界

### 5.1 三级动作分级与意图绑定（Intent Binding）

| 权限级别 | 动作范围 | 执行策略 | 典型例子 |
| --- | --- | --- | --- |
| **Tier 0** | 只读检索、信息查询 | **自动放行**（强制经过出站隐私过滤器） | 查本地日历/笔记、向外部 Agent 询问公开服务报价 |
| **Tier 1** | 本地草稿、可逆变更、预设边界内的外部试探协商 | **规则白名单内自动执行**（带轮次与隐私上限） | 生成邮件草稿、与合作方 Agent 往返 2–3 轮敲定候选会议时段 |
| **Tier 2** | 外部正式承诺、资金交易、对外发信、高危本地/内网写入 | **强制挂起 + 本地弹窗 Diff + 加密意图哈希签名** | 正式确认会议并同步议程、下单付款、写入企业 ERP/删除文件 |

> [!WARNING]
> **防 *Confused Deputy* 与 *Agent Card 投毒***：
> 1. 所有外部 A2A Agent Card 必须通过 JWS 签名校验或本地白名单信任锚，其自然语言 `description` / `examples` 在进入本地小模型前必须经过入站指令净化（剥离角色覆盖与越权指令）。
> 2. Tier 2 放行凭证必须绑定本次待执行载荷的不可变哈希（Intent Hash）与短时效 Nonce，防止被劫持的中间流程复用静态 Token 越权执行。

### 5.2 标准对外 A2A v1.0 Agent Card 契约示例

对外暴露的 Agent Card 严格遵循 **Opaque Execution**，不泄露底层模型尺寸、热库结构或内网 MCP 工具清单：

```json
{
  "name": "Sovereign Personal / Enterprise Representative",
  "description": "个人或企业主权代理节点。支持跨主体日程与商务议程的多轮试探协商，正式承诺类动作需经由节点所有者二次确认。",
  "version": "1.0.0",
  "supportedInterfaces": [
    {
      "url": "https://agent.example.org/a2a",
      "protocolBinding": "JSONRPC",
      "protocolVersion": "1.0"
    }
  ],
  "capabilities": {
    "streaming": true,
    "pushNotifications": false,
    "stateTransitionHistory": true
  },
  "defaultInputModes": ["application/json"],
  "defaultOutputModes": ["application/json"],
  "securitySchemes": {
    "signedOAuth": {
      "httpAuthSecurityScheme": {
        "scheme": "Bearer"
      }
    }
  },
  "securityRequirements": [
    {
      "schemes": {
        "signedOAuth": {
          "list": []
        }
      }
    }
  ],
  "skills": [
    {
      "id": "schedule-and-agenda-negotiation",
      "name": "Schedule & Agenda Negotiation",
      "description": "接收合作方会议主题与候选时间窗口，在不暴露我方私人行程原因的前提下，完成最多 3 轮时间与议程对齐；最终落锁需触发 input-required 人工确认。",
      "tags": ["negotiation", "scheduling", "hitl-on-commit"],
      "inputModes": ["application/json"],
      "outputModes": ["application/json"],
      "examples": [
        "{\"topic\": \"Q4 架构联调评审\", \"proposed_slots\": [\"2026-12-10T10:00:00+08:00\"], \"duration_min\": 30}"
      ]
    }
  ]
}
```

---

## 6. 跨平台技术栈与参考仓库结构

面向 **Linux/NVIDIA + macOS** 全跨平台开源生态，不绑定单一厂商框架：

- **本地推理层**：`llama.cpp`（macOS / 消费级 GPU / CPU 混合）与 `vLLM`（Linux / NVIDIA 企业服务器），统一暴露 OpenAI 兼容端点，原生启用 **JSON Schema / GBNF 强约束解码** 与 **按请求 LoRA 挂载**。
- **离线内化训练层**：`Unsloth`（NVIDIA GPU 高速 QLoRA/CPT）与 `Hugging Face PEFT + TRL`（标准跨平台兜底）。
- **协议与存储层**：Python `a2a-sdk` (v1.0) + `mcp` (FastMCP) + `SQLite (FTS5 + sqlite-vec)` / `PostgreSQL + pgvector`。

```text
sovereign-dual-brain/
├── gateway/
│   ├── router.py              # 隐私三分级 (L0/L1/L2) + 规则与置信度混合路由
│   ├── redactor.py            # 确定性实体别名化脱敏与本地还原
│   ├── prompt_optimizer.py    # 【副驾驶】上行提示词重写与内化背景补全
│   ├── detail_provider.py     # 【副驾驶】云端推理途中按需回调补料网关
│   ├── policy_gate.py         # Tier 0/1/2 确定性护栏 + 意图哈希签名
│   └── orchestrator.py        # 本地前置主状态机
├── inference/
│   ├── local_client.py        # OpenAI 兼容本地客户端 (vLLM / llama.cpp + 强约束解码 + LoRA 路由)
│   └── cloud_client.py        # 可插拔云端前沿模型 API 客户端
├── protocols/
│   ├── a2a_client.py          # 对外 A2A v1.0 Client/Server + JWS 校验与防注入净化
│   └── mcp_host.py            # 本机/内网 FastMCP stdio 管理器
├── memory/
│   ├── store.py               # 轻量热库统一抽象 (SQLite 单机 / PG+pgvector 企业)
│   ├── fewshot.py             # Stage 1 动态 Top-3 历史修订范文检索器
│   └── archive_lifecycle.py   # 热库冷数据归档与瘦身代谢策略
├── training/
│   ├── cpt_prepare.py         # Stage 3 企业/个人长文档清洗与 CPT 语料切片
│   ├── export_dataset.py      # 导出提示词优化 / 风格 / 谈判标准 messages JSONL
│   ├── train_peft.py          # Unsloth / PEFT 离线训练脚本 (支持 CPT 与独立 LoRA)
│   └── eval_gate.py           # 四维自动化门禁验收与软链接原子切换
├── demo/
│   ├── partner_a2a_agent.py   # 模拟外部合作方 A2A v1.0 Server
│   └── seed_demo_data.py      # 预置脱敏商务/日程演示数据
└── configs/
    ├── routing_policy.yaml    # L0/L1/L2 规则与 Tier 0/1/2 权限声明
    └── models.yaml            # 本地推理、云端 API 与 LoRA 适配器配置
```

---

## 7. 旗舰 Reference Demo 与开源演进路线图

### 7.1 旗舰 Reference Demo 验收标准
以**“跨主体商务/日程协商闭环”**作为仓库根目录一键可跑的参考演示（`python -m demo.run_negotiation`），完整验证：
1. 本地 MCP 检索周三私事与过往沟通偏好（L0 零外发）；
2. 副驾驶将口语指令重写为结构化脱敏 Prompt 发给云端 API，并响应 1 次云端按需补料回调；
3. 本地还原并风格化后，通过 A2A v1.0 与 `partner_a2a_agent.py` 自动完成 2 轮时间与议题协商（Tier 1）；
4. 最终落锁前触发 Tier 2 本地 Diff 弹窗与签名确认，确认后写入本地日历/笔记并沉淀修订轨迹至 `feedback_trajectories`。

### 7.2 分阶段演进路线图

| 里程碑 | 交付目标 | 验证指标 |
| --- | --- | --- |
| **M0：骨架与双协议闭环** | 跑通 Local-First Gateway、SQLite 热库、FastMCP 本机工具、标准 Cloud API 与 `partner_a2a_agent` | 一键跑通旗舰 Demo；Tier 2 拦截与 L0 零外发单元测试 100% 通过 |
| **M1：副驾驶增强（Stage 1）** | 上线 `prompt_optimizer.py`、`detail_provider.py`、动态 Top-3 Few-shot 与 JSON Schema 强约束解码 | 零训练冷启动状态下，工具调用语法合规率 ≥ 99%，复杂任务一次命中率显著高于直连云端 |
| **M2：风格与行为内化（Stage 2）** | 上线 `export_dataset.py`、`train_peft.py`（Unsloth/PEFT）与四维 `eval_gate.py`，支持历史文档逆向构造冷启动样本 | 100–300 条样本编译独立 LoRA，风格贴合度优于零样本基线且工具调用零退化 |
| **M3：深度知识内化与企业扩展（Stage 3）** | 接入 PG+pgvector 适配器、CPT 语料清洗管线与 `archive_lifecycle.py` 热库瘦身机制 | 万级文档经 CPT+LoRA 内化后，热库索引体积显著缩减，领域问答与提示词补全延迟大幅降低 |
