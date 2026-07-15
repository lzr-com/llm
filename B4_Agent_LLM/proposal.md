# 个人模块 Proposal



## 1. 基本信息


- **小组名称 / 项目名称**：第 9 组 / 本地 Agent 智能体系统
- **选择的模块名称**：B4 — Agent LLM 决策模块
- **合并的系统名称**：无（独立 B 方向系统）

---

## 2. 项目整体背景与个人模块定位

### 2.1 项目整体目标

本项目面向**本地化、可解释的 Agent 智能体**场景，尝试解决在无网络环境下，如何构建一个能够自主理解用户意图、调用本地工具、利用记忆上下文并生成可靠回答的 Agent 系统。整体系统包括 B1（Agent 运行与消息管理）、B2（Skill 工具函数）、B3（工具说明生成与调用）、B4（LLM 决策）、B5（记忆管理）五个模块，最终希望实现一个完整可演示的本地 Agent 闭环——用户以自然语言提问，系统自主判断是否需要调用工具（如读取文件、计算表达式、搜索本地文件等），并综合工具返回的结果给出最终答案。

### 2.2 个人模块在整体系统中的定位

![B4 在 Agent 系统中的位置](images/agent_runtime_architecture.png)
*图：B4 LLM 决策模块在整体 Agent 系统中的位置与数据流关系*

**B4 在系统中的具体角色：**

- **所属层级**：模型决策层 —— 是系统中唯一直接与大语言模型交互的模块
- **接收的输入**：
  - 来自 B1：`messages`（包含 SystemMessage、HumanMessage、历史 AIMessage 和 ToolMessage 的完整消息序列）
  - 来自 B3（经 B1 传递）：`tools_schema`（当前可用工具的 JSON Schema 描述）
  - 来自配置文件：`model.yaml`（模型路径、精度、生成参数等）
- **输出的结果**：
  - `AIMessage`：标准格式的决策结果，要么包含 `content`（最终回答文本），要么包含 `tool_calls`（工具调用请求列表）
  - `raw_model_output.json`：模型原始输出，便于调试和解析失败时排查
  - `ai_message.json`：解析后的标准化 AIMessage
  - `llm_run_log.jsonl`：运行日志
- **为后续模块提供的能力**：B4 的 AIMessage 直接决定后续流程：
  - 若返回 `tool_calls` → B1 调用 B3 执行工具 → ToolMessage 追加至 messages → 再次调用 B4
  - 若返回 `content` → B1 将其作为 `final_answer` 输出
  - 若返回 `error` → B1 终止流程并告警

**核心价值**：B4 相当于 Agent 的"大脑皮层"——它不执行具体工具，也不管理消息历史，而是基于当前上下文做出"是否需要调用工具、调用哪个工具、参数如何"的决策。没有 B4，整个系统只是一个预设的流程脚本，无法自主决策。

---

## 3. 模块要解决的具体问题

### 3.1 面对的具体任务

B4 模块的核心任务是：**给定 messages 上下文和 tools_schema 工具说明，调用本地 LLM 模型（Qwen3.5-4B）生成标准化的 AIMessage，决定下一步行动**。

该任务包含三个子问题：

1. **工具绑定（Tool Binding）**：如何将 tools_schema 有效注入模型上下文，使模型理解有哪些工具可用，以及每个工具的功能、参数和返回值；
2. **决策生成（Decision Making）**：如何让模型在给定上下文中准确判断——是直接回答用户问题（content），还是需要调用某个工具获取更多信息（tool_calls）；
3. **输出解析（Output Parsing）**：如何将模型的自由文本输出可靠地解析为结构化的 AIMessage（content / tool_calls 二选一）。

### 3.2 难点分析

