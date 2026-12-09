# 实验记录（Experiment Log）

> **单一事实来源**：每次实验 = 一个新的 `E0x` 报告 + `results/<RUN>/` 原始轨迹。
> 不改历史报告；结论变化写新的 step。服务器端看本文件的“当前状态”和下一步命令即可。

## 当前状态

| 项 | 值 |
|----|----|
| 阶段 | M2 · W1（harness + 7B 基线） |
| 当前代码 | `m2.v4`（L4 表述修正：L4 是可解析答案，不是弃权场景） |
| 最新有效结果 | **E09 dev_v3（7B）**：覆盖 87%、生产 usage **0.674**、mode **0.891**、L4 0 |
| 最新诊断 | **E10 dev_v3_14b**：102 弃权（约 83 条 L4），因 prompt 冲突，非公平对比 |
| 中间版本（非最终） | E06 dev_v2、E07 test_premature |
| 污染警告 | `test_premature` 已提前跑过 test 集，**不能再当留出集** |
| **下一步** | **E11 dev_v4（7B，m2.v4）** → E12 dev_v4_14b |
| 模型决策 | E11/E12 同 prompt 对比后再定；E10 不作数 |

### 下一步命令（E11 / E12）

```bash
# 7B（E11）
cd m2-server
RUN=dev_v4 TICKETS=data/tickets_dev.jsonl MAX_TOOL_STEPS=6 \
MODEL=qwen2.5-coder:7b BACKEND=ollama BASE_URL=http://localhost:11434 \
bash scripts/run_batch.sh

# 14B（E12）
RUN=dev_v4_14b TICKETS=data/tickets_dev.jsonl MAX_TOOL_STEPS=6 \
MODEL=qwen2.5-coder:14b BACKEND=ollama BASE_URL=http://localhost:11434 \
MODEL_QUANT=q4_K_M bash scripts/run_batch.sh
```

判据：L4=0、usage ≥0.70、mode ≥0.85、覆盖 ≥0.80；两模型用同一 prompt（m2.v4）对比。

## 步骤索引

| Step | 状态 | 日期 | 问题 | 数据 | run 目录 | 关键结果 | 决策 |
|------|------|------|------|------|----------|----------|------|
| [E01](experiments/E01-smoke.md) | 完成 | 12-09 | 链路能否跑通 | 1 条 | `results/smoke/` | success 1，5.1s | 进入 E02 |
| [E02](experiments/E02-pilot1.md) | 完成 | 12-09 | 旧 prompt 20 条 | 20 dev | `results/pilot/` | 覆盖 65%，usage 0.111，L4 40% | 改 prompt → E04 |
| [E03](experiments/E03-dev1.md) | 完成 | 12-09 | 旧 prompt 全量基线 | 138 dev | `results/dev/` | 覆盖 53.6%，usage 0.259，L4 56.6% | 改 prompt |
| [E04](experiments/E04-pilot2.md) | 完成 | 12-09 | prompt v2 效果 | 20 dev | `results/pilot2/` | 覆盖 100%，usage 0.30，L4 50%，mode 0.30 | 加硬约束/归一化 → E05 |
| [E05](experiments/E05-pilot3.md) | **完成（有效）** | 12-09 | 硬约束+归一化 | 20 dev | `results/pilot3/` | 覆盖 95%，usage **0.80**，L4 **0**，mode 0.20 | 修 mode 可见性 → E08 |
| [E06](experiments/E06-dev-v2.md) | 完成（中间版本） | 12-09 | 扩到 138 | 138 dev | `results/dev_v2/` | 覆盖 89%，usage 0.489，L4 0，mode 0.426 | 不作为最终结果 |
| [E07](experiments/E07-test-premature.md) | 完成（污染） | 12-09 | 提前看 test | 162 test | `results/test_premature/` | 覆盖 86%，usage 0.451，L4 5/52 | 仅诊断；test 需重跑 |
| [E08](experiments/E08-pilot4.md) | **完成（有效）** | 12-09 | m2.v3 修正 mode | 20 dev | `results/pilot4/` | 覆盖 95%，usage **0.90**，L4 **0**；mode 守卫后 **1.00** | 进入 E09 |
| [E09](experiments/E09-dev-v3.md) | **完成（有效）** | 12-09 | 全量验收 | 138 dev | `results/dev_v3/` | 覆盖 87%，usage **0.674**，mode **0.891**，L4 **0** | 进入 E10 |
| [E10](experiments/E10-dev-v3-14b.md) | 完成（诊断，非公平） | 12-09 | 14B 消融 | 138 dev | `results/dev_v3_14b/` | 覆盖 26%，102 弃权（~83 L4） | 修 L4 表述 → E11/E12 |

## 如何新增一步

1. 复制 `experiments/E08-pilot4.md` 的模板，命名为 `E0x-<slug>.md`。
2. 填：问题、设置（模型/代码版本/数据）、命令、结果表、结论、决策、产物。
3. 在索引表加一行，并更新“当前状态”。
4. 结果目录用 `RUN=E0x-<slug>` 或现有命名，写进报告。

## 版本记录说明

- E01–E05 运行时 `meta.txt` 未记录 git commit；E05 的 `prompt_version` 仍写作 `m2.v0`（历史事实）。
- 从 m2.v3 起，`run_batch.sh` 的 `meta.txt` 记录 `git_commit` 与 `git_dirty_files`，
  Trace 里的 `prompt_version` 为 `m2.v3`。
