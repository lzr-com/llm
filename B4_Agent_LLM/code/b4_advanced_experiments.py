#!/usr/bin/env python3
"""
B4 进阶实验框架
================
包含 4 个进阶功能:
  Ext2: Plan-and-Execute   — 模型生成多步计划，逐步执行
  Ext3: 不同模型切换       — 通过 model_override 动态切换模型
  Ext4: Prompt 注入方式对比 — 4 种 tools_schema 注入策略对比
  Ext5: 跨模型工具调用对比 — 多模型 × 多用例矩阵测试

用法:
  # Plan-and-Execute
  python b4_advanced_experiments.py plan-execute \
    --model_config ../configs/model.yaml \
    --messages ../data/messages/messages_plan_execute.json \
    --tools_schema ../data/messages/tools_schema_full.json \
    --outdir ../outputs/B4_llm/plan_execute_real

  # Prompt 策略对比
  python b4_advanced_experiments.py prompt-compare \
    --model_config ../configs/model.yaml \
    --tools_schema ../data/messages/tools_schema_basic.json \
    --outdir ../outputs/B4_llm/prompt_comparison

  # 跨模型对比
  python b4_advanced_experiments.py model-compare \
    --model_config ../configs/model.yaml \
    --tools_schema ../data/messages/tools_schema_basic.json \
    --outdir ../outputs/B4_llm/model_comparison

  # 一键运行全部实验
  python b4_advanced_experiments.py all \
    --model_config ../configs/model.yaml \
    --outdir ../outputs/B4_llm
"""

from __future__ import annotations

import argparse
import copy
import enum
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from common.io_utils import append_jsonl, read_json, write_json
from common.logging_utils import now_iso
from common.path_utils import resolve_cli_path, resolve_from_file

# ---- 模型注册表 ----

AVAILABLE_MODELS: dict[str, str] = {
    "Qwen3.5-4B": "/root/siton-pub/production_practice/CS/assignment_B/Qwen3.5-4B",
    "Qwen3.5-0.8B": "/root/siton-data-1f55405a64d24fe2819a81c90df30517/llm-agent-lab/models/Qwen3.5-0.8B",
    "Qwen3-1.7B": "/root/siton-data-1f55405a64d24fe2819a81c90df30517/model/Qwen3-1.7B",
    "Qwen3-0.6B": "/root/siton-data-1f55405a64d24fe2819a81c90df30517/backup/finetune_demo/Qwen3-0.6B",
    "Qwen1.5-0.5B-Chat": "/root/siton-data-1f55405a64d24fe2819a81c90df30517/assignment_A/Qwen1.5-0.5B-Chat",
}

# ============================================================
# 通用工具函数
# ============================================================

def _resolve_model_path(name_or_path: str) -> str:
    """根据模型名或路径解析实际路径"""
    if name_or_path in AVAILABLE_MODELS:
        return AVAILABLE_MODELS[name_or_path]
    return name_or_path


def _now_iso() -> str:
    return now_iso()


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


# ============================================================
# Extension 2: Plan-and-Execute
# ============================================================

PLAN_SYSTEM_PROMPT = """
You are a planning agent. Your job is to create a step-by-step execution plan
before taking any action. The plan must use the available tools listed below.

## Available Tools
{tools_schema_text}

## Output Format
You MUST output exactly one JSON object. The first character must be "{{"
and the last character must be "}}". No markdown, no backticks, no <think> tags.

If you need to use tools:
{{"plan":[{{"step":1,"tool":"tool_name","args":{{...}},"reason":"why this step is needed"}},
         {{"step":2,"tool":"tool_name","args":{{...}},"reason":"why this step is needed"}}],
 "content":""}}

If you can answer directly without tools:
{{"plan":[],"content":"your direct answer here"}}

## Rules
- Each plan step must call exactly ONE tool
- Order steps logically — later steps can depend on earlier results
- If the user asks multiple independent things, plan them as separate steps
- Give a brief reason for each step
- The "plan" array can contain 1-5 steps
"""