| 难点 | 具体表现 | 严重性 |
|------|----------|--------|
| **输出格式不稳定** | 小型本地模型（4B 参数）在没有内置 Function Calling API 的情况下，通过 prompt 约束输出 JSON 格式，可能出现 JSON 不合法、字段缺失、格式偏差 | ⬆️ 高 |
| **工具选择准确性** | 当 tools_schema 包含多个相似工具时（如 file_reader 和 local_file_search），模型可能选错工具或参数，导致工具调用失败 | ⬆️ 高 |
| **CoT 干扰** | Qwen3 系列模型默认会用 `<think>` 标签进行思维链推理，但这会破坏 JSON 输出格式，必须禁止 | ⬆️ 高 |
| **上下文长度限制** | Qwen3.5-4B 的上下文窗口为 4096 tokens，多轮工具调用后 messages 可能超长，需要在 prompt 中合理截断 | ⬆ 中 |
| **多工具调用控制** | 一次 AIMessage 中可能请求多个 tool_calls，需要控制并发工具执行和结果汇合 | ⬆ 中 |

### 3.3 无 B4 模块的影响

如果没有 B4 模块，整个系统将**完全不具备智能决策能力**：B1 无法知道是否该调用工具，也不知道该调用哪个工具 —— 系统退化为一个固定的"如果...则..."规则引擎，无法适应多样化的用户请求。

### 3.4 预期目标

- ✅ 模型正确加载 Qwen3.5-4B 并进行推理
- ✅ 接收 messages + tools_schema → 输出合法 AIMessage
- ✅ 支持两种决策结果：content（最终回答）和 tool_calls（工具调用）
- ✅ 解析准确率 ≥ 90%（在测试样例上）
- ✅ 记录完整的模型原始输出和解析日志，便于调试

---

## 4. 技术方案与实现路径

### 4.1 技术选型

| 类型 | 名称 | 用途 | 选择原因 |
|------|------|------|----------|
| 编程语言 | Python 3.10 | 全部代码 | 项目统一要求，transformers 生态成熟 |
| 深度学习框架 | PyTorch (torch) | 模型加载与推理 | Qwen3.5 基于 PyTorch，HuggingFace transformers 底层依赖 |
| 模型加载 | HuggingFace Transformers (`AutoModelForCausalLM`, `AutoTokenizer`) | 加载 Qwen3.5-4B 模型与分词器 | 标准接口，社区支持强，API 稳定 |
| 模型 | Qwen3.5-4B | LLM 推理决策 | 项目指定模型，4B 参数在推理时对显存要求适中（约 8GB bf16 权重），支持中英双语 |
| 模型精度 | bfloat16 (`torch_dtype: bfloat16`) | 减少显存占用，保持精度 | bf16 在推理场景下与 fp32 几乎无精度差距，显存减半 |
| 生成策略 | 贪心解码 (`do_sample: false`, `temperature: 0`) | 确保输出确定性 | Agent 场景需要可复现的决策，不应引入随机性 |
| 数据序列化 | Python `json` 标准库 | 解析模型输出的 JSON | 无需额外依赖，性能足够 |
| 配置管理 | YAML (PyYAML) | 解析 model.yaml | 与项目其他模块一致 |
| 日志 | Python `logging` + JSONL | 运行日志与调试 | 结构化日志便于后续分析和排查 |

### 4.2 模块流程设计
![B4 模块内部处理流程](images/b4_internal_flow.png)
*图：B4 模块从接收输入到生成 AIMessage 的完整处理流程*

**异常处理策略：**

| 异常场景 | 处理方式 |
|----------|----------|
| 模型文件不存在 | 捕获 FileNotFoundError，输出含 error 状态的 raw_model_output，提示检查 model.yaml 中 `model_name_or_path` |
| JSON 解析失败 | 状态设为 `parse_error`（非 `error`），在 raw_model_output 中保留原始文本，便于人工分析 |
| 模型输出中既无 content 也无 tool_calls | 状态设为 `error`，记录"模型输出格式不符合预期" |
| 输入 messages 格式不合法 | 状态设为 `error`，记录具体字段缺失信息 |
| 生成超出 max_new_tokens 被截断 | 状态设为 `truncated`（非 error），标记生成不完整 |
| GPU 显存不足 | 尝试降级到 CPU 推理（慢但可用），若仍失败则 `error` |

