# Q-EvoAudit · M2 Agent 部署仓库

这个仓库只做一件事：把 **M2 核验 Agent 的代码** 和 **它跑出来的实验结果** 放到同一棵
git 树里，让本地与服务器通过 `git pull/push` 同步，不再手工拷文件。

主研究工作区（数据、标注、论文材料）不在这里；本仓库是 `deploy/m2-server` 的独立副本。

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
MODEL=Qwen/Qwen2.5-Coder-7B-Instruct \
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
- 模型权重不在仓库里；服务器本地加载（vLLM/Ollama）。

## 结果索引

| run | 日期 | 模型 | 内容 | 备注 |
|-----|------|------|------|------|
| smoke | 2026-12-09 | qwen2.5-coder:7b (ollama q4) | 1 条 | 链路通 |
| pilot | 2026-12-09 | 同上 | 20 条 dev | 首轮 |
| dev | 2026-12-09 | 同上 | 138 条 dev | 旧 prompt：覆盖 53.6%，生产 usage 0.259，L4 误报 56.6% |

每次运行的 `meta.txt` 记录模型/量化/GPU/命令参数；`summary.json` 记录 outcome 计数。

## 下一步（详细命令见 m2-server/README.md §11）

1. **同步修正**：`git pull` 拿到新的 `runner.py`（带 difficulty/l4_subtype、枚举与别名提示）
   和 `run_batch.sh`（支持 `MAX_TOOL_STEPS`）。
2. **pilot2**：20 条 dev、6 步，结果放 `results/pilot2/`；看 L4 误报是否 <20%、
   schema error 是否降到个位数、生产覆盖是否上升。
3. **dev 全量**：pilot2 达标后跑 138 条（`RUN=dev_v2`）。
4. **模型决策**：usage 仍 <0.5 就换 14B AWQ。
5. **test 集**：prompt 冻结前不跑（162 条，只跑一次）。

## 相关文档（主工作区）

- M2 计划：`docs/plans/M2-plan.md`
- 首轮结果分析：`docs/analysis/m2-w1-results.md`
- 评测工具：`data-module/tools/eval_agent.py`