def build_plan_execute_messages(
    messages: list[dict],
    tools_schema: list[dict],
) -> list[dict]:
    """构造 Plan-and-Execute 模式的 prompt messages"""
    import copy as _copy
    prompt_msgs = _copy.deepcopy(messages)

    # 将 tools_schema 格式化为自然语言描述
    tool_lines = []
    for t in tools_schema:
        func = t.get("function", t)
        name = func.get("name", "unknown")
        desc = func.get("description", "")
        params = func.get("parameters", {}).get("properties", {})
        required = func.get("parameters", {}).get("required", [])
        param_strs = []
        for pname, pinfo in params.items():
            ptype = pinfo.get("type", "any")
            pdesc = pinfo.get("description", "")
            req_mark = "(required)" if pname in required else "(optional)"
            param_strs.append(f"    {pname}: {ptype} {req_mark} — {pdesc}")
        param_text = "\n".join(param_strs) if param_strs else "    (no parameters)"
        tool_lines.append(f"- {name}: {desc}\n  Parameters:\n{param_text}")

    tools_text = "\n".join(tool_lines)
    system_text = PLAN_SYSTEM_PROMPT.format(tools_schema_text=tools_text)

    if prompt_msgs and prompt_msgs[0].get("role") == "system":
        prompt_msgs[0]["content"] += "\n\n" + system_text
    else:
        prompt_msgs.insert(0, {"role": "system", "content": system_text.strip()})

    # 在最后一条 user message 追加格式提醒
    for msg in reversed(prompt_msgs):
        if msg.get("role") == "user":
            msg["content"] += (
                "\n\nIMPORTANT: Output a JSON plan object now. "
                'First character must be "{{", last must be "}}". '
                "No markdown, no backticks, no explanations outside JSON."
            )
            break

    return prompt_msgs


def parse_plan_output(raw_text: str) -> dict:
    """解析模型输出的计划 JSON"""
    text = raw_text.strip()
    # Layer 1: direct JSON
    try:
        parsed = json.loads(text)
        return _validate_plan(parsed)
    except (json.JSONDecodeError, ValueError):
        pass
    # Layer 2: extract JSON from backtick blocks
    import re
    m = re.search(r'\{[\s\S]*\}', text)
    if m:
        try:
            parsed = json.loads(m.group(0))
            return _validate_plan(parsed)
        except (json.JSONDecodeError, ValueError):
            pass
    # Fallback: return as error
    return {"plan": [], "content": "", "parse_error": True, "raw_text": text}


def _validate_plan(parsed: dict) -> dict:
    """验证计划格式"""
    plan = parsed.get("plan", [])
    content = parsed.get("content", "")
    if not isinstance(plan, list):
        raise ValueError("plan must be an array")
    for i, step in enumerate(plan):
        if not isinstance(step, dict):
            raise ValueError(f"plan step {i} must be an object")
        if "tool" not in step and "name" in step:
            step["tool"] = step["name"]
        for k in ("step", "tool", "args"):
            if k not in step:
                raise ValueError(f"plan step {i} missing key: {k}")
    return {"plan": plan, "content": content, "parse_error": False}


def simulate_tool_execution(tool_name: str, args: dict) -> dict:
    """模拟工具执行（独立演示用，不依赖 B2/B3）"""
    return {
        "tool_name": tool_name,
        "args": args,
        "status": "success",
        "output": f"[Simulated] Tool '{tool_name}' executed with args: {json.dumps(args, ensure_ascii=False)}",
        "executed_at": _now_iso(),
    }


