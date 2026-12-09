# 实验结果

每次 `m2-server/scripts/run_batch.sh` 产生一个目录：

```text
results/<RUN>/
├── traces.jsonl     # 每行一条 Trace
├── summary.json     # outcome / verifier 计数、耗时、错误
└── meta.txt         # 日期、主机、GPU、模型/量化/后端、工单、预算
```

结果**提交到 git**，本地 `git pull` 后直接分析：

```bash
python data-module/tools/eval_agent.py \
  --traces deploy/results/<RUN>/traces.jsonl \
  --out data-module/eval/m2_<RUN>_metrics.json \
  --md data-module/eval/m2_<RUN>_report.md
```

## 已有运行

| 目录 | 内容 | 模型 | 说明 |
|------|------|------|------|
| `smoke/` | 1 条 | qwen2.5-coder:7b | 链路冒烟 |
| `pilot/` | 20 条 dev | 同上 | 首轮 pilot |
| `dev/` | 138 条 dev | 同上 | 首轮全量（旧 prompt） |

> 结果命名不要覆盖：新实验用新的 `RUN`，保留历史便于对比。
