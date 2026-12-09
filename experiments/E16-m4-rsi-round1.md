# E16 — M4 W2：RSI Round 1（经验卡 + Playbook）

> **日期**：2026-12-09
> **问题**：从 M2 错误中蒸馏的经验卡/Playbook，经 Gate v2 后，能否在
> **RSI-heldout**（python-jose、jjwt）上改善事实判定，且不引入新的 L4 假阳性？
> **状态**：工程与 Gate 完成；**R1 模型运行待服务器执行**（本机无 Ollama/14B 显存）。

---

## 1. 设置

| 项 | 值 |
|----|----|
| R0 | `results/dev_v4_14b/` 的 RSI-heldout 子集（66 条：jose 25 + jjwt 41） |
| R0 prompt | m2.v4（trace 字段写作 m2.v3，是当时 `run_batch.sh` 默认标签；代码在 `a9e60c2` 已是 m2.v4） |
| R1 | m2.v5 + 已通过 Gate v2 的 3 张卡 + 2 个 Playbook |
| 模型 | `qwen2.5-coder:14b`（Ollama q4_K_M，4090 24G） |
| 预算 | 6 步工具 / ticket |
| 划分 | RSI-synth = pyjwt/python-rsa/python-ecdsa（合成）；RSI-heldout = jose/jjwt（对比） |
| 红线 | test_v1 不参与合成、门控或调参 |

资产（Gate v2 全通过）：

| artifact | 来源 | Gate 正例 | ΔFP seed | ΔFP held-out |
|----------|------|----------:|---------:|-------------:|
| `card_insufficient_evidence_investigate` | RSI-synth 5 条过度解析 | 5/5 | 0/120 | 0/2 |
| `card_tls_transport_usage` | 知识引导（指南 v0.13 / TLS） | 3/3 | 0/2 | 1/3 |
| `card_ssh_hostkey_signing_usage` | 知识引导（指南 v0.13 / RFC 4253） | 2/2 | 0/2 | 0/3 |
| `playbook_ssh_hostkey` | 知识引导 | 2/2 | 0/2 | 0/3 |
| `playbook_tls_hash` | 知识引导 | 3/3 | 0/2 | 1/3 |

> TLS 卡在 held-out 的 1 次触发来自“注释里写了 TLS、实际是配置校验和”的压力样本。
> 这是已知边界：卡片按文本线索匹配，无法区分注释与代码；只报告，不作为拒绝依据。

## 2. R0 结果（已计算）

`results/m4_r0_heldout/`（66 条，生产 42、L4 24）：

| 指标 | 值 |
|------|----|
| 生产覆盖（Resolved+Verified） | 39/42 = **92.9%** |
| usage（覆盖生产） | 0.667 |
| usage（全部生产，弃权算错） | **0.619** |
| 元组（全部生产） | 0.452 |
| **充分性判定准确率** | **0.381** |
| 过度解析（Insufficient→Resolved） | **26**（占 Insufficient 89.7%） |
| 欠解析（Complete→Abstain/Fail） | 3 |
| L4 假阳性 | 0/24 |
| 工具步数均值 | 0.0 |

结论：R0 在 heldout 上“几乎全部作答、零工具步”，但 29 条 Insufficient 中有 26 条被
硬答；usage 错误集中在 `Unknown→Token_Signing`、`Data_At_Rest→Data_In_Transit`。

## 3. 离线卡诊断（不是 R1）

对 R0 轨迹套用卡的适用谓词（`rsi.card_eval`）：

| 集 | 过度解析卡触发 | 其中 Insufficient | 其中 Complete（潜在误报） |
|----|---------------:|------------------:|--------------------------:|
| RSI-synth | 5 | 5 | 0 |
| RSI-heldout | 21 | 18 | 3 |

TLS/SSH 卡在 RSI-heldout 触发 0（heldout 没有 TLS 握手或 SSH 主机密钥站点）。
这说明 **R1 在 heldout 上的主要变量是过度解析卡**；TLS/SSH 卡的收益要在
test_v1（最终报告）或新领域 dev 上才看得到。

## 4. R1 运行（待服务器）

```bash
cd deploy/m2-server
VARIANT=r1_all MODEL=qwen2.5-coder:14b BACKEND=ollama \
BASE_URL=http://localhost:11434 bash scripts/run_rsi_r1.sh
```

消融：`VARIANT=r1_card`、`VARIANT=r0_v5`。

回传后：

```bash
python data-module/tools/m4_round_compare.py \
  --r0 deploy/results/m4_r0_heldout/traces.jsonl \
  --r1 deploy/results/m4_r1_all/traces.jsonl \
  --labels "data-module/annotations/pilot/adjudicated_real_batch*.jsonl" \
  --tickets deploy/m2-server/data/tickets_rsi_heldout.jsonl \
  --repos unseen_python_jose,unseen_jjwt \
  --out data-module/eval/m4_round1_heldout.json \
  --md data-module/eval/m4_round1_heldout.md
```

## 5. 判读规则

- 主指标：`field_accuracy_all_prod.usage_context`（弃权算错，防止“多弃权刷覆盖”）；
- 辅指标：`sufficiency_accuracy`（Resolved/Abstain 是否与标签 fact_status 一致）、
  `over_resolution`、`coverage_prod`、`tool_steps_mean`；
- 通过线（W2 增补）：usage 全部生产 **+3 绝对点**，或 tool steps **−20%**，
  或充分性判定 **+10 绝对点**；
- L4 假阳性不得增加（seed）；heldout 只报告。

## 6. 结论

- Gate v2 已能对卡/Playbook 做真实适用性评估（正例、seed 负例、held-out），
  3 卡 + 2 Playbook 全部通过；
- R0 的核心问题被量化：heldout 充分性判定仅 0.381，过度解析 26/29；
- R1 尚未运行，**不能声称增益**；E16 在服务器回传后补 R1 列与消融。

## 7. 产物

- 资产：`data-module/distilled/experience_cards.jsonl`、`playbooks.jsonl`、`gate_records.jsonl`
- Gate 报告：`data-module/eval/m4_w2_gate_report.{json,md}`
- 卡诊断：`data-module/eval/m4_w2_card_diag_rsi_{synth,heldout}.{json,md}`
- R0 子集：`deploy/results/m4_r0_heldout/`
- R0/R1 报告：`data-module/eval/m4_round1_heldout.{json,md}`（当前只有 R0）
- 服务器入口：`deploy/m2-server/scripts/run_rsi_r1.sh`
