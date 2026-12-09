# M2 Agent — 服务器运行版

本地小模型（7B/14B）驱动的密码迁移核验 Agent。**推理在自己机器的模型服务里跑，
本目录只是客户端 + 工具 + 证据校验**；代码不离开内网。

> 来源：从主仓库 `system-module/agent/` 与 `data-module/schemas/` 打包（2026-12-09，freeze v2.1）。
> 与主仓库的差异：去掉了 monorepo 的相对路径，新增 vLLM/Ollama 适配器与批量 CLI。

## 目录

```text
deploy/                        # git 仓库根
├── m2-server/                 # 代码（本地 / 服务器同一份，git 同步）
│   ├── m2agent/
│   │   ├── runner.py          # ticket → 模型 ↔ 工具 → JSON → Verifier → Trace
│   │   ├── tools.py           # 5 个只读工具
│   │   ├── evidence_verifier.py
│   │   ├── models.py          # vLLM / Ollama 适配器 + DummyModel
│   │   ├── cli.py
│   │   └── schemas/
│   ├── data/                  # 工单与仓库清单（代码的一部分）
│   ├── scripts/
│   ├── tests/
│   ├── requirements.txt
│   └── pyproject.toml
└── results/                   # 实验结果（按 run 分目录，git 跟踪）
    ├── smoke/{traces.jsonl}
    ├── pilot/{traces.jsonl, summary.json, meta.txt}
    └── dev/{traces.jsonl, summary.json, meta.txt}
```

> 代码与结果分离：`m2-server/` 只放可执行代码与工单；所有运行产物写到 `../results/<RUN>/`。
> `repos/`、`.venv/`、`__pycache__/` 不进入 git。

## 1. 环境

- Python ≥ 3.10
- 模型服务二选一：
  - **vLLM**（推荐，支持 JSON Schema 约束解码）：`pip install vllm`
  - **Ollama**：本机装 Ollama，`ollama pull qwen2.5-coder:7b`
- 显存参考：7B fp16 ≈ 16GB；7B AWQ/4bit ≈ 6–8GB；14B fp16 ≈ 28GB；14B 4bit ≈ 9–11GB。

```bash
cd m2-server
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# 可选：pip install -e .   （安装 m2-agent 命令与 dev 依赖用 pip install -e ".[dev]"）
```

## 2. 启动模型服务

vLLM（OpenAI 兼容，端口 8000）：

```bash
vllm serve Qwen/Qwen2.5-Coder-7B-Instruct \
  --port 8000 --max-model-len 16384 \
  --guided-decoding-backend outlines
```

Ollama（端口 11434）：

```bash
ollama serve
ollama pull qwen2.5-coder:7b
```

> 约束解码：vLLM 较新版本支持 `response_format=json_schema`；若服务返回 400，
> 客户端会自动降级为 `json_object` 再重试一次。也可用 `--json-mode object|none` 手动指定。

### 单卡 4090 24G 跑 14B

14B 的 fp16 权重约 28GB，24G 放不下；用 **4-bit AWQ/GPTQ** 权重即可：

```bash
vllm serve Qwen/Qwen2.5-Coder-14B-Instruct-AWQ   --port 8000 --max-model-len 8192   --gpu-memory-utilization 0.90 --quantization awq   --guided-decoding-backend outlines
```

显存估算（14B）：

| 精度 | 权重 | 8k 上下文 KV + 激活 | 结论 |
|------|-----:|--------------------:|------|
| fp16 | ~28 GB | — | 放不下 |
| 8-bit | ~14 GB | ~3–5 GB | 8k 可跑，16k 偏紧 |
| 4-bit（AWQ/GPTQ） | ~8.5 GB | ~3–5 GB | 8k/16k 都宽裕 |

本任务的 prompt 很短（系统提示 + 工单 + 窗口 ≈ 1.5–2k tokens，工具观察再加几百），
**8k 上下文足够**，不需要 32k。批量 300 条在 4090 上大约 1–3 小时（取决于输出长度）。

## 3. 准备仓库（按 pin 克隆）

```bash
python scripts/fetch_repos.py --only seed_pyjwt          # 冒烟只取一个
python scripts/fetch_repos.py                            # 全部 13 个（约 100MB）
```

脚本会 `git clone` 后 `checkout` 到 `data/repos.yaml` 里的 commit，并核对 HEAD。
仓库放在 `repos/<repo_id>/`。

## 4. 冒烟（1 条）

```bash
# 结果写到 ../results/smoke/
RUN=smoke LIMIT=1 TICKETS=data/tickets_sample.jsonl MODEL=Qwen/Qwen2.5-Coder-7B-Instruct bash scripts/run_batch.sh
```

或 `BASE_URL=... MODEL=... bash scripts/smoke.sh`（默认输出 `../results/smoke/traces.jsonl`）。

## 5. 批量运行

所有运行都通过 `scripts/run_batch.sh`，结果自动落到 `../results/<RUN>/`：

```bash
RUN=dev_full TICKETS=data/tickets_dev.jsonl MODEL=Qwen/Qwen2.5-Coder-14B-Instruct-AWQ MAX_TOOL_STEPS=6 bash scripts/run_batch.sh
```

每次运行生成：

| 文件 | 内容 |
|------|------|
| `traces.jsonl` | 每条 ticket 一条 Trace（工具步骤、结论、证据、Verifier、outcome） |
| `summary.json` | outcome/verifier 计数、错误列表、耗时 |
| `meta.txt` | 日期、主机、GPU、模型/量化/后端、工单文件、预算 |

可用环境变量：`TICKETS`、`RUN`、`RESULTS_DIR`、`OUT`、`MODEL`、`BASE_URL`、`BACKEND`、
`MAX_TOOL_STEPS`、`JSON_MODE`、`MODEL_HASH`、`MODEL_QUANT`、`LIMIT`、`REPO_ROOT`。