def run_plan_execute(
    model_config: str,
    messages: list[dict],
    tools_schema: list[dict],
    outdir: str,
    model_override: str | None = None,
) -> dict:
    """运行完整的 Plan-and-Execute 流程"""
    from b4_local_agent_llm import generate_ai_message

    outdir_path = _ensure_dir(Path(outdir))
    result = {
        "mode": "plan_execute",
        "started_at": _now_iso(),
        "phases": {},
    }

    # ---- Phase 1: 生成计划 ----
    print("=" * 60)
    print("[Plan-Execute] Phase 1: Generating plan...")
    plan_messages = build_plan_execute_messages(messages, tools_schema)

    phase1_result = generate_ai_message(
        model_config=model_config,
        messages=plan_messages,
        tools_schema=tools_schema,
        mode="prompt_json",
        artifact_dir=str(outdir_path),
        artifact_stem="phase1_plan",
        model_override=model_override,
    )
    result["phases"]["plan_generation"] = {
        "ai_message": phase1_result["ai_message"],
        "status": phase1_result["status"],
    }

    # 解析计划
    raw_text_path = outdir_path / "phase1_plan_raw_model_output.json"
    if raw_text_path.exists():
        raw_data = read_json(raw_text_path)
        plan_data = parse_plan_output(raw_data.get("raw_text", ""))
    else:
        plan_data = {"plan": [], "content": "", "parse_error": True}

    result["phases"]["plan_parsed"] = plan_data
    plan = plan_data.get("plan", [])

    if not plan:
        print("[Plan-Execute] Model chose direct answer (no plan needed).")
        result["final_answer"] = phase1_result["ai_message"]
        write_json(result, outdir_path / "plan_execute_result.json")
        return result

    print(f"[Plan-Execute] Plan generated: {len(plan)} step(s)")
    for step in plan:
        print(f"  Step {step.get('step')}: {step.get('tool')} — {step.get('reason', 'no reason')}")

    # ---- Phase 2: 模拟执行计划 ----
    print("\n[Plan-Execute] Phase 2: Executing plan steps...")
    tool_results = []
    for step in plan:
        tool_name = step.get("tool", step.get("name", "unknown"))
        args = step.get("args", {})
        print(f"  Executing step {step.get('step')}: {tool_name}({json.dumps(args, ensure_ascii=False)})")
        tr = simulate_tool_execution(tool_name, args)
        tool_results.append(tr)
        print(f"    -> {tr['status']}")

    result["phases"]["tool_execution"] = {
        "steps": len(tool_results),
        "results": tool_results,
    }

    # ---- Phase 3: 基于工具结果生成最终回答 ----
    print("\n[Plan-Execute] Phase 3: Generating final answer from tool results...")

    final_messages = copy.deepcopy(messages)
    # 添加计划的 assistant message 和所有 tool results
    for i, tr in enumerate(tool_results):
        call_id = f"plan_call_{i + 1:03d}"
        final_messages.append({
            "role": "assistant",
            "content": "",
            "tool_calls": [{
                "id": call_id,
                "name": tr["tool_name"],
                "args": tr["args"],
            }],
        })
        final_messages.append({
            "role": "tool",
            "tool_call_id": call_id,
            "name": tr["tool_name"],
            "content": json.dumps(tr, ensure_ascii=False),
            "status": "success",
        })

    phase3_result = generate_ai_message(
        model_config=model_config,
        messages=final_messages,
        tools_schema=tools_schema,
        mode="prompt_json",
        artifact_dir=str(outdir_path),
        artifact_stem="phase3_final",
        model_override=model_override,
    )
    result["phases"]["final_answer"] = {
        "ai_message": phase3_result["ai_message"],
        "status": phase3_result["status"],
    }
    result["final_answer"] = phase3_result["ai_message"]

    result["completed_at"] = _now_iso()
    result["status"] = "success"

    write_json(result, outdir_path / "plan_execute_result.json")
    print(f"\n[Plan-Execute] Done. Results saved to {outdir_path}")
    return result


# ============================================================
# Extension 4: Prompt 注入策略对比
# ============================================================

class PromptStrategy(enum.Enum):
    JSON_IN_SYSTEM = "json_in_system"    # 当前默认方式
    NL_IN_SYSTEM = "nl_in_system"        # 自然语言在 system
    JSON_IN_USER = "json_in_user"        # JSON 在 user message
    FEW_SHOT = "few_shot"                # 带工具调用示例


# 测试用例
TEST_CASES: list[dict] = [
    {
        "id": "tc_calc",
        "user": "帮我计算 23 乘以 17 加 9 等于多少",
        "expected_tool": "calculator",
        "expected_args": {"expression": "23*17+9"},
    },
    {
        "id": "tc_read",
        "user": "请读取 test.txt 文件的内容",
        "expected_tool": "file_reader",
        "expected_args": {"path": "test.txt"},
    },
    {
        "id": "tc_search",
        "user": "搜索项目里包含 Agent 这个词的文件",
        "expected_tool": "local_file_search",
        "expected_args": {"query": "Agent"},
    },
    {
        "id": "tc_table",
        "user": "分析 data/tables/sample.csv 这个表格",
        "expected_tool": "table_analyzer",
        "expected_args": {"path": "data/tables/sample.csv"},
    },
    {
        "id": "tc_convert",
        "user": "把 Hello World 转换成 markdown 格式",
        "expected_tool": "format_converter",
        "expected_args": {"text": "Hello World", "target_format": "markdown"},
    },
    {
        "id": "tc_code",
        "user": "用 Python 计算 1 到 100 的和",
        "expected_tool": "code_executor",
        "expected_args": {},
    },
]


