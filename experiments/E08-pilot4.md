# E08 — Pilot4：m2.v3 mode 可见性（计划）

> **状态**：计划（未运行）　**日期**：待跑
> **记录规则**：每次实验新增一份，不要改历史文件；结论变化写新 step。

## 问题

修正 mode 过度推断后，20 条能否同时满足 usage ≥0.5 与 mode ≥0.8。

## 设置

- 模型同上；同一批 20 条
- 代码：m2.v3（PROMPT_VERSION=m2.v3，mode 仅在可见时填）
- meta 会记录 `git_commit` / `git_dirty_files`

## 命令

```bash
RUN=pilot4 LIMIT=20 MAX_TOOL_STEPS=6 TICKETS=data/tickets_dev.jsonl \
MODEL=qwen2.5-coder:7b BACKEND=ollama BASE_URL=http://localhost:11434 \
bash scripts/run_batch.sh
```

## 结果

| 指标 | 通过线 |
|------|-------:|
| L4 误报 | 0 |
| schema error | 0 |
| 生产 usage | ≥ 0.50 |
| 生产 mode | ≥ 0.80 |
| 覆盖 | ≥ 0.75 |

## 结论

运行后填写。

## 决策 / 下一步

- 通过 → E09 dev_v3（138 条，m2.v3）。
- usage <0.5 或 mode <0.8 → 先查运行版本（meta git_commit），再决定 14B（E10 pilot4_14b）。

## 产物

- 待生成：`results/pilot4/`
