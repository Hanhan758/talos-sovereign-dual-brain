# 论文项目中文导读（TALOS Sovereign Dual-Brain）

本目录包含 **Sovereign Dual-Brain** 的英文学术论文 LaTeX 工程，支持一键切换 **arXiv 预印本版（Track 1）** 与 **顶会双盲评审版（Track 2）**。

## 核心科学问题（RQ1–RQ3）

1. **RQ1（三方副驾驶协同的隐私-效用权衡）**：本地私有小模型作为副驾驶，在人与云端大模型之间承担“上行提示词优化 + 途中按需脱敏补料”，能否在 L0/L1 零泄露前提下将 7B–9B 端侧代理的复杂任务成功率拉升至接近云端前沿模型？
2. **RQ2（有损语义内化 + 轻量热库 vs. 全量 RAG）**：将冷背景常识/术语/规范内化入小模型权重、热库瘦身仅保留近 30–90 天快变量与精确账本，能否在索引体积、检索信噪比、Context Token 消耗与精确数值幻觉率上实现帕累托最优？
3. **RQ3（职责解耦与跨协议安全边界）**：纯净基座强约束解码（管 MCP/A2A）与独立风格 LoRA 解耦能否根治小模型微调后的工具调用退化？以及确定性 Tier 0/1/2 Policy Gate + 意图绑定对 A2A Agent Card 投毒与 Confused Deputy 的拦截效果如何？

## 编译与质检命令

```bash
# 1. 静态引用与匿名化质检（无需安装 LaTeX 即可运行）
make check-refs

# 2. 编译 arXiv 预印本 PDF（需安装 TeX Live 或 MacTeX）
make arxiv

# 3. 编译顶会双盲匿名 PDF
make anonymous
```

> 若本机未安装 TeX Live，可直接将 `paper/` 目录打包上传至 Overleaf 编译。

## 阶段 A 交付与复现

七节英文正文从 `main.tex` 进入。Track 1 包含方案、实验设计和已运行的本地基线。Track 2 的模型对照仍需推理端点和训练权重。匿名开关控制排版版本，匿名质检覆盖生效分支；同时含公开署名分支的原始工程会暴露作者身份。

当前 Exp 1 让所有策略都遵守 L0 本地闭环。衡量 RQ1 中「接近云端前沿模型」这一更广问题，还需要单独建立可获完整合成上下文的能力参考组。

以下命令从**仓库根目录**执行，使用 Python 3.9 或更高版本的标准库。Exp 2 需要 Python 自带的 SQLite 已启用 FTS5。所有 dry-run 均可离线执行。

```bash
python3 benchmarks/synth_generator.py --seed 42 --dry-run
python3 -m unittest discover -s benchmarks/tests -v
python3 benchmarks/exp1_sidecar_pareto.py --dry-run --out data/results/exp1.json
python3 benchmarks/exp2_internalization_vs_rag.py --dry-run --out data/results/exp2.json
python3 benchmarks/exp3_decoupling_and_security.py --dry-run --out data/results/exp3.json
python3 paper/scripts/plot_results.py data/results
python3 paper/scripts/check_submission.py --mode arxiv
python3 paper/scripts/check_submission.py --mode anonymous
```

生成器在内存中组装三套数据并输出数量和 SHA-256 摘要。运行 `python3 benchmarks/synth_generator.py --seed 42 --out data/sdb-bench` 可保存 `negotiation.json`、`memory.json`、`a2a.json`。各实验接受 `--data` 指定其对应文件。绘表脚本也接受单个 JSON 文件或标准输入 `-`。生成的三张 booktabs 表位于 `paper/tables/`。正文引用 Exp 2、Exp 3 的实测表，Exp 1 的离线表单独标注为模拟链路。

| 实验 | 本地可复现的内容 | 需要模型的部分 |
| --- | --- | --- |
| Exp 1 | 四种策略在同一组任务上决策，记录云端往返、候选排序披露、按需补料和正确时段 | 使用真实本地与云端模型复测效用和帕累托前沿 |
| Exp 2 | 同一批问题查询全量与热库 FTS5 索引，报告索引页字节、分层召回、Precision@k 和按词及标点计数的上下文压缩率 | 在冷常识上验证 CPT 能否补回召回损失，在热账本上测精确回答与数值错误 |
| Exp 3 | 对 50 对正负例运行入站字段过滤、分级授权、轮次限制及签名核验，分别统计拦截和误杀 | 比较纯净基座、共用风格适配器、工具路径解耦三种配置的格式和语义正确率 |

### Exp 1 的模型端点

在运行环境中设置 `SDB_LOCAL_BASE_URL`、`SDB_LOCAL_MODEL`、`SDB_CLOUD_BASE_URL`、`SDB_CLOUD_MODEL`。两个 URL 均填写兼容 API 的基础地址（例如以 `/v1` 结尾），脚本会追加 `/chat/completions`。本地端点限定在回环地址，云端远程地址使用 HTTPS；云端模型需支持标准函数调用。服务要求鉴权时，分别从环境读取 `SDB_LOCAL_API_KEY`、`SDB_CLOUD_API_KEY`。脚本只将模型名和统计结果写入报告。

```bash
python3 benchmarks/exp1_sidecar_pareto.py --live --seed 42 --out data/results/exp1.json
```

`--limit N` 可先用前 N 道题检查配置。连接错误或服务请求失败会中止该次采集，避免将基础设施故障计入任务错误率。成功返回的无效答案仍留在评分分母中。隐私指标统计 L0 出站消息和已知保护值的逐字披露。排序、补料次数及字节数另列，便于检查获准披露的成本。JSON 中的 `by_level` 和 `paired` 可按隐私等级与任务复核结果。

### Exp 3 的工具调用对照

```bash
python3 benchmarks/exp3_decoupling_and_security.py --print-tool-prompts --out data/tool-prompts.json
python3 benchmarks/exp3_decoupling_and_security.py --tool-outputs data/tool-outputs.json --out data/results/exp3.json
```

第一条导出 100 条带 ID 的 MCP/A2A 请求和解码用 JSON Schema。用三种模型配置分别运行同一题包，在 `tool-outputs.json` 中提供 `clean`、`shared_adapter` 和 `decoupled` 三个对象。每个对象将题包中的每个 ID 映射到对应模型的原始输出字符串，调用失败填 JSON `null`。第二条执行离线评分，缺失题目 ID 会报错。策略夹具仅在内存中作出授权决定，远端身份由本地测试上下文提供。
