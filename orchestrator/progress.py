"""AI Factory - 长任务执行器：防止 AI 在长任务中卡住或偷懒."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class SubStep:
    """子步骤定义."""
    index: int = 0
    description: str = ""
    verification: str = ""             # 怎么验证这步做完了
    status: str = "pending"            # pending / in_progress / done / failed
    result: str = ""


@dataclass
class TaskPlan:
    """长任务的执行计划（强制拆分）."""
    task_id: str = ""
    total_steps: int = 0
    steps: list[SubStep] = field(default_factory=list)
    current_step: int = 0
    started_at: str = ""
    last_progress_at: str = ""         # 最后一次有进展的时间
    stall_count: int = 0               # 连续无进展的检查次数


def decompose_task(task_description: str, acceptance_criteria: list[str]) -> TaskPlan:
    """将长任务拆分成可验证的子步骤.

    规则：
    1. 每个子步骤必须有明确的"完成验证"
    2. 子步骤之间有依赖顺序
    3. 每个子步骤 ≤ 30 分钟人工等价工作量
    """
    # 基于验收条件自动拆分
    steps = []
    for i, criteria in enumerate(acceptance_criteria):
        steps.append(SubStep(
            index=i,
            description=f"实现：{criteria[:80]}",
            verification=f"验证：{criteria[:80]}",
        ))

    # 如果没有验收条件，按通用流程拆分
    if not steps:
        steps = [
            SubStep(0, "读取和理解相关代码", "能说出相关模块的功能"),
            SubStep(1, "实现核心功能", "代码能运行不报错"),
            SubStep(2, "写测试", "测试能跑且通过"),
            SubStep(3, "清理和优化", "无 lint 错误，代码整洁"),
        ]

    return TaskPlan(
        task_id="",
        total_steps=len(steps),
        steps=steps,
        started_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
        last_progress_at=time.strftime("%Y-%m-%dT%H:%M:%S"),
    )


def check_stall(plan: TaskPlan, stall_threshold_seconds: int = 300) -> tuple[bool, str]:
    """检测是否卡住了.

    判断标准：
    1. 距离上次进展超过阈值（默认 5 分钟）
    2. 当前步骤的状态长时间没有变化
    """
    if not plan.last_progress_at:
        return False, ""

    try:
        last = time.mktime(time.strptime(plan.last_progress_at, "%Y-%m-%dT%H:%M:%S"))
        elapsed = time.time() - last

        if elapsed > stall_threshold_seconds:
            current = plan.steps[plan.current_step] if plan.current_step < len(plan.steps) else None
            step_desc = current.description if current else "未知"
            return True, (
                f"任务卡住了！已 {elapsed/60:.0f} 分钟没有进展。"
                f"卡在步骤 {plan.current_step + 1}/{plan.total_steps}: {step_desc}"
            )
    except Exception:
        pass

    return False, ""


def build_step_by_step_prompt(plan: TaskPlan, full_context: str) -> str:
    """构建分步骤执行的提示词.

    关键：不让 AI 自由发挥一整块，而是强制它一步一步来。
    """
    current = plan.steps[plan.current_step] if plan.current_step < len(plan.steps) else None

    steps_overview = ""
    for step in plan.steps:
        icon = {"pending": "⏳", "in_progress": "🔄", "done": "✅", "failed": "❌"}.get(step.status, "?")
        marker = " ← 当前" if step.index == plan.current_step else ""
        steps_overview += f"  {icon} {step.index + 1}. {step.description}{marker}\n"

    verification = current.verification if current else "无"

    return f"""
## 分步骤执行模式

### 总进度（{plan.current_step + 1}/{plan.total_steps}）
{steps_overview}

### 当前步骤：{plan.current_step + 1}
{current.description if current else "无"}

### 完成验证：{verification}

### 执行约束：
1. 只做当前这一步，不要跳步
2. 做完后用以下格式确认：
   ```
   STEP_DONE: <当前步骤编号>
   VERIFICATION: <验证结果>
   ```
3. 如果遇到阻塞无法完成，用：
   ```
   STEP_BLOCKED: <原因>
   ```
4. 不要在确认前就开始做下一步
"""


def advance_step(plan: TaskPlan, step_result: str, success: bool) -> TaskPlan:
    """推进到下一步."""
    if plan.current_step < len(plan.steps):
        plan.steps[plan.current_step].status = "done" if success else "failed"
        plan.steps[plan.current_step].result = step_result

    if success:
        plan.current_step += 1
        plan.last_progress_at = time.strftime("%Y-%m-%dT%H:%M:%S")
        plan.stall_count = 0
    else:
        plan.stall_count += 1

    return plan


def build_stall_recovery_prompt(plan: TaskPlan) -> str:
    """卡住时的恢复提示词."""
    current = plan.steps[plan.current_step] if plan.current_step < len(plan.steps) else None

    return f"""
## ⚠️ 检测到任务卡住

你已经在这个步骤上停留了很长时间：
**步骤 {plan.current_step + 1}**: {current.description if current else "未知"}

### 请立即做以下任一：
1. 如果能继续 → 完成当前步骤并输出 STEP_DONE
2. 如果卡住了 → 输出 STEP_BLOCKED 并说明原因
3. 如果需要更多信息 → 输出 NEED_HELP 并说明需要什么

### 不要：
- 默默继续做其他事情
- 重新开始已经做过的步骤
- 忽略这个提示
"""
