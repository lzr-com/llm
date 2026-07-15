# B4 进阶实验：单工具 vs 多工具调用对比

> 实验日期：2026/06/29 | 模型：Qwen3.5-4B | 精度：bf16 | 解码：贪心（do_sample=false）

---

## 实验目的

对比 B4 在"单工具串行"和"多工具并行"模式下的行为差异，验证多 tool_calls 支持的可行性和效果。

## 实验设置

| 项目 | 单工具模式 | 多工具模式 |
|------|----------|----------|
| 用户请求 | "帮我阅读 docs/agent_intro.txt，总结三条中文要点" | "请同时帮我做两件事：1) 用计算器算 23*17+9；2) 读取 docs/agent_intro.txt" |
| Prompt 约束 | "choose EXACTLY ONE tool" | "you MAY include MULTIPLE tool_calls" |
| CLI 标志 | `--mode prompt_json` | `--mode prompt_json --multi_tool` |
| 工具数 | 1（file_reader） | 2（calculator + file_reader） |
| 预期轮次 | 2 轮（先工具调用，再最终回答） | 2 轮（先多工具调用，再综合回答） |

## 实验结果

### 阶段一：工具调用生成

| 指标 | 单工具 | 多工具 |
|------|--------|--------|
| 生成 tool_calls 数 | 1 | 2 |
| 工具选择准确率 | 100% | 100% |
| 参数完整性 | file_reader: path ✅, max_chars ✅ | calculator: expression ✅; file_reader: path ✅ |
| raw_model_output status | success | success |
| 解析方式 | direct_json | direct_json |

### 阶段二：最终回答生成

| 指标 | 单工具 | 多工具 |
|------|--------|--------|
| 回答质量 | 三条中文要点总结 | 综合计算器和文件内容，两项结果合并呈现 |
| 工具结果利用 | 仅 file_reader | calculator + file_reader 均被引用 |
| 空 tool_calls | ✅ [] | ✅ [] |
| status | success | success |

## 关键发现

1. **4B 小模型可以可靠生成多 tool_calls**：在明确 prompt 引导下，Qwen3.5-4B 正确识别两个独立任务并一次性生成两个 tool_calls，无需修改解析逻辑。

2. **多工具可减少 Agent Loop 轮次**：上述场景若用单工具模式需 2 次 B4 调用完成两个工具请求，多工具模式只需 1 次。

3. **参数质量未下降**：多工具模式下各 tool_call 的参数依然准确，calculator 的 expression 和 file_reader 的 path 均正确。

4. **模型缓存效果显著**：step1 首次加载模型（model_cache=miss），step2 复用模型（model_cache=hit），推理耗时约 5 秒。

## 局限性

- 只测试了 2 个工具的并行场景，未测试 3+ 工具
- 两个工具互不依赖，未测试有依赖关系的工具链
- 4B 模型可能在更复杂场景（5+ 工具选择）下工具选择准确率下降

## 运行命令

```bash
# 阶段一
python b4_local_agent_llm.py --model_config ../configs/model.yaml \
  --messages ../data/messages/messages_multi_tool_step1.json \
  --tools_schema ../data/messages/tools_schema_basic.json \
  --mode prompt_json --multi_tool \
  --outdir ../outputs/B4_llm/multi_tool_step1

# 阶段二
python b4_local_agent_llm.py --model_config ../configs/model.yaml \
  --messages ../data/messages/messages_multi_tool_step2.json \
  --tools_schema ../data/messages/tools_schema_basic.json \
  --mode prompt_json --multi_tool \
  --outdir ../outputs/B4_llm/multi_tool_step2
```
