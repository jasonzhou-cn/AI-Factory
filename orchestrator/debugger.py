"""AI Factory - Bug 诊断器：防回归 + 防原地打转."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional


@dataclass
class FixAttempt:
    """一次修复尝试."""
    attempt: int = 0
    approach: str = ""               # AI 描述的修复策略
    diff_summary: str = ""           # 改动摘要
    error_message: str = ""          # 测试失败的错误信息
    changed_files: list[str] = field(default_factory=list)
    changed_lines: list[int] = field(default_factory=list)


@dataclass
class DiagnosisReport:
    """诊断报告."""
    task_id: str = ""
    root_cause: str = ""
    affected_files: list[str] = field(default_factory=list)
    fix_suggestion: str = ""
    is_spinning: bool = False
    spinning_reason: str = ""
    recommended_action: str = ""     # continue / switch_strategy / escalate


def is_spinning(fix_history: list[FixAttempt]) -> tuple[bool, str]:
    """检测 AI 是否在原地打转."""
    if len(fix_history) < 2:
        return False, ""

    last = fix_history[-1]
    prev = fix_history[-2]

    reasons = []

    # 1. 错误信息相似度
    if last.error_message and prev.error_message:
        similarity = SequenceMatcher(
            None,
            last.error_message[:300],
            prev.error_message[:300],
        ).ratio()
        if similarity > 0.7:
            reasons.append(f"错误信息相似度 {similarity:.0%}（连续两轮报同样的错）")

    # 2. 改动位置重叠
    if last.changed_files and prev.changed_files:
        overlap = set(last.changed_files) & set(prev.changed_files)
        if overlap and len(last.changed_files) <= 2 and len(prev.changed_files) <= 2:
            reasons.append(f"改动位置重叠：{', '.join(overlap)}")

    # 3. 改动都很小且在同一区域
    if last.changed_lines and prev.changed_lines:
        last_range = max(last.changed_lines) - min(last.changed_lines) if last.changed_lines else 0
        prev_range = max(prev.changed_lines) - min(prev.changed_lines) if prev.changed_lines else 0
        if last_range < 10 and prev_range < 10:
            reasons.append("连续两轮改动范围都很小（< 10 行），可能在同一个地方加加减减")

    # 4. 策略描述相似
    if last.approach and prev.approach:
        strategy_sim = SequenceMatcher(
            None,
            last.approach.lower(),
            prev.approach.lower(),
        ).ratio()
        if strategy_sim > 0.6:
            reasons.append(f"修复策略相似度 {strategy_sim:.0%}（可能在用同一种思路反复试）")

    is_stuck = len(reasons) >= 2
    reason_text = "; ".join(reasons) if reasons else ""

    return is_stuck, reason_text


def build_diagnosis_prompt(task, fix_history: list[FixAttempt], error_log: str) -> str:
    """构建诊断提示词（强制 AI 先分析再动手）."""
    history_text = ""
    for attempt in fix_history:
        history_text += (
            f"\n- 第 {attempt.attempt} 轮：策略={attempt.approach}, "
            f"错误={attempt.error_message[:100]}"
        )

    return f"""
## 诊断模式（先分析，不许改代码）

你已经尝试修复这个 bug {len(fix_history)} 次了，但还没成功。

### 请先回答以下问题（写完分析再动手）：

1. **复现**：这个 bug 的最小复现步骤是什么？（如果已有测试，指出哪个测试失败）

2. **根因**：错误信息 `{error_log[:200]}` 的根本原因是什么？
   不要说"参数不对"，要说"为什么参数会不对"。

3. **影响范围**：这个问题影响哪些文件/模块？

4. **之前的尝试为什么失败**：{history_text}

5. **新策略**：你准备用什么不同的方法？为什么之前的方法不行？

### 约束：
- 不许在分析完成之前修改任何文件
- 如果分析后发现需要改的范围很大（>20 行），先报告给人
- 如果分析后仍不确定，输出 "ESCALATE: 需要人工介入" 并说明原因
"""


def build_regression_check_prompt(task, changed_files: list[str]) -> str:
    """构建回归检查提示词."""
    files_text = ", ".join(changed_files) if changed_files else "无"
    return f"""
## 回归检查

你刚刚修改了以下文件：{files_text}

在修改之前，请回答：
1. 这些文件被哪些其他模块/文件引用？（用 grep 或搜索确认）
2. 你的修改会影响哪些调用方？
3. 有没有已有的测试覆盖这些调用方？

修改之后：
4. 跑全量测试（不只是你新写的测试）
5. 如果全量测试中有任何失败，立即报告，不要继续
"""