def _format_tools_natural(tools_schema: list[dict]) -> str:
    """将 tools_schema 格式化为自然语言描述"""
    lines = []
    for t in tools_schema:
        func = t.get("function", t)
        name = func.get("name", "unknown")
        desc = func.get("description", "")
        params = func.get("parameters", {}).get("properties", {})
        required = func.get("parameters", {}).get("required", [])
        param_strs = []
        for pname, pinfo in params.items():
            ptype = pinfo.get("type", "any")
            pdesc = pinfo.get("description", "")
            req = "[必填]" if pname in required else "[可选]"
            param_strs.append(f"  {pname}({ptype}){req}: {pdesc}")
        param_text = "\n".join(param_strs) if param_strs else "  无参数"
        lines.append(f"工具: {name}\n描述: {desc}\n参数:\n{param_text}\n")
    return "\n".join(lines)


def _format_tools_fewshot(tools_schema: list[dict]) -> str:
    """生成包含示例的工具描述"""
    example_calls = {
        "calculator": '{"tool_calls":[{"id":"call_001","name":"calculator","args":{"expression":"23*17+9"}}]}',
        "file_reader": '{"tool_calls":[{"id":"call_001","name":"file_reader","args":{"path":"docs/intro.txt","max_chars":2000}}]}',
        "local_file_search": '{"tool_calls":[{"id":"call_001","name":"local_file_search","args":{"query":"Agent","root_dir":"/data"}}]}',
        "table_analyzer": '{"tool_calls":[{"id":"call_001","name":"table_analyzer","args":{"path":"data.csv","max_rows_preview":10}}]}',
        "format_converter": '{"tool_calls":[{"id":"call_001","name":"format_converter","args":{"text":"Hello","target_format":"markdown"}}]}',
        "code_executor": '{"tool_calls":[{"id":"call_001","name":"code_executor","args":{"code":"result = sum(range(101))"}}]}',
    }
    lines = ["## Available Tools (with usage examples)\n"]
    for t in tools_schema:
        func = t.get("function", t)
        name = func.get("name", "unknown")
        desc = func.get("description", "")
        example = example_calls.get(name, f'{{"tool_calls":[{{"id":"call_001","name":"{name}","args":{{}}}}]}}')
        lines.append(f"### {name}\n{desc}\n\nExample usage:\n```json\n{example}\n```\n")
    return "\n".join(lines)


def build_messages_for_strategy(
    user_message: str,
    tools_schema: list[dict],
    strategy: PromptStrategy,
) -> list[dict]:
    """根据策略构造 prompt messages"""
    base_system = "You are a tool-using assistant. When the user asks a question, decide whether to call a tool or answer directly."

    if strategy == PromptStrategy.JSON_IN_SYSTEM:
        tools_text = json.dumps(tools_schema, ensure_ascii=False)
        system = (
            base_system
            + "\n\nAvailable tools (JSON schema):\n"
            + tools_text
            + "\n\nOUTPUT FORMAT: Output ONLY a valid JSON object. "
            + 'First character "{{", last "}}". No markdown, no backticks.\n'
            + 'To call a tool: {{"content":"","tool_calls":[{{"id":"call_001","name":"tool_name","args":{{...}}}}]}}\n'
            + 'To answer directly: {{"content":"your answer","tool_calls":[]}}'
        )
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user_message},
        ]

    elif strategy == PromptStrategy.NL_IN_SYSTEM:
        tools_text = _format_tools_natural(tools_schema)
        system = (
            base_system
            + "\n\nAvailable tools:\n"
            + tools_text
            + "\nOUTPUT FORMAT: Output ONLY a valid JSON object. "
            + 'First character "{{", last "}}". No markdown, no backticks.\n'
            + 'Tool call: {{"content":"","tool_calls":[{{"id":"call_001","name":"tool_name","args":{{...}}}}]}}\n'
            + 'Direct answer: {{"content":"your answer","tool_calls":[]}}'
        )
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user_message},
        ]

    elif strategy == PromptStrategy.JSON_IN_USER:
        tools_text = json.dumps(tools_schema, ensure_ascii=False)
        system = (
            base_system
            + "\n\nOUTPUT FORMAT: Output ONLY a valid JSON object. "
            + 'First character "{{", last "}}". No markdown, no backticks.'
        )
        user_with_tools = (
            user_message
            + "\n\n--- Available Tools ---\n"
            + tools_text
            + "\n\nRespond with a JSON object. "
            + 'Tool call: {{"content":"","tool_calls":[{{"id":"call_001","name":"tool_name","args":{{...}}}}]}}\n'
            + 'Direct answer: {{"content":"your answer","tool_calls":[]}}'
        )
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user_with_tools},
        ]

    elif strategy == PromptStrategy.FEW_SHOT:
        tools_text = _format_tools_fewshot(tools_schema)
        system = (
            base_system
            + "\n\n"
            + tools_text
            + "\n\nOUTPUT FORMAT: Output ONLY a valid JSON object. "
            + 'First character "{{", last "}}". No markdown, no backticks.\n'
            + 'Tool call: {{"content":"","tool_calls":[{{"id":"call_001","name":"tool_name","args":{{...}}}}]}}\n'
            + 'Direct answer: {{"content":"your answer","tool_calls":[]}}'
        )
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user_message},
        ]

    else:
        raise ValueError(f"Unknown strategy: {strategy}")


