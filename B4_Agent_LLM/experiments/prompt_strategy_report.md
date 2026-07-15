# B4 进阶实验：Prompt 注入策略对比

> 实验日期：2026/07/13（代码恢复后重新验证） | 模型：Qwen3.5-4B (bf16) | 总推理次数：24 次 | 总耗时：~131 秒

---

## 实验目的

对比 4 种 tools_schema 注入策略对工具调用准确率的影响：
1. **JSON-in-System**（基线）：JSON Schema 注入 system message
2. **NL-in-System**：自然语言工具描述注入 system message
3. **JSON-in-User**：JSON Schema 注入 user message
4. **Few-Shot**：在 system message 中添加工具调用示例

## 实验设置

| 项目 | 配置 |
|------|------|
| 测试用例 | 6 个（calculator, file_reader, local_file_search, table_analyzer, format_converter, code_executor） |
| 策略数 | 4 种 |
| 总推理次数 | 4 x 6 = 24 次 |
| 总耗时 | ~147 秒 |

## 对比结果

| 策略 | 工具选择准确率 | 综合准确率 | 排名 |
|------|:---------:|:------:|:--:|
| **Few-Shot** 🏆 | **5/6** | **83.3%** | 1 |
| NL-in-System | 3/6 | 50.0% | 2 |
| JSON-in-System (基线) | 3/6 | 50.0% | 2 |
| JSON-in-User | 3/6 | 50.0% | 4 |

## 详细分析

### 各策略逐用例表现

| 用例 | JSON-System | NL-System | JSON-User | Few-Shot |
|------|:--------:|:------:|:------:|:------:|
| tc_calc (计算器) | TOOL_OK* | TOOL_OK* | ERROR | ✅ OK |
| tc_read (读文件) | ✅ OK | ✅ OK | ✅ OK | ✅ OK |
| tc_search (搜索) | ✅ OK | ✅ OK | ✅ OK | ✅ OK |
| tc_table (分析表格) | TOOL_OK* | ✅ OK | ✅ OK | ✅ OK |
| tc_convert (格式转换) | ✅ OK | ERROR | ERROR | ✅ OK |
| tc_code (代码执行) | ERROR | ERROR | ERROR | ERROR |

> *TOOL_OK = 工具选择正确但参数不完全匹配（如 expression 中多余空格）
> 注意：上述数据基于 2026/07/13 重新运行。NL-in-System 在本次运行中为 50%（3/6），较之前 66.7% 有波动，原因是 tc_convert 和 tc_code 在两次运行中表现不稳定。

### 关键发现

1. **Few-Shot 是最佳策略**（83.3%）：提供工具调用示例让模型更容易模仿正确格式，提升 33 个百分点
2. **三种 System-prompt 注入策略基本持平**（均为 50%）：NL/JSON/JSON-User 在 4B 模型上差异不大
3. **code_executor 场景普遍困难**：所有策略在 "用 Python 计算" 的请求上都失败——模型倾向于选择 calculator 或直接回答
4. **JSON-in-User 解析失败率高**：工具说明放在 user message 中导致模型 JSON 输出格式更容易出错
5. **参数精确匹配是主要挑战**：calculator 的 expression 中空格差异 (@@23*17+9@@ vs @@23 * 17 + 9@@) 导致了部分失败

## 结论

- **推荐使用 Few-Shot 策略**用于后续开发，准确率提升 33 个百分点
- NL-in-System 是一个好的备选方案，token 消耗低于 Few-Shot
- JSON-in-User 不推荐——解析失败率高
- code_executor 工具需要在 prompt 中提供更明确的区分（与 calculator 的差异）

## 运行命令

```bash
python b4_advanced_experiments.py prompt-compare \
  --model_config ../configs/model.yaml \
  --tools_schema ../data/messages/tools_schema_basic.json \
  --strategies json_in_system,nl_in_system,json_in_user,few_shot \
  --outdir ../outputs/B4_llm/prompt_comparison
```

## 终端截图

![Prompt 策略对比结果](../screenshots/11_prompt_comparison.png)
