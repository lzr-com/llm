# B4 Agent LLM 决策模块 — 提交材料

> **姓名**：朱星银 | **学号**：20235944 | **小组**：第9组 | **模型**：Qwen3.5-4B

---

## 1. 我在做什么

B4 是整个 Agent 系统的"大脑"——负责调用本地 Qwen3.5-4B 模型，根据当前消息上下文（messages）和可用工具说明（tools_schema），决定下一步：**调用工具**还是**直接回答**。

B3（工具桥接模块）提供了 7 个工具：`calculator`、`file_reader`、`local_file_search`、`table_analyzer`、`format_converter`、`code_executor`、`read_and_convert`。B4 通过 `auto_schema_generator.py` 自动生成的 `tools_schema_full.json` 对接全部 7 个工具。

在整个 Agent Loop 中，B4 是被 B1（运行编排模块）调用的。B1 把 messages 和 tools_schema 传给我，我返回 AIMessage。如果 AIMessage 里是 tool_calls，B1 就拿去让 B3 执行；如果 AIMessage 里是 content，B1 就把它作为 final_answer 输出。

---

## 2. 给组里合一的接口

组员 B1 只需要 import 我的函数：

```python
from code.b4_local_agent_llm import generate_ai_message

result = generate_ai_message(
    model_config="configs/model.yaml",   # 模型配置路径
    messages=messages,                    # B1 构造的消息列表 [{"role":"system",...}, ...]
    tools_schema=tools_schema,            # B3 生成的工具说明
    mode="prompt_json",                   # 验收必须用 prompt_json
    artifact_dir="outputs/B4_llm/xxx",   # 输出目录（可选，不传就不写文件）
    artifact_stem=None,                   # 文件名前缀（可选）
    multi_tool=False,                     # 进阶：是否允许多工具并行
)

# result = {
#     "ai_message": {"role":"assistant","content":"...","tool_calls":[...]},
#     "status": "success",   # 或 "error"
#     "error": None
# }
```

**输入格式**：
- `messages`：标准消息列表 `[{"role": "system"|"user"|"assistant"|"tool", "content": "..."}]`
- `tools_schema`：OpenAI-style 工具说明列表 `[{"type":"function","function":{...}}]`

**输出格式**：
- 返回 dict，包含 `ai_message`（标准 AIMessage）、`status`（success/error）、`error`

---

## 3. 提交材料清单

### 3.1 设计文档
- `20235944_朱星银_proposal.md` — 个人模块 Proposal（设计规划，不含运行结果）

### 3.2 代码
- `code/b4_local_agent_llm.py` — B4 完整代码（485 行）
  - 支持 `--mode mock`（调试用，固定逻辑）
  - 支持 `--mode prompt_json`（验收用，真实模型推理）
  - 支持 `--multi_tool`（进阶，多工具并行调用）

### 3.3 配置文件
- `configs/model.yaml` — 模型路径、精度、生成参数

### 3.4 输出产物（运行证据）

**B4 独立运行 — 基础场景（mock 2 + prompt_json 3 = 5 场景 × 3 文件 = 15 个）**：

| 场景 | 目录 | 说明 |
|------|------|------|
| mock_no_tool | `outputs/B4_llm/mock_no_tool/` | Mock 模式：无 ToolMessage → 返回 tool_calls |
| mock_with_tool | `outputs/B4_llm/mock_with_tool/` | Mock 模式：有 ToolMessage → 返回最终回答 |
| no_tool_real | `outputs/B4_llm/no_tool_real/` | prompt_json 模式：生成 tool_calls |
| with_tool_real | `outputs/B4_llm/with_tool_real/` | prompt_json 模式：生成最终回答 |
| error_tool_real | `outputs/B4_llm/error_tool_real/` | prompt_json 模式：处理工具错误 |

**B4 独立运行 — B3 新工具对接（2 场景 × 3 文件 = 6 个）**：

| 场景 | 目录 | 说明 |
|------|------|------|
| code_executor_real | `outputs/B4_llm/code_executor_real/` | 完整 7-tool schema：调用 code_executor（沙箱执行 Python） |
| read_and_convert_real | `outputs/B4_llm/read_and_convert_real/` | 完整 7-tool schema：调用 read_and_convert（读取文件并转 JSON） |

每个目录含三件套：`raw_model_output.json` + `ai_message.json` + `llm_run_log.jsonl`

**B3 对接方式**：使用 B3 组员的 `auto_schema_generator.py` 自动扫描 `skills/` 目录生成完整 7 工具 schema（`tools_schema_full.json`），B4 直接消费：
```bash
cd code && python auto_schema_generator.py --output ../data/messages/tools_schema_full.json
```

**全系统联调（19 个文件）**：

| 目录 | 文件数 | 说明 |
|------|--------|------|
| `outputs/full_demo/llm_calls/` | 7 | B4 被调用 3 次，每轮 raw + ai_message + 总日志 |
| `outputs/full_demo/` | 12 | messages.json, trace.json, final_answer.md, demo_report.md 等 |