def evaluate_tool_call(ai_message: dict, expected: dict) -> dict:
    """评估工具调用是否正确"""
    tool_calls = ai_message.get("tool_calls", [])
    if not tool_calls:
        return {
            "tool_correct": False,
            "args_correct": False,
            "fully_correct": False,
            "detail": "no tool_calls in response",
        }

    tc = tool_calls[0]
    actual_tool = tc.get("name", "")
    actual_args = tc.get("args", {})

    tool_correct = actual_tool == expected.get("tool", "")
    args_correct = True
    expected_args = expected.get("args", {})
    for k, v in expected_args.items():
        if k not in actual_args or str(actual_args[k]) != str(v):
            args_correct = False
            break

    return {
        "tool_correct": tool_correct,
        "args_correct": args_correct,
        "fully_correct": tool_correct and args_correct,
        "actual_tool": actual_tool,
        "actual_args": actual_args,
        "expected_tool": expected.get("tool"),
        "expected_args": expected_args,
    }


def run_prompt_comparison(
    model_config: str,
    tools_schema: list[dict],
    outdir: str,
    model_override: str | None = None,
    strategies: list[str] | None = None,
) -> dict:
    """运行 Prompt 策略对比实验"""
    from b4_local_agent_llm import generate_ai_message

    outdir_path = _ensure_dir(Path(outdir))

    if strategies is None:
        strategies = [s.value for s in PromptStrategy]

    results = {
        "experiment": "prompt_strategy_comparison",
        "started_at": _now_iso(),
        "model": model_override or model_config,
        "strategies": {},
        "summary": {},
    }

    total = len(strategies) * len(TEST_CASES)
    current = 0
    print(f"\n{'=' * 60}")
    print(f"Prompt Strategy Comparison: {len(strategies)} strategies x {len(TEST_CASES)} cases = {total} tests")
    print(f"{'=' * 60}")

    for strategy_name in strategies:
        strategy = PromptStrategy(strategy_name)
        strategy_dir = _ensure_dir(outdir_path / strategy_name)
        strategy_results = {"strategy": strategy_name, "cases": {}, "metrics": {}}

        print(f"\n--- Strategy: {strategy_name} ---")
        correct = 0

        for tc in TEST_CASES:
            current += 1
            tc_id = tc["id"]
            print(f"  [{current}/{total}] {tc_id}: {tc['user'][:40]}...", end=" ", flush=True)

            messages = build_messages_for_strategy(tc["user"], tools_schema, strategy)

            try:
                t0 = time.time()
                llm_result = generate_ai_message(
                    model_config=model_config,
                    messages=messages,
                    tools_schema=tools_schema,
                    mode="prompt_json",
                    artifact_dir=str(strategy_dir),
                    artifact_stem=tc_id,
                    model_override=model_override,
                )
                elapsed = time.time() - t0

                eval_result = evaluate_tool_call(llm_result["ai_message"], {
                    "tool": tc["expected_tool"],
                    "args": tc["expected_args"],
                })
                eval_result["elapsed_ms"] = round(elapsed * 1000)
                eval_result["status"] = llm_result["status"]

                if eval_result["fully_correct"]:
                    correct += 1
                    print("OK")
                elif eval_result["tool_correct"]:
                    print(f"TOOL_OK (args mismatch: expected {tc['expected_args']}, got {eval_result['actual_args']})")
                else:
                    print(f"FAIL (expected {tc['expected_tool']}, got {eval_result['actual_tool']})")

            except Exception as exc:
                eval_result = {
                    "tool_correct": False, "args_correct": False, "fully_correct": False,
                    "error": str(exc), "elapsed_ms": 0, "status": "error",
                }
                print(f"ERROR: {exc}")

            strategy_results["cases"][tc_id] = eval_result

        strategy_results["metrics"] = {
            "total": len(TEST_CASES),
            "fully_correct": correct,
            "accuracy": round(correct / len(TEST_CASES), 3),
        }
        results["strategies"][strategy_name] = strategy_results
        print(f"  -> Accuracy: {correct}/{len(TEST_CASES)} = {strategy_results['metrics']['accuracy']:.1%}")

    # 生成汇总
    results["summary"] = {
        s: results["strategies"][s]["metrics"]["accuracy"]
        for s in strategies
    }
    results["completed_at"] = _now_iso()

    write_json(results, outdir_path / "prompt_comparison_results.json")
    print(f"\nResults saved to {outdir_path / 'prompt_comparison_results.json'}")

    # 打印对比表
    print(f"\n{'=' * 60}")
    print("SUMMARY: Prompt Strategy Comparison")
    print(f"{'=' * 60}")
    print(f"{'Strategy':<25} {'Accuracy':>10}")
    print("-" * 37)
    for s in strategies:
        acc = results["summary"][s]
        print(f"{s:<25} {acc:>9.1%}")
    best = max(results["summary"], key=results["summary"].get)
    print(f"\nBest: {best} ({results['summary'][best]:.1%})")

    return results