### 4.3 具体实施方案设计

本节描述 B4 模块的**预期设计方案**，包括核心类/函数结构、伪代码和参数设计理由。这些是模块实现前的规划，实际编码时可根据调试情况微调。

#### 4.3.1 核心类设计

```python
# 预期设计：B4 核心类 —— B4LocalAgentLLM

class B4LocalAgentLLM:
    """
    Agent LLM 决策模块
    职责：加载本地模型 → 接收 messages + tools_schema → 生成 AIMessage
    """

    def __init__(self, config_path: str, mode: str = "prompt_json"):
        """
        初始化 B4 模块

        参数：
            config_path: model.yaml 配置文件路径
            mode: "mock"（固定逻辑演示）| "prompt_json"（真实模型推理）

        实现要点：
            - 读取 model.yaml，用 dataclass 或 dict 保存配置
            - mode="prompt_json" 时延迟加载模型（首次 generate 时才加载，避免不必要的显存占用）
            - mode="mock" 时不加载模型
        """
        pass

    def load_model(self):
        """
        加载 Qwen3.5-4B 模型与 Tokenizer

        实现方案：
            1. 使用 AutoTokenizer.from_pretrained() 加载分词器
               - trust_remote_code=True（Qwen 系列需要）
               - local_files_only=True（仅使用本地文件，不联网）
            2. 使用 AutoModelForCausalLM.from_pretrained() 加载模型
               - torch_dtype=torch.bfloat16（节省显存）
               - device_map="auto"（自动分配到可用 GPU/CPU）
               - trust_remote_code=True
            3. 模型设为 eval 模式，关闭梯度计算
               model.eval()
            4. 记录加载耗时和显存占用到日志

        伪代码：
            self.tokenizer = AutoTokenizer.from_pretrained(
                self.config.model.model_name_or_path,
                trust_remote_code=True,
                local_files_only=True
            )
            self.model = AutoModelForCausalLM.from_pretrained(
                self.config.model.model_name_or_path,
                torch_dtype=torch.bfloat16,
                device_map="auto",
                trust_remote_code=True,
                local_files_only=True
            )
            self.model.eval()
            self.model_loaded = True
        """
        pass

    def build_prompt_with_tools(
        self, messages: list, tools_schema: dict
    ) -> str:
        """
        将 messages 和 tools_schema 组装为模型输入 prompt

        输入：
            messages: [{"role": "system", "content": "..."},
                       {"role": "user", "content": "..."}, ...]
            tools_schema: {"type": "function", "function": {...}}

        输出：
            可直接送入 tokenizer 的完整 prompt 文本

        设计方案：
            1. 从 messages 中提取 system prompt、user input、历史对话
            2. 将 tools_schema 转换为可读的工具说明插入 prompt：
               "Available tools:\n- file_reader(path, max_chars): Read a txt/md file.\n..."
            3. 添加输出格式约束（这是 B4 最关键的 prompt 设计）：
               "Respond ONLY in JSON format.
                If you need to use a tool, output:
                {"tool_calls": [{"id": "call_1", "name": "tool_name", "args": {...}}]}
                If you have the final answer, output:
                {"content": "your final answer"}
                Do NOT include <think> tags or any text outside the JSON."
            4. 检查总 token 数，若超过 max_input_tokens，从最早的对话轮次开始截断

        关键设计理由：
            - 本地小模型无原生 Function Calling，必须通过 prompt 引导
            - 禁止 <think> 标签是因为 Qwen3 默认会用 CoT，破坏 JSON 输出
            - 明确 JSON 格式约束是提高解析成功率的唯一手段
        """
        pass

    def generate_ai_message(
        self, messages: list, tools_schema: dict
    ) -> dict:
        """
        调用模型生成 AIMessage（核心函数）

        输入：
            messages: 标准消息列表
            tools_schema: 工具 Schema 对象

        输出：
            AIMessage dict: {"role": "assistant", "content": "..."}
            或 {"role": "assistant", "content": "", "tool_calls": [...]}

        处理流程（伪代码）：

            # 1. Mock 模式——固定逻辑
            if self.mode == "mock":
                # 检查 messages 中是否已有 ToolMessage
                has_tool_msg = any(m["role"] == "tool" for m in messages)
                if not has_tool_msg:
                    # 第一次调用：返回 file_reader 工具调用
                    return {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{
                            "id": "call_001",
                            "name": "file_reader",
                            "args": {"path": "docs/agent_intro.txt",
                                     "max_chars": 2000}
                        }]
                    }
                else:
                    # 已有工具结果：返回最终回答
                    return {
                        "role": "assistant",
                        "content": "根据文件内容的总结..."
                    }

            # 2. Prompt JSON 模式——真实模型推理
            # 2.1 延迟加载模型（首次调用）
            if not self.model_loaded:
                self.load_model()

            # 2.2 构造 prompt
            full_prompt = self.build_prompt_with_tools(
                messages, tools_schema
            )

            # 2.3 Tokenize
            inputs = self.tokenizer(
                full_prompt,
                return_tensors="pt",
                truncation=True,
                max_length=self.config.context.max_input_tokens
            ).to(self.model.device)

            # 2.4 模型推理（贪心解码，确保确定性）
            with torch.no_grad():
                output_ids = self.model.generate(
                    **inputs,
                    max_new_tokens=self.config.generation.max_new_tokens,
                    do_sample=self.config.generation.do_sample,
                    temperature=self.config.generation.temperature,
                    top_p=self.config.generation.top_p,
                )

            # 提取新生成的 token（排除输入部分）
            input_len = inputs.input_ids.shape[1]
            generated_ids = output_ids[0, input_len:]

            # 2.5 Decode
            raw_text = self.tokenizer.decode(
                generated_ids, skip_special_tokens=True
            ).strip()

            # 2.6 保存原始输出
            raw_output = {
                "status": "success",
                "raw_text": raw_text,
                "mode": "prompt_json"
            }

            # 2.7 解析为标准 AIMessage
            ai_message = self.parse_raw_output(raw_text)

            # 2.8 保存文件
            self.save_outputs(raw_output, ai_message)

            return ai_message
        """
        pass

    def parse_raw_output(self, raw_text: str) -> dict:
        """
        解析模型原始文本为标准 AIMessage

        输入：
            raw_text: 模型的原始输出文本

        输出：
            标准 AIMessage dict

        解析策略（由严格到宽松，确保尽可能成功提取）：
            (1) 尝试直接 json.loads(raw_text)
            (2) 尝试提取 ```json ... ``` 代码块中的 JSON
            (3) 尝试提取 { ... } 最外层花括号内的 JSON
            (4) 尝试提取 tool_calls 关键词附近的 JSON 片段
            (5) 若以上全部失败 → 将 raw_text 整体作为 content（兜底）

        解析成功后验证：
            - 若有 content 字段 → 构造 {"role": "assistant", "content": content}
            - 若有 tool_calls 字段 → 验证每个 call 包含 id/name/args，返回
            - 若两个都没有 → status="error"，记录原始文本

        伪代码：
            parsed = None
            # 策略1：直接解析
            try:
                parsed = json.loads(raw_text)
                return self._validate_and_build_aimessage(parsed)
            except json.JSONDecodeError:
                pass

            # 策略2：提取 ```json ... ``` 代码块
            match = re.search(r'```json\s*({.*?})\s*```', raw_text, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(1))
                    return self._validate_and_build_aimessage(parsed)
                except json.JSONDecodeError:
                    pass

            # 策略3：提取最外层花括号
            match = re.search(r'\{.*\}', raw_text, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                    return self._validate_and_build_aimessage(parsed)
                except json.JSONDecodeError:
                    pass

            # 策略4：兜底——将整段文本作为 content
            return {"role": "assistant", "content": raw_text.strip()}
        """
        pass

    def _validate_and_build_aimessage(self, parsed: dict) -> dict:
        """
        验证解析结果，构建合法 AIMessage

        检查规则：
            1. 若 "content" in parsed and parsed["content"]
               → {"role": "assistant", "content": parsed["content"]}
            2. 若 "tool_calls" in parsed and parsed["tool_calls"] is list
               → 验证每个 call 含 id/name/args
               → {"role": "assistant", "content": "",
                  "tool_calls": parsed["tool_calls"]}
            3. 若两者都有 → content 优先（模型可能同时想回答并调用工具，按规范取 content）
            4. 若两者都没有 → status="error"
        """
        pass

    def save_outputs(self, raw_output: dict, ai_message: dict):
        """
        保存输出文件到 outdir

        保存内容：
            1. raw_model_output.json —— 模型原始输出与解析状态
            2. ai_message.json —— 标准 AIMessage
            3. llm_run_log.jsonl —— 运行日志（追加写入）

        输出格式示例——
            raw_model_output.json:
            {
              "status": "success",
              "raw_text": "{\"tool_calls\": [...]}",
              "mode": "prompt_json",
              "parse_method": "direct_json",
              "timestamp": "2026-06-25T10:30:00",
              "generation_time_ms": 1234
            }

            ai_message.json:
            {
              "role": "assistant",
              "content": "",
              "tool_calls": [{...}]
            }
        """
        pass
```