## 5.1 代码与结果怎么同步（git，不用手工拷文件）

本仓库（`deploy/`）用 git 在本地与服务器之间同步：

```bash
# 本地：改代码后
git add -A && git commit -m "m2: ..." && git push

# 服务器：拉代码 → 跑实验（结果写进 ../results/<RUN>/）
git pull
cd m2-server
RUN=pilot2 LIMIT=20 MAX_TOOL_STEPS=6 TICKETS=data/tickets_dev.jsonl \
MODEL=Qwen/Qwen2.5-Coder-7B-Instruct \
bash scripts/run_batch.sh
cd ..
git add results/pilot2 && git commit -m "results: pilot2" && git push

# 本地：拉结果 → 回主工作区（RSI 根目录）分析
git pull
cd /path/to/RSI
python data-module/tools/eval_agent.py \
  --traces deploy/results/pilot2/traces.jsonl \
  --out data-module/eval/m2_pilot2_metrics.json \
  --md data-module/eval/m2_pilot2_report.md
```

不要提交：`m2-server/repos/`、`.venv/`、`__pycache__/`（已在 `.gitignore`）。
结果目录**要提交**，这样两边工作区靠 `git pull` 就能拿到同一份数据。

## 6. Trace 输出

```json
{
  "run_id": "T-2026-510001-1a2b3c4d",
  "ticket_id": "T-2026-510001",
  "model": {"name": "...", "hash": "sha256:...", "quant": "awq-int4",
            "backend": "openai-compat", "backend_version": "..."},
  "prompt_version": "m2.v0",
  "steps": [{"step": 1, "tool": "inspect_code_window",
             "args": {"file": "...", "line": 494}, "observation": "..."}],
  "output": {"primitive": "HMAC", "mode": null, "key_size": 256,
             "usage": "Token_Signing", "resolution": "Resolved",
             "evidence_file_line": "jwt/algorithms.py:494",
             "evidence_quote": "...", "evidence_status": "passed",
             "tool_steps": 1, "confidence": 0.86},
  "verifier": {"status": "passed", "checks": [...]},
  "outcome": "success",
  "cost": {"latency_ms": 3210}
}
```

- `resolution=Resolved` 必须带证据，且 `verifier.status=passed`；否则为
  `Failed_Evidence` 或 `Abstain`，**不会进入 M3**。
- `outcome`：`success` / `fail` / `abstain`。

## 7. 模型与工具协议

模型每轮只回一个 JSON：

```json
{"action": "tool", "tool": "inspect_code_window", "args": {"file": "a.py", "line": 10}}
{"action": "final", "primitive": "AES", "mode": "GCM", "key_size": 256,
 "usage": "Data_At_Rest_Encryption", "confidence": 0.9,
 "evidence_file_line": "a.py:10", "evidence_quote": "..."}
{"action": "final", "resolution": "Abstain", "abstain_reason": "value is runtime-configurable"}
```

工具：`inspect_code_window` / `grep_repo` / `trace_symbol_def` / `find_calls` / `lookup_config`。
每条 ticket 最多 4 次工具调用（初始窗口不计）。

## 8. 隐私与安全

- 只读工具，路径限制在 `repos/<repo_id>/` 内；不执行仓库代码、不联网。
- 模型服务若监听 `0.0.0.0`，请用防火墙限制；本客户端默认连 `localhost`。
- 不要把 `--base-url` 指向公网 API，否则代码会离开内网。

## 9. 常见问题

| 现象 | 处理 |
|------|------|
| `400` + `response_format` | 客户端自动降级 `json_object`；仍失败用 `--json-mode none` |
| `CUDA out of memory` | 降 `--max-model-len`、用量化权重、或换 7B |
| 模型一直调工具 | 正常，预算 4 次后会被要求 final；仍不 final 则弃权 |
| `skip ... missing` | 没克隆该仓库；`python scripts/fetch_repos.py --only <id>` |
| 输出无 `passed` | 看 `verifier.checks` 里哪一项失败（路径/行号/引文） |

## 10. 本地分析

`results/` 里的 Trace 是分析输入；主工作区的评测脚本直接读它：

```bash
python data-module/tools/eval_agent.py \
  --traces deploy/results/dev/traces.jsonl \
  --out data-module/eval/m2_dev_metrics.json \
  --md data-module/eval/m2_dev_report.md
```

评测会输出：覆盖率、字段准确率（primitive/mode/key_size/usage）、元组全对率、
弃权原因分布、生产/L4 分层、L4 误报率、分仓库统计。

## 11. 下一步（按顺序）

1. **同步本次修正**：`git pull` 拿到新的 `m2agent/runner.py`（ticket 带 difficulty/l4_subtype，
   提示列出枚举与别名）和 `scripts/run_batch.sh`（支持 `MAX_TOOL_STEPS`）。
2. **Pilot2（20 条 dev，6 步）**：
   ```bash
   RUN=pilot2 LIMIT=20 MAX_TOOL_STEPS=6 TICKETS=data/tickets_dev.jsonl \
   MODEL_HASH=<ollama-digest> MODEL_QUANT=gguf-q4_k_m \
   bash scripts/run_batch.sh
   ```
   看三件事：L4 误报是否从 56.6% 降到 <20%；schema error 是否从 21 降到个位数；
   生产覆盖是否从 49% 上升。结果 commit + push。
3. **dev 全量**：pilot2 达标后跑 138 条，`RUN=dev_v2`。
4. **模型决策**：若 usage 准确率仍 <0.5，换 14B AWQ（只改 `MODEL`/`BASE_URL`）。
5. **test 集**：prompt 冻结前不跑。