# ============================================================
# Extension 5: 跨模型对比
# ============================================================

def run_model_comparison(
    model_config: str,
    tools_schema: list[dict],
    outdir: str,
    models: list[str] | None = None,
) -> dict:
    """运行跨模型工具调用对比实验"""
    from b4_local_agent_llm import generate_ai_message

    outdir_path = _ensure_dir(Path(outdir))

    if models is None:
        # 默认用所有可用模型（挑 3-4 个最相关的）
        models = ["Qwen3.5-4B", "Qwen3-1.7B", "Qwen1.5-0.5B-Chat"]

    results = {
        "experiment": "cross_model_comparison",
        "started_at": _now_iso(),
        "models": {},
        "summary_matrix": {},
    }

    total = len(models) * len(TEST_CASES)
    current = 0
    print(f"\n{'=' * 60}")
    print(f"Cross-Model Comparison: {len(models)} models x {len(TEST_CASES)} cases = {total} tests")
    print(f"{'=' * 60}")

    for model_name in models:
        model_path = _resolve_model_path(model_name)
        model_dir = _ensure_dir(outdir_path / model_name.replace(".", "_").replace("-", "_"))
        model_results = {
            "model": model_name,
            "path": model_path,
            "cases": {},
            "metrics": {},
        }

        print(f"\n{'=' * 40}")
        print(f"Model: {model_name}")
        print(f"Path: {model_path}")
        print(f"{'=' * 40}")

        correct_tool = 0
        correct_args = 0
        parse_success = 0
        total_elapsed = 0.0

        for tc in TEST_CASES:
            current += 1
            tc_id = tc["id"]
            print(f"  [{current}/{total}] {tc_id}: {tc['user'][:40]}...", end=" ", flush=True)

            messages = build_messages_for_strategy(
                tc["user"], tools_schema, PromptStrategy.JSON_IN_SYSTEM
            )

            try:
                t0 = time.time()
                llm_result = generate_ai_message(
                    model_config=model_config,
                    messages=messages,
                    tools_schema=tools_schema,
                    mode="prompt_json",
                    artifact_dir=str(model_dir),
                    artifact_stem=tc_id,
                    model_override=model_path,
                )
                elapsed = time.time() - t0
                total_elapsed += elapsed

                eval_result = evaluate_tool_call(llm_result["ai_message"], {
                    "tool": tc["expected_tool"],
                    "args": tc["expected_args"],
                })
                eval_result["elapsed_ms"] = round(elapsed * 1000)
                eval_result["inference_time_ms"] = round(elapsed * 1000)
                eval_result["status"] = llm_result["status"]

                if llm_result["status"] == "success":
                    parse_success += 1
                if eval_result["tool_correct"]:
                    correct_tool += 1
                if eval_result["args_correct"]:
                    correct_args += 1

                status_char = "OK" if eval_result["fully_correct"] else ("TOOL" if eval_result["tool_correct"] else "FAIL")
                print(f"{status_char} ({elapsed*1000:.0f}ms)")

            except Exception as exc:
                eval_result = {
                    "tool_correct": False, "args_correct": False, "fully_correct": False,
                    "error": str(exc), "elapsed_ms": 0, "status": "error",
                }
                print(f"ERROR: {exc}")

            model_results["cases"][tc_id] = eval_result

        n = len(TEST_CASES)
        avg_time = total_elapsed / n if n > 0 else 0
        model_results["metrics"] = {
            "total_cases": n,
            "parse_success_rate": round(parse_success / n, 3),
            "tool_accuracy": round(correct_tool / n, 3),
            "args_accuracy": round(correct_args / n, 3),
            "avg_inference_ms": round(avg_time * 1000),
            "total_elapsed_ms": round(total_elapsed * 1000),
        }
        results["models"][model_name] = model_results

        print(f"  Tool Accuracy: {correct_tool}/{n} = {model_results['metrics']['tool_accuracy']:.1%}")
        print(f"  Args Accuracy: {correct_args}/{n} = {model_results['metrics']['args_accuracy']:.1%}")
        print(f"  Avg Time: {avg_time*1000:.0f}ms")

    # 汇总矩阵
    metrics = ["tool_accuracy", "args_accuracy", "parse_success_rate", "avg_inference_ms"]
    for metric in metrics:
        results["summary_matrix"][metric] = {
            model: results["models"][model]["metrics"].get(metric, 0)
            for model in models
        }

    results["completed_at"] = _now_iso()
    write_json(results, outdir_path / "model_comparison_results.json")
    print(f"\nResults saved to {outdir_path / 'model_comparison_results.json'}")

    # 打印对比表
    print(f"\n{'=' * 80}")
    print("SUMMARY: Cross-Model Comparison")
    print(f"{'=' * 80}")
    header = f"{'Model':<25} {'Tool Acc':>10} {'Args Acc':>10} {'Parse OK':>10} {'Avg Time':>12}"
    print(header)
    print("-" * len(header))
    for model_name in models:
        m = results["models"][model_name]["metrics"]
        print(f"{model_name:<25} {m['tool_accuracy']:>9.1%} {m['args_accuracy']:>9.1%} "
              f"{m['parse_success_rate']:>9.1%} {m['avg_inference_ms']:>9.0f}ms")

    return results