#### 4.3.2 Prompt 设计（B4 最核心的设计）

B4 的效果极大程度上取决于 **prompt 构造质量**。以下是我对 prompt 设计的详细方案：

```
# ===== B4 Prompt 模板 =====

You are a local tool-using agent.
You must decide whether to call a tool or provide the final answer.

## Available Tools
{tools_schema_injected_here}
Example injection format:
- calculator(expression: string) → number: Calculate a safe arithmetic
  expression.
  Required: [expression]
- file_reader(path: string, max_chars: int) → content, num_chars, source:
  Read a local txt/md file, truncated at max_chars.
  Required: [path]
- local_file_search(query: string, root_dir: string, file_types: list,
  top_k: int) → results: Search files by query in root_dir.
  Required: [query, root_dir]
- table_analyzer(path: string, max_rows_preview: int, describe: bool)
  → summary, columns, preview: Read CSV/TSV file with basic stats.
  Required: [path]
- format_converter(text: string, target_format: string, output_filename:
  string | optional) → output_path, output_format: Convert text to
  markdown or json format.
  Required: [text, target_format]

## Rules
1. If you can answer directly without any tool, output the final answer.
2. If you need a tool, choose EXACTLY ONE tool per response and wait for
   its result before requesting another.
3. Never request multiple tools in the same response.
4. Do NOT invent file contents or tool results — only use tools to get
   real data.
5. Follow the user's output requirements (language, format, etc.)

## Output Format
You MUST respond in valid JSON. Choose ONE of these two formats:

Format 1 - Call a tool:
{"tool_calls": [{"id": "call_1", "name": "tool_name", "args": {...}}]}

Format 2 - Final answer:
{"content": "your answer text here"}

CRITICAL: Output ONLY the JSON. No <think> tags, no markdown fences,
no extra explanations. Your entire response must be a single valid JSON
object.

## User Request
{user_input}

## Context
{memory_context_injected_by_B1}
```