**进阶实验（6 个文件）**：

| 场景 | 目录 |
|------|------|
| multi_tool_step1 | `outputs/B4_llm/multi_tool_step1/` |
| multi_tool_step2 | `outputs/B4_llm/multi_tool_step2/` |

### 3.5 截图证据

| 文件 | 内容 |
|------|------|
| `screenshots/01_model_load_and_tool_calls.png` | B4 加载模型 + 生成 tool_calls 的终端输出 |
| `screenshots/02_toolmessage_to_final_answer.png` | B4 接收 ToolMessage 后生成最终回答 |
| `screenshots/03_tool_error_handling.png` | B4 处理工具调用失败 |
| `screenshots/04_full_system_demo.png` | 全系统联调完整运行过程 |
| `screenshots/05_outputs_overview_1.png` | B4 三个场景的产物目录总览 |
| `screenshots/06_outputs_overview_2.png` | 全系统联调中 B4 的每次推理记录 |
| `screenshots/07_multi_tool_demo.png` | 多工具并行调用（进阶功能）终端输出 |
| `screenshots/08_new_tools_demo.png` | B3 新工具对接：code_executor + read_and_convert 验证 |
| `screenshots/09_plan_execute_demo.png` | Plan-and-Execute 三阶段流程（计划→执行→回答） |
| `screenshots/10_model_comparison.png` | 跨模型工具调用对比：Qwen3.5-4B vs Qwen3-1.7B vs Qwen1.5-0.5B |
| `screenshots/11_prompt_comparison.png` | Prompt 注入策略对比：4 种策略准确率汇总 |

### 3.6 架构图

| 文件 | 内容 |
|------|------|
| `images/agent_runtime_architecture.png` | B4 在 Agent 系统中的位置 |
| `images/b4_internal_flow.png` | B4 模块内部处理流程 |
| `images/b4_module_interaction_sequence.png` | 模块间调用时序图 |

### 3.7 进阶实验报告

| 文件 | 内容 |
|------|------|
| `experiments/multi_tool_comparison.md` | 单工具 vs 多工具对比实验 |

---

## 4. 服务器环境与运行命令

### 连接服务器
```bash
ssh -p 20181 root@202.199.13.141  # 密码 ggNxbW04Az
source /home/dingzexu/miniconda3/etc/profile.d/conda.sh
conda activate agent
cd /root/siton-tmp/agent/code
```

### B4 独立运行
```bash
# 场景一：生成 tool_calls
python b4_local_agent_llm.py --model_config ../configs/model.yaml \
  --messages ../data/messages/messages_no_tool.json \
  --tools_schema ../data/messages/tools_schema_basic.json \
  --mode prompt_json --outdir ../outputs/B4_llm/no_tool_real

# 场景二：生成最终回答
python b4_local_agent_llm.py --model_config ../configs/model.yaml \
  --messages ../data/messages/messages_with_tool.json \
  --tools_schema ../data/messages/tools_schema_basic.json \
  --mode prompt_json --outdir ../outputs/B4_llm/with_tool_real

# 场景三：工具错误处理
python b4_local_agent_llm.py --model_config ../configs/model.yaml \
  --messages ../data/messages/messages_with_error_tool.json \
  --tools_schema ../data/messages/tools_schema_basic.json \
  --mode prompt_json --outdir ../outputs/B4_llm/error_tool_real

# 进阶：多工具并行
python b4_local_agent_llm.py --model_config ../configs/model.yaml \
  --messages ../data/messages/messages_multi_tool_step1.json \
  --tools_schema ../data/messages/tools_schema_basic.json \
  --mode prompt_json --multi_tool --outdir ../outputs/B4_llm/multi_tool_step1

# B3 新工具对接：code_executor（沙箱执行 Python）
python b4_local_agent_llm.py --model_config ../configs/model.yaml \
  --messages ../data/messages/messages_code_executor.json \
  --tools_schema ../data/messages/tools_schema_full.json \
  --mode prompt_json --outdir ../outputs/B4_llm/code_executor_real

# B3 新工具对接：read_and_convert（读取并转换格式）
python b4_local_agent_llm.py --model_config ../configs/model.yaml \
  --messages ../data/messages/messages_read_and_convert.json \
  --tools_schema ../data/messages/tools_schema_full.json \
  --mode prompt_json --outdir ../outputs/B4_llm/read_and_convert_real
```

### 全系统联调
```bash
python run_full_demo.py --input ../data/runtime_input.json \
  --tools_config ../configs/tools.yaml --memory_config ../configs/memory.yaml \
  --model_config ../configs/model.yaml --llm_mode prompt_json \
  --outdir ../outputs/full_demo
```

---

## 5. 实测性能（2026/07/01 更新）

