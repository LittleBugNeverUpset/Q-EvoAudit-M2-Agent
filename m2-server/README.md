# M2 Agent — 服务器运行版

本地小模型（7B/14B）驱动的密码迁移核验 Agent。**推理在自己机器的模型服务里跑，
本目录只是客户端 + 工具 + 证据校验**；代码不离开内网。

> 来源：从主仓库 `system-module/agent/` 与 `data-module/schemas/` 打包（2026-12-09，freeze v2.1）。
> 与主仓库的差异：去掉了 monorepo 的相对路径，新增 vLLM/Ollama 适配器与批量 CLI。

## 目录

```text
m2-server/
├── m2agent/
│   ├── runner.py             # ticket → 模型 ↔ 工具 → JSON → Verifier → Trace
│   ├── tools.py              # 5 个只读工具（窗口/检索/找定义/找调用/查配置）
│   ├── evidence_verifier.py  # 确定性证据校验（路径/文件/行号/引文）
│   ├── models.py             # OpenAI-compatible（vLLM）与 Ollama 适配器 + DummyModel
│   ├── cli.py                # 批量入口
│   └── schemas/              # Trace 契约 + 枚举（从主仓库拷贝）
├── data/
│   ├── repos.yaml            # 13 个 pinned 仓库（URL + commit）
│   └── tickets_sample.jsonl  # 6 条跨领域示例工单
├── scripts/
│   ├── fetch_repos.py        # 按 pin 克隆仓库
│   └── smoke.sh              # 单条冒烟
├── tests/                    # DummyModel 冒烟测试（无需 GPU）
├── requirements.txt
└── pyproject.toml
```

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
BASE_URL=http://localhost:8000/v1 MODEL=Qwen/Qwen2.5-Coder-7B-Instruct \
  bash scripts/smoke.sh
```

或直接：

```bash
python -m m2agent.cli \
  --tickets data/tickets_sample.jsonl \
  --repo-root repos \
  --out traces_smoke.jsonl \
  --backend openai \
  --base-url http://localhost:8000/v1 \
  --model Qwen/Qwen2.5-Coder-7B-Instruct \
  --limit 1
```

Ollama：

```bash
python -m m2agent.cli --tickets data/tickets_sample.jsonl --repo-root repos \
  --out traces_ollama.jsonl --backend ollama --base-url http://localhost:11434 \
  --model qwen2.5-coder:7b --limit 1
```

## 5. 批量运行

```bash
python -m m2agent.cli \
  --tickets data/tickets_sample.jsonl \
  --repo-root repos \
  --out traces.jsonl \
  --backend openai \
  --base-url http://localhost:8000/v1 \
  --model Qwen/Qwen2.5-Coder-7B-Instruct \
  --max-tool-steps 4 \
  --verifier-retries 1 \
  --json-mode schema
```

- 输出是 **append-only JSONL**，一条 Trace 一行；每次实验用新的 `--out`。
- 仓库缺失的 ticket 会跳过并计入 summary；单条模型/网络错误不会中断整批。
- summary 打印到 stdout（outcome 计数、verifier 计数、耗时、错误列表）。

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

## 10. 把结果带回主仓库

```bash
# 在主仓库
mkdir -p data-module/traces
scp server:m2-server/traces.jsonl data-module/traces/<run_name>.jsonl
```

主仓库的 `docs/plans/M2-plan.md` 里有评测协议（dev/test 切分、指标、基线）；
后续的 `eval_agent.py` 会直接读这些 Trace。
