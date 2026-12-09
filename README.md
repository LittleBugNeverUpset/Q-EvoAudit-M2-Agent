# Q-EvoAudit · M2 Agent 部署仓库

这个仓库只做一件事：把 **M2 核验 Agent 的代码** 和 **它跑出来的实验结果** 放到同一棵
git 树里，让本地与服务器通过 `git pull/push` 同步，不再手工拷文件。

主研究工作区（数据、标注、论文材料）不在这里；本仓库是 `deploy/m2-server` 的独立副本。

## 当前状态（先看这里）

| 项 | 值 |
|----|----|
| 当前步骤 | **E09 dev_v3 已完成**：覆盖 87%、usage 0.674、mode 0.891、L4 0（全部验收线通过） |
| 当前代码 | m2.v3（L4 硬约束 + mode 归一化 + mode 可见性修正） |
| 下一步 | **E10 dev_v3_14b**：Ollama 14B（q4_K_M）消融（同一批 138 条） |
| 完整记录 | [EXPERIMENTS.md](EXPERIMENTS.md)（每步一份报告 + 原始结果目录） |
| 污染警告 | `results/test_premature/` 是提前跑的 test，**不能再当留出集** |

## 目录

```text
deploy/
├── m2-server/                 # 代码：可直接在服务器上跑
│   ├── m2agent/               # runner / tools / verifier / model 适配器 / CLI
│   ├── data/                  # repos.yaml + 三份工单（dev/test/all）
│   ├── scripts/               # fetch_repos.py / run_batch.sh / smoke.sh
│   ├── tests/                 # DummyModel 冒烟测试（5 个，无需 GPU）
│   ├── requirements.txt
│   ├── pyproject.toml
│   └── README.md              # 安装、起模型、跑批、下一步
└── results/                   # 结果：按 run 分目录，git 跟踪
    ├── smoke/                 # 1 条冒烟
    ├── pilot/                 # 首轮 20 条
    ├── dev/                   # 首轮 138 条（7B + 旧 prompt）
    └── <RUN>/                 # 以后每次实验：traces.jsonl + summary.json + meta.txt
```

**原则**：代码在 `m2-server/`，产物在 `results/<RUN>/`；`repos/`、`.venv/`、缓存不进 git。

## Git 同步流程

```bash
# 本地：改代码
cd deploy
git add -A && git commit -m "m2: prompt fix" && git push

# 服务器：拉代码 → 跑实验
cd deploy
git pull
cd m2-server
RUN=pilot2 LIMIT=20 MAX_TOOL_STEPS=6 TICKETS=data/tickets_dev.jsonl \
MODEL=qwen2.5-coder:7b BACKEND=ollama BASE_URL=http://localhost:11434 \
bash scripts/run_batch.sh          # 结果写到 ../results/pilot2/
cd ..
git add results/pilot2 && git commit -m "results: pilot2" && git push

# 本地：拉结果 → 分析
cd deploy && git pull
cd ..
python data-module/tools/eval_agent.py \
  --traces deploy/results/pilot2/traces.jsonl \
  --out data-module/eval/m2_pilot2_metrics.json \
  --md data-module/eval/m2_pilot2_report.md
```

- 不要在服务器上 `git add repos/`：仓库由 `python m2-server/scripts/fetch_repos.py` 就地克隆，
  已在 `.gitignore` 中排除。
- 模型权重不在仓库里；服务器用 Ollama 本地加载。

## 结果索引

| run | 日期 | 模型 | 内容 | 备注 |
|-----|------|------|------|------|
| smoke | 2026-12-09 | qwen2.5-coder:7b (ollama q4) | 1 条 | 链路通 |
| pilot | 2026-12-09 | 同上 | 20 条 dev | 首轮 |
| dev | 2026-12-09 | 同上 | 138 条 dev | 旧 prompt：覆盖 53.6%，生产 usage 0.259，L4 误报 56.6% |

每次运行的 `meta.txt` 记录模型/量化/GPU/命令参数；`summary.json` 记录 outcome 计数。

## 下一步（完整 runbook 见 m2-server/README.md §11；记录见 EXPERIMENTS.md）

1. **同步代码**：本地 `git add -A && commit && push`；服务器 `git pull`，`pytest tests` 应 5 passed。
2. **E10 dev_v3_14b**：`ollama pull qwen2.5-coder:14b`，同一批 138 条，结果进 `results/dev_v3_14b/`。
   判据：L4=0、usage ≥0.70、mode ≥0.85、覆盖 ≥0.80，并与 E09（7B）对比。
3. **14B 更优** → 论文主结果用 14B，7B 作小模型对照；无明显提升 → 转 M3 接口与错误分析。
4. **test 集**：`test_premature` 已污染，不能当留出集；prompt 冻结后另起 `test_v1` 跑一次。
5. 每次实验：服务器 commit `results/<RUN>/` → push；本地 pull 后跑 `eval_agent.py`。