**prompt 设计的关键决策与理由：**

| 设计决策 | 理由 |
|----------|------|
| 明确两种输出格式 | 给模型清晰的二选一选项，减少格式歧义 |
| 禁止 `<think>` 标签 | Qwen3 默认用 CoT 推理，不加此约束会输出 `<think>...</think>\n\n{JSON}`，导致 JSON 解析失败 |
| 禁止 markdown 代码块 | 不加约束时模型常输出 ` ```json\n{...}\n``` `，增加解析成本 |
| 要求"EXACTLY ONE tool" | 小模型同时请求多个工具时参数容易混淆，单工具策略更稳定 |
| 列出每个工具的参数和返回值 | 让模型精准了解参数名称和类型，减少参数构造错误 |
| 强调"Only JSON" | 降低模型自由发挥的概率，提高解析成功率 |

#### 4.3.3 关键参数设置及原因

```yaml
# model.yaml 关键参数说明

model:
  backend: transformers
  model_name_or_path: /root/siton-pub/assignment_B/Qwen3.5-4B
  local_files_only: true          # 仅本地文件，不打联网，保证环境可复现
  trust_remote_code: true         # Qwen 自定义模型代码需要
  torch_dtype: bfloat16           # bf16 推理，精度与 fp32 几乎一致，显存减半
  device_map: auto                 # 自动 GPU/CPU 分配，兼容不同硬件

generation:
  max_new_tokens: 1024             # 工具调用通常只需 200-400 tokens，
                                   # 但复杂回答需要更多空间，1024 足够覆盖
  do_sample: false                 # 关闭采样 → 贪心解码，确保每次输出一致
  temperature: 0                   # 温度 0 + 贪心 = 完全确定性输出
  top_p: 1                         # do_sample=false 时 top_p 不生效，设为默认值

context:
  max_input_tokens: 4096           # Qwen3.5-4B 的标准上下文窗口
                                   # 多轮工具调用后，messages 可能超长，需要截断策略

tool_calling:
  mode: prompt_json                # 通过 prompt 注入工具 Schema
                                   # 本地模型不支持 OpenAI 原生的 tool_calls API
```