# ============================================================
# 一键运行全部
# ============================================================

def run_all_experiments(
    model_config: str,
    tools_schema: str,
    outdir: str,
    models: list[str] | None = None,
) -> dict:
    """一键运行全部进阶实验"""
    outdir_path = Path(outdir)
    tools = read_json(resolve_cli_path(tools_schema))

    all_results = {
        "started_at": _now_iso(),
        "experiments": {},
    }

    # 1. Plan-and-Execute
    print("\n" + "=" * 70)
    print("EXPERIMENT 1/3: Plan-and-Execute")
    print("=" * 70)
    plan_messages = [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "我需要你帮我做两件事：1) 用计算器算 23*17+9 的结果；2) 读取 docs/agent_intro.txt 文件并总结三条要点。"},
    ]
    try:
        pe_result = run_plan_execute(
            model_config=model_config,
            messages=plan_messages,
            tools_schema=tools,
            outdir=str(outdir_path / "plan_execute_real"),
        )
        all_results["experiments"]["plan_execute"] = {"status": pe_result.get("status", "error")}
    except Exception as exc:
        print(f"Plan-Execute failed: {exc}")
        all_results["experiments"]["plan_execute"] = {"status": "error", "message": str(exc)}

    # 2. Prompt Strategy Comparison
    print("\n" + "=" * 70)
    print("EXPERIMENT 2/3: Prompt Strategy Comparison")
    print("=" * 70)
    try:
        pc_result = run_prompt_comparison(
            model_config=model_config,
            tools_schema=tools,
            outdir=str(outdir_path / "prompt_comparison"),
            strategies=["json_in_system", "nl_in_system", "json_in_user", "few_shot"],
        )
        all_results["experiments"]["prompt_comparison"] = {"status": "success", "summary": pc_result.get("summary", {})}
    except Exception as exc:
        print(f"Prompt comparison failed: {exc}")
        all_results["experiments"]["prompt_comparison"] = {"status": "error", "message": str(exc)}

    # 3. Cross-Model Comparison
    print("\n" + "=" * 70)
    print("EXPERIMENT 3/3: Cross-Model Comparison")
    print("=" * 70)
    if models is None:
        models = ["Qwen3.5-4B", "Qwen3-1.7B", "Qwen1.5-0.5B-Chat"]
    try:
        mc_result = run_model_comparison(
            model_config=model_config,
            tools_schema=tools,
            outdir=str(outdir_path / "model_comparison"),
            models=models,
        )
        all_results["experiments"]["model_comparison"] = {"status": "success", "summary": mc_result.get("summary_matrix", {})}
    except Exception as exc:
        print(f"Model comparison failed: {exc}")
        all_results["experiments"]["model_comparison"] = {"status": "error", "message": str(exc)}

    all_results["completed_at"] = _now_iso()
    write_json(all_results, outdir_path / "all_experiments_results.json")
    print(f"\n{'=' * 70}")
    print("ALL EXPERIMENTS COMPLETE")
    print(f"Results: {outdir_path / 'all_experiments_results.json'}")
    return all_results