| 指标 | 实测值 | 目标值 |
|------|--------|--------|
| 模型加载 + 首次推理 | ~10 秒 | < 30 秒 |
| 缓存命中推理 | ~5 秒 | ≤ 5 秒 |
| AIMessage 解析成功率 | 10/10 = 100%（含新工具场景） | ≥ 90% |
| 工具选择准确率 | 6/7 场景正确（read_and_convert ✅, code_executor 模型直接回答） | ≥ 80% |
| GPU 显存占用 (bf16) | ~8 GB | < 12 GB |
| 全系统总耗时 | 20,957 ms | — |
| B3 工具对接 | 7/7 工具全部接入 | — |

---

## 6. 进阶功能（2026/07/09 新增）

### 6.1 进阶实验框架 (`b4_advanced_experiments.py`)

新增统一实验框架，包含 4 大进阶功能：

| 扩展 | 功能 | 状态 |
|------|------|------|
| Ext1: 多工具并行 | 单次生成多个 tool_calls | ✅ 已完成 (06/29) |
| Ext2: Plan-and-Execute | 模型生成多步计划，逐步执行 | ✅ 新增 |
| Ext3: 模型切换 | `model_override` 参数动态切换模型 | ✅ 新增 |
| Ext4: Prompt 注入对比 | 4 种 tools_schema 注入策略对比 | ✅ 新增 |
| Ext5: 跨模型对比 | 多模型 × 多用例工具调用成功率对比 | ✅ 新增 |

### 6.2 Plan-and-Execute 运行命令

```bash
python b4_advanced_experiments.py plan-execute \
  --model_config ../configs/model.yaml \
  --messages ../data/messages/messages_plan_execute.json \
  --tools_schema ../data/messages/tools_schema_full.json \
  --outdir ../outputs/B4_llm/plan_execute_real
```

### 6.3 模型切换

在 `generate_ai_message()` 中传入 `model_override` 参数：

```python
from code.b4_local_agent_llm import generate_ai_message

# 使用 Qwen3-1.7B 替代默认的 Qwen3.5-4B
result = generate_ai_message(
    model_config="configs/model.yaml",
    messages=messages,
    tools_schema=tools_schema,
    mode="prompt_json",
    model_override="/root/siton-data-.../model/Qwen3-1.7B",
)
```

### 6.4 Prompt 策略对比

```bash
python b4_advanced_experiments.py prompt-compare \
  --model_config ../configs/model.yaml \
  --tools_schema ../data/messages/tools_schema_basic.json \
  --strategies json_in_system,nl_in_system,json_in_user,few_shot \
  --outdir ../outputs/B4_llm/prompt_comparison
```

### 6.5 跨模型工具调用对比

```bash
python b4_advanced_experiments.py model-compare \
  --model_config ../configs/model.yaml \
  --tools_schema ../data/messages/tools_schema_basic.json \
  --models Qwen3.5-4B,Qwen3-1.7B,Qwen1.5-0.5B-Chat \
  --outdir ../outputs/B4_llm/model_comparison
```

### 6.6 一键运行全部实验

```bash
python b4_advanced_experiments.py all \
  --model_config ../configs/model.yaml \
  --outdir ../outputs/B4_llm/advanced_experiments
```

### 6.7 可用模型

| 模型 | 大小 | 系列 |
|------|------|------|
| Qwen3.5-4B | 8.8 GB | Qwen3.5 |
| Qwen3.5-0.8B | 1.7 GB | Qwen3.5 |
| Qwen3-1.7B | 3.8 GB | Qwen3 |
| Qwen3-0.6B | 1.5 GB | Qwen3 |
| Qwen1.5-0.5B-Chat | 1.2 GB | Qwen1.5 |

### 6.8 实验结果摘要（2026/07/09）

**Plan-and-Execute**：模型成功生成 2 步计划（calculator + file_reader），工具选择 100% 准确。

**Prompt 策略对比**：

| 策略 | 准确率 |
|------|:------:|
| **Few-Shot** 🏆 | **83.3%** |
| NL-in-System | 66.7% |
| JSON-in-System (基线) | 50.0% |
| JSON-in-User | 50.0% |

**跨模型对比**：

| 模型 | 工具准确率 | 解析成功率 | 平均耗时 |
|------|:------:|:------:|:------:|
| **Qwen3.5-4B** 🏆 | **83.3%** | **100%** | 8.8s |
| Qwen3-1.7B | 50.0% | 83.3% | 7.1s |
| Qwen1.5-0.5B-Chat | 0.0% | 16.7% | 6.7s |

详细报告见 `experiments/` 目录。

---

## 7. 验收要点

1. **必须用 prompt_json 模式**（mock 仅调试用）
2. **独立演示**：B4 可以不依赖其他模块，直接用 CLI 命令运行
3. **合入全系统**：B1 通过 `generate_ai_message()` 函数调用 B4，输入 messages + tools_schema，返回 AIMessage
4. **判定成功与否**：看 `raw_model_output.json` 里的 `status` 字段
5. **进阶功能**：4 个扩展独立可运行，通过 `b4_advanced_experiments.py` 统一入口