**核心参数选择理由：**

1. **`do_sample: false` + `temperature: 0`**：Agent 任务需要**可复现的决策**。如果同一请求两次调用返回不同结果（一次用工具、一次不用），整个系统的行为将不可预测。贪心解码保证确定性。

2. **`max_new_tokens: 1024`**：工具调用请求通常只需 150-300 tokens（JSON 结构 + 参数），但最终回答可能需要更长。1024 是在节省推理时间和覆盖回答需求之间的平衡。

3. **`bfloat16`**：Qwen3.5-4B 的 fp32 权重约 16GB，bf16 约 8GB。bf16 的精度损失对 Agent 场景的指令理解和工具选择几乎没有影响。

#### 4.3.4 输入输出数据接口设计

**输入接口**（B1 调用 B4 时传入）：

```python
# B4.generate_ai_message() 的正式参数签名
def generate_ai_message(
    self,
    messages: list[dict],       # 完整消息序列
    tools_schema: dict,         # 工具 Schema 列表
    model_config: str | None,   # 可选，覆盖默认 model.yaml 路径
) -> dict:                      # 返回 AIMessage
    pass
```

**messages 输入格式**（来自 B1 的运行时上下文）：

```json
[
  {
    "role": "system",
    "content": "You are a local tool-using agent..."
  },
  {
    "role": "user",
    "content": "帮我阅读 docs/agent_intro.txt，总结三条中文要点。"
  },
  {
    "role": "assistant",
    "content": "",
    "tool_calls": [
      {
        "id": "call_001",
        "name": "file_reader",
        "args": {"path": "docs/agent_intro.txt", "max_chars": 2000}
      }
    ]
  },
  {
    "role": "tool",
    "tool_call_id": "call_001",
    "name": "file_reader",
    "content": "{\"status\": \"success\", \"output\": {\"content\": \"Agent 系统通常由...\"}}"
  }
]
```

**输出接口**（B4 返回给 B1 的 AIMessage）：