# ============================================================
# CLI
# ============================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="B4 Advanced Experiments Framework")
    sub = parser.add_subparsers(dest="command", required=True)

    # plan-execute
    pe = sub.add_parser("plan-execute", help="Run Plan-and-Execute experiment")
    pe.add_argument("--model_config", required=True)
    pe.add_argument("--messages", required=True)
    pe.add_argument("--tools_schema", required=True)
    pe.add_argument("--model_override", default=None)
    pe.add_argument("--outdir", required=True)

    # prompt-compare
    pc = sub.add_parser("prompt-compare", help="Compare prompt injection strategies")
    pc.add_argument("--model_config", required=True)
    pc.add_argument("--tools_schema", required=True)
    pc.add_argument("--model_override", default=None)
    pc.add_argument("--strategies", default=None, help="Comma-separated: json_in_system,nl_in_system,json_in_user,few_shot")
    pc.add_argument("--outdir", required=True)

    # model-compare
    mc = sub.add_parser("model-compare", help="Compare tool calling across models")
    mc.add_argument("--model_config", required=True)
    mc.add_argument("--tools_schema", required=True)
    mc.add_argument("--models", default=None, help="Comma-separated model names or paths")
    mc.add_argument("--outdir", required=True)

    # all
    al = sub.add_parser("all", help="Run all experiments")
    al.add_argument("--model_config", required=True)
    al.add_argument("--tools_schema", default="../data/messages/tools_schema_basic.json")
    al.add_argument("--models", default=None, help="Comma-separated: Qwen3.5-4B,Qwen3-1.7B,Qwen1.5-0.5B-Chat")
    al.add_argument("--outdir", required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        if args.command == "plan-execute":
            run_plan_execute(
                model_config=str(resolve_cli_path(args.model_config)),
                messages=read_json(resolve_cli_path(args.messages)),
                tools_schema=read_json(resolve_cli_path(args.tools_schema)),
                outdir=str(resolve_cli_path(args.outdir)),
                model_override=args.model_override,
            )

        elif args.command == "prompt-compare":
            strategies = None
            if args.strategies:
                strategies = [s.strip() for s in args.strategies.split(",")]
            run_prompt_comparison(
                model_config=str(resolve_cli_path(args.model_config)),
                tools_schema=read_json(resolve_cli_path(args.tools_schema)),
                outdir=str(resolve_cli_path(args.outdir)),
                model_override=args.model_override,
                strategies=strategies,
            )

        elif args.command == "model-compare":
            models = None
            if args.models:
                models = [m.strip() for m in args.models.split(",")]
            run_model_comparison(
                model_config=str(resolve_cli_path(args.model_config)),
                tools_schema=read_json(resolve_cli_path(args.tools_schema)),
                outdir=str(resolve_cli_path(args.outdir)),
                models=models,
            )

        elif args.command == "all":
            models = None
            if hasattr(args, "models") and args.models:
                models = [m.strip() for m in args.models.split(",")]
            run_all_experiments(
                model_config=str(resolve_cli_path(args.model_config)),
                tools_schema=args.tools_schema,
                outdir=str(resolve_cli_path(args.outdir)),
                models=models,
            )

        return 0
    except Exception as exc:
        print(f"fatal: {type(exc).__name__}: {exc}", file=sys.stderr)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
