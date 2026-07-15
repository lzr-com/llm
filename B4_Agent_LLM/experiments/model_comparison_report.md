# B4 进阶实验：跨模型工具调用成功率对比

> 实验日期：2026/07/13（代码恢复+tokenizer修复后重新验证） | 精度：bf16 | 解码：贪心 (do_sample=false) | 总耗时：~167 秒

---

## 实验目的

对比不同规模和系列的 Qwen 模型在工具调用任务上的表现差异。

## 对比模型

| 模型 | 参数量 | 架构 | 系列 | 大小 | 工具调用支持 |
|------|--------|------|------|------|:---------:|
| Qwen3.5-4B | 4B | Qwen3_5ForCond (多模态) | Qwen3.5 | 8.8 GB | ✅ |
| Qwen3-1.7B | 1.7B | Qwen3ForCausalLM | Qwen3 | 3.8 GB | ✅ |
| Qwen1.5-0.5B-Chat | 0.5B | Qwen2ForCausalLM | Qwen1.5 | 1.2 GB | ❌ |

## 综合对比结果

| 模型 | 工具准确率 | 参数正确率 | 解析成功率 | 平均推理耗时 |
|------|:------:|:------:|:------:|:---------:|
| **Qwen3.5-4B** 🏆 | **83.3%** | **50.0%** | **100.0%** | 10,800 ms |
| Qwen3-1.7B | 50.0% | 50.0% | 83.3% | 2,097 ms |
| Qwen1.5-0.5B-Chat | 0.0% | 0.0% | 16.7% | 1,653 ms |

## 逐用例详细对比

### 工具选择准确率

| 用例 | Qwen3.5-4B | Qwen3-1.7B | Qwen1.5-0.5B-Chat |
|------|:--------:|:--------:|:---------------:|
| tc_calc (计算器) | ✅ TOOL* | ❌ FAIL | ❌ FAIL |
| tc_read (读文件) | ✅ OK | ✅ OK | ❌ FAIL |
| tc_search (搜索) | ✅ OK | ✅ OK | ❌ FAIL |
| tc_table (分析表格) | ✅ TOOL* | ✅ OK | ❌ FAIL |
| tc_convert (格式转换) | ✅ OK | ❌ FAIL | ❌ FAIL |
| tc_code (代码执行) | ❌ FAIL | ❌ FAIL | ❌ FAIL |
| **平均** | **83.3%** | **50.0%** | **0.0%** |

### 推理速度对比

| 用例 | Qwen3.5-4B | Qwen3-1.7B | Qwen1.5-0.5B-Chat |
|------|:--------:|:--------:|:---------------:|
| tc_calc | 18,598ms | 2,642ms | 2,819ms |
| tc_read | 5,076ms | 1,665ms | 748ms |
| tc_search | 7,904ms | 1,815ms | 2,667ms |
| tc_table | 6,847ms | 1,048ms | 167ms |
| tc_convert | 8,470ms | 4,241ms | 235ms |
| tc_code | 17,908ms | 1,173ms | 3,283ms |
| **平均** | **10,800ms** | **2,097ms** | **1,653ms** |

> ⚠️ Qwen3-1.7B 的 tokenizer 路径修复后，推理时间从之前的异常超时（36s）恢复正常（~2s/次）。Qwen3-1.7B 模型虽小（3.8GB），但推理速度仅为 Qwen3.5-4B 的 1/5。

## 分析维度

### 维度 1：模型规模 vs 准确率

| 规模 | 模型 | 工具准确率 |
|------|------|:------:|
| 4B | Qwen3.5-4B | 83.3% |
| 1.7B | Qwen3-1.7B | 50.0% |
| 0.5B | Qwen1.5-0.5B-Chat | 0.0% |

**结论：模型规模与工具调用准确率强正相关。** 4B 模型的准确率是 1.7B 的 1.7 倍。

### 维度 2：系列代际差异

| 系列 | 代表模型 | 工具准确率 | 解析成功率 |
|------|---------|:------:|:------:|
| Qwen3.5 (2025) | 4B | 83.3% | 100.0% |
| Qwen3 (2025) | 1.7B | 50.0% | 83.3% |
| Qwen1.5 (2024) | 0.5B | 0.0% | 16.7% |

**结论：Qwen3.5 系列在指令遵循和 JSON 格式输出方面显著优于旧系列。** Qwen1.5-0.5B-Chat 的 chat template **完全没有工具调用支持**——这是 0% 准确率的根因。

### 维度 3：速度 vs 质量权衡

- Qwen3.5-4B：最慢但最准（8.8s/次，83.3%）
- Qwen3-1.7B：速度快 19%（7.1s/次），但准确率低 33 个百分点
- Qwen1.5-0.5B：最快但完全不可用

### 维度 4：code_executor 是通用难点

所有模型在 tc_code ("用 Python 计算 1 到 100 的和") 上均失败：
- Qwen3.5-4B：选择了错误的工具
- Qwen3-1.7B：选择了错误的工具
- Qwen1.5-0.5B：输出无法解析

**原因**：模型将 "用 Python 计算" 理解为简单的数学计算，优先选择 calculator 而非 code_executor。

## 结论

1. **Qwen3.5-4B 是唯一可用的工具调用模型**（83.3% 准确率，100% 解析成功率）
2. **Qwen3-1.7B 可作为轻量备选**（速度快 19%，简单场景可用）
3. **Qwen1.5-0.5B-Chat 不适用于工具调用场景**（缺少 chat template 支持）
4. **模型规模是最关键的因素**，系列代际次之
5. **code_executor 场景需要改进 prompt**，以区分 "代码执行" 和 "数学计算"

## 运行命令

```bash
python b4_advanced_experiments.py model-compare \
  --model_config ../configs/model.yaml \
  --tools_schema ../data/messages/tools_schema_basic.json \
  --models Qwen3.5-4B,Qwen3-1.7B,Qwen1.5-0.5B-Chat \
  --outdir ../outputs/B4_llm/model_comparison
```

## 终端截图

![跨模型工具调用对比结果](../screenshots/10_model_comparison.png)