```json
// 情况一：模型决定调用工具
{
  "role": "assistant",
  "content": "",
  "tool_calls": [
    {
      "id": "call_001",
      "name": "file_reader",
      "args": {
        "path": "docs/agent_intro.txt",
        "max_chars": 2000
      }
    }
  ]
}

// 情况二：模型生成最终回答
{
  "role": "assistant",
  "content": "根据文件内容，总结如下三点：\n1. Agent 系统由模型、工具、记忆和执行循环组成。\n2. 工具调用使模型能读取本地文件并执行计算。\n3. Memory 为 Agent 提供全局知识和历史上下文。"
}
```

---

## 5. 与其他模块的连接和融合方式

B4 与系统中其他模块的连接关系如下：

### 5.1 模块连接图

![B4 与其他模块的调用关系](images/b4_module_interaction_sequence.png)
*图：B4 与 B1/B3/B5 之间的调用时序与数据流向*

### 5.2 具体连接方式

| 连接方向 | 连接方式 | 数据流向 |
|----------|----------|----------|
| B1 → B4 | **函数调用**（B1 导入 B4 的 `generate_ai_message()` 方法） | `messages` (list[dict]) + `tools_schema` (dict) |
| B4 → B1 | **函数返回值** | 标准 `AIMessage` dict |
| B3 → B4（间接） | **经 B1 转发**：B1 调用 B3 获取 tools_schema，再传给 B4 | `tools_schema` JSON |
| B4 → 文件系统 | **文件写入**（保存推理记录） | `raw_model_output.json`, `ai_message.json`, `llm_run_log.jsonl` |

### 5.3 数据格式兼容性说明

- **字段统一**：所有模块的 messages 使用统一格式 `{"role": "...", "content": "..."}`，B4 无需额外转换
- **tools_schema 格式**：B3 生成的 tools_schema 已经是标准 OpenAI-style 格式，B4 在 prompt 构造时自动注入
- **错误状态传递**：当 B4 返回 `status="error"` 的 AIMessage 时，B1 应终止当前 Agent Loop 并记录 trace
- **日志兼容**：B4 的日志格式与 B1/B3/B5 保持一致（JSONL 格式，每行一条记录）

### 5.4 全系统联调时 B4 的调用方式

在 `run_full_demo.py` 中，B4 的调用流程如下：

```
B1 Runtime (主循环):
  1. 构造 messages = [SystemMessage, HumanMessage]
  2. tools_schema = B3.get_tools_schema(toolset)
  3. while turn < max_turns:
       ai_message = B4.generate_ai_message(messages, tools_schema)
       if ai_message contains "content":
           final_answer = ai_message["content"]
           break                          # ← B4 完成决策
       elif ai_message contains "tool_calls":
           for each tool_call:
               tool_message = B3.execute_tool_calls(tool_call)
               messages.append(ai_message)
               messages.append(tool_message)
           turn += 1                      # ← 循环回步骤 3
  4. save outputs + optional memory save
```

---

## 6. 实验计划

### 6.1 计划运行环境

| 项目 | 配置 |
|------|------|
| 操作系统 | Linux（服务器环境，Ubuntu 20.04+ / CentOS 7+） |
| Python 版本 | Python 3.10 |
| 深度学习框架 | PyTorch 2.x + Transformers 4.x |
| 主要依赖 | `torch`, `transformers`, `pyyaml`, `accelerate` |
| GPU 环境 | NVIDIA GPU（推荐，推理时至少需要 10GB 显存）<br>CPU 也可运行，但推理速度较慢 |
| 内存 | 建议 ≥ 16GB |
| 模型 | Qwen3.5-4B（本地路径 /root/siton-pub/assignment_B/Qwen3.5-4B） |

### 6.2 测试数据与测试场景

计划使用以下测试场景验证 B4 模块：

**场景一：无 ToolMessage，模型生成 tool_calls（no_tool_real）**

- 输入：`messages_no_tool.json`（仅含 system + user 消息）
- 预期：模型返回包含 tool_calls 的 AIMessage

**场景二：有 ToolMessage，模型生成最终回答（with_tool_real）**

- 输入：`messages_with_tool.json`（含完整 system + user + assistant + tool 消息序列）
- 预期：模型基于工具结果返回包含 content 的 AIMessage

**场景三：工具调用失败后的处理（error_tool_real）**

- 输入：`messages_with_error_tool.json`（ToolMessage 包含错误信息）
- 预期：模型识别错误并给出说明

**场景四~五：Mock 模式联调测试**

- 仅用于 B1 模块联调时的占位 LLM，不加载真实模型

**全系统联调：B4 在 Agent Loop 中被多次调用**

- 输入：`runtime_input.json`
- 预期：B4 在 B1 编排下被调用多轮，逐步完成工具调用→最终回答

### 6.3 实验指标

| 指标 | 测量方法 | 目标值 |
|------|----------|--------|
| 模型加载耗时 | 记录 load_model() 时间差 | < 30 秒 |
| 单次推理耗时 | 记录 model.generate() 时间差 | ≤ 5 秒 |
| AIMessage 解析成功率 | `parsed_count / total_count`（排除 mock 模式） | ≥ 90% |
| 工具选择准确率 | 手动标注测试用例，计算正确率 | ≥ 80% |
| 显存占用 | `torch.cuda.max_memory_allocated()` | < 12 GB |

---

## 7. 图片说明

### 7.1 终端运行截图（计划）

计划截取以下关键运行画面：

1. **模型加载成功截图**：终端输出模型路径、torch_dtype、device_map 等信息
2. **场景一运行截图**：模型输出 tool_calls，B4 生成的 AIMessage JSON
3. **场景二运行截图**：接收 ToolMessage 后生成最终回答
4. **场景三运行截图**：工具调用失败后模型的错误处理
5. **全系统联调截图**：run_full_demo.py 完整执行过程
6. **产物总览截图**：outputs/ 目录下各场景的三件套文件
7. **多工具并行截图**：--multi_tool 模式终端输出
8. **B3 新工具对接截图**：code_executor + read_and_convert 验证

### 7.1.2 进阶功能截图（2026/07/09 新增）

9. **Plan-and-Execute 截图**：三阶段流程（计划生成 → 工具执行 → 最终回答）
10. **跨模型对比截图**：Qwen3.5-4B vs Qwen3-1.7B vs Qwen1.5-0.5B 工具调用对比表
11. **Prompt 策略对比截图**：4 种注入策略准确率对比结果

### 7.2 系统架构图片（计划）

1. **B4 模块内部流程图**：展示从输入到输出的完整处理流程
2. **模块间调用时序图**：展示 B1→B4→B3 的调用关系与数据流向
3. **B4 在 Agent 系统中的位置图**：展示 B4 在整个系统中的层级位置

---

## 8. 参考文献

```text
[1] Qwen Team. Qwen3.5-4B Technical Report. https://www.modelscope.cn/models/Qwen/Qwen3.5-4B
[2] Hugging Face. Transformers Documentation — AutoModelForCausalLM.
    https://huggingface.co/docs/transformers/main/en/model_doc/auto#transformers.AutoModelForCausalLM
[3] Yao S, et al. ReAct: Synergizing Reasoning and Acting in Language Models.
    https://arxiv.org/abs/2210.03629
[4] OpenAI. Function Calling Guide — Tool Use with LLM.
    https://platform.openai.com/docs/guides/function-calling
[5] Shen Y, et al. HuggingGPT: Solving AI Tasks with ChatGPT and its Friends in Hugging Face.
    https://arxiv.org/abs/2303.17580
[6] Packer C, et al. MemGPT: Towards LLMs as Operating Systems.
    https://arxiv.org/abs/2310.08560
[7] Qwen Team. ChatML Format Documentation.
    https://github.com/QwenLM/Qwen/blob/main/tokenization_note.md
```
