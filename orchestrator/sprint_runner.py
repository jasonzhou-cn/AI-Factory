"""AI Factory - Sprint 状态机（集成 checkpoint + 进度追踪 + 断线恢复）."""
from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from .models import SprintState, Task, TaskStatus, SprintPhase, ReviewDecision, TestResult, TaskType
from .memory import Memory
from .reviewer import review_tasks
from .checkpoint import CheckpointManager, Checkpoint
from .progress import TaskPlan, decompose_task, check_stall, build_step_by_step_prompt, advance_step, build_stall_recovery_prompt
from .debugger import is_spinning, build_diagnosis_prompt, FixAttempt
from .design import (
    DesignTask, DesignPhase, DesignConstraints, DesignOption,
    build_reference_prompt, build_constraint_questions,
    build_prototype_prompt, build_revision_prompt,
    format_options_for_display, format_constraints_summary,
)

logger = logging.getLogger("ai_factory.sprint")


def run_command(cmd: str, cwd: str, timeout: int = 120) -> tuple[int, str]:
    """执行 shell 命令，返回 (returncode, output)."""
    try:
        result = subprocess.run(
            cmd, shell=True, cwd=cwd,
            capture_output=True, text=True, timeout=timeout,
        )
        output = result.stdout + result.stderr
        return result.returncode, output
    except subprocess.TimeoutExpired:
        return -1, f"Command timed out after {timeout}s"
    except Exception as e:
        return -1, str(e)


# ── Agent 执行（集成 checkpoint + stall 检测）─────────────

def run_agent_with_checkpoint(
    state: SprintState,
    task: Task,
    ckpt_mgr: CheckpointManager,
    resume_checkpoint: Optional[Checkpoint] = None,
) -> str:
    """调用 AI Agent 执行任务，带 checkpoint 和掉线恢复."""

    memory = Memory(state.project_root)
    context = memory.build_agent_context(task)

    # 如果有恢复点，拼接恢复上下文
    if resume_checkpoint:
        resume_prompt = ckpt_mgr.build_resume_prompt(resume_checkpoint)
        context = resume_prompt + "\n\n" + context
        print(f"   🔄 从断点恢复（步骤 {resume_checkpoint.step_index + 1}，已完成 {len(resume_checkpoint.completed_steps)} 步）")

    # 拆分长任务为子步骤
    plan = decompose_task(task.description, task.acceptance_criteria)
    plan.task_id = task.id

    agent_type = state.agent_type.lower()
    full_output = ""
    step_count = 0
    max_steps = plan.total_steps if plan.total_steps > 0 else 10

    # 从恢复点开始
    start_step = resume_checkpoint.step_index if resume_checkpoint else 0

    for step_idx in range(start_step, max_steps):
        plan.current_step = step_idx

        # 保存 checkpoint（每步开始前）
        ckpt = Checkpoint(
            task_id=task.id,
            sprint_number=state.sprint_number,
            phase="executing",
            step_index=step_idx,
            completed_steps=[s.description for s in plan.steps[:step_idx] if s.status == "done"],
            retry_count=task.retry_count,
            agent_output=full_output[-500:] if full_output else "",
        )
        ckpt_mgr.save(ckpt)
        ckpt_mgr.ping(task.id)

        # 构建当前步骤的提示词
        step_prompt = build_step_by_step_prompt(plan, context)

        # 调用 agent
        print(f"   📍 步骤 {step_idx + 1}/{max_steps}: {plan.steps[step_idx].description if step_idx < len(plan.steps) else '收尾'}")

        cmd = _build_agent_command(agent_type, step_prompt, context)
        returncode, output = run_command(cmd, state.project_root, timeout=300)

        # 更新心跳
        ckpt_mgr.ping(task.id)

        if returncode == 0:
            full_output += output
            plan = advance_step(plan, output[-200:], success=True)
            step_count += 1
        else:
            full_output += f"\n[Step {step_idx + 1} failed: {output[-200:]}]"
            plan = advance_step(plan, output[-200:], success=False)

            # 检测是否卡住
            is_stuck, reason = check_stall(plan, stall_threshold_seconds=60)
            if is_stuck:
                print(f"   ⚠️ {reason}")
                # 发送恢复提示词
                recovery_prompt = build_stall_recovery_prompt(plan)
                cmd = _build_agent_command(agent_type, recovery_prompt, context)
                returncode2, output2 = run_command(cmd, state.project_root, timeout=120)
                full_output += output2
                ckpt_mgr.ping(task.id)

                if plan.stall_count >= 2:
                    print(f"   🚫 连续卡住 {plan.stall_count} 次，升级到人工")
                    break

    # 任务完成，清除 checkpoint
    ckpt_mgr.clear(task.id)

    if step_count > 0:
        return f"Agent completed {step_count}/{max_steps} steps.\n{full_output[-1000:]}"
    else:
        return f"Agent failed. No steps completed.\n{full_output[-1000:]}"


def _build_agent_command(agent_type: str, prompt: str, context: str) -> str:
    """构建 agent CLI 命令."""
    # 转义引号
    safe_prompt = prompt.replace('"', '\\"').replace('\n', '\\n')[:3000]
    safe_context = context.replace('"', '\\"').replace('\n', '\\n')[:2000]
    full = f"{safe_prompt}\\n\\n{safe_context}"

    if agent_type == "opencode":
        return f'opencode run "{full}"'
    elif agent_type == "claude_code":
        return f'claude --print "{full}"'
    elif agent_type == "codex":
        return f'codex exec "{full}"'
    else:
        return f'{agent_type} "{full}"'


# ── 测试执行（含全量回归检测）─────────────────────────

def run_tests(state: SprintState, full_regression: bool = True) -> TestResult:
    """执行测试。full_regression=True 时跑全量测试检测回归."""
    logger.info(f"[Sprint] Running tests: {state.test_command}")
    start = time.time()
    returncode, output = run_command(state.test_command, state.project_root, timeout=120)
    duration = time.time() - start

    failures = 0
    total = 0
    summary_match = re.search(r"(\d+) failed.*?(\d+) passed|(\d+) passed", output)
    if summary_match:
        if summary_match.group(1):
            failures = int(summary_match.group(1))
            total = failures + int(summary_match.group(2))
        else:
            total = int(summary_match.group(3))

    return TestResult(
        passed=returncode == 0,
        total=total,
        failures=failures,
        output=output[-2000:],
        duration_seconds=round(duration, 1),
    )


# ── Sprint 节点函数 ──────────────────────────────────────

def node_requirements_review(state: SprintState) -> SprintState:
    """需求审查."""
    logger.info(f"[Sprint {state.sprint_number}] Phase: Requirements Review")
    state.phase = SprintPhase.PLANNING
    report = review_tasks(state.tasks)
    if report.issues:
        report_md = report.to_markdown()
        print("\n" + "=" * 60)
        print(report_md)
        print("=" * 60)
    return state


def node_planning(state: SprintState) -> SprintState:
    """Sprint Planning."""
    state.phase = SprintPhase.PLANNING
    print(f"\n{'='*60}")
    print(f"📋 Sprint {state.sprint_number} Planning")
    print(f"{'='*60}")
    print(f"\n本轮任务 ({len(state.tasks)} 个):\n")
    for i, task in enumerate(state.tasks):
        icon = "⏳" if task.status == TaskStatus.PENDING else "🔄"
        print(f"  {i+1}. {icon} [{task.id}] {task.title}")
        if task.acceptance_criteria:
            for c in task.acceptance_criteria[:2]:
                print(f"     → {c}")
    return state


def node_execute(state: SprintState, ckpt_mgr: CheckpointManager) -> SprintState:
    """执行当前任务（集成 checkpoint + 掉线恢复）."""
    task = state.current_task
    if not task:
        state.phase = SprintPhase.DONE
        return state

    task.status = TaskStatus.IN_PROGRESS
    attempt = task.retry_count + 1
    print(f"\n🔧 执行任务: {task.title} (第 {attempt} 轮)")

    # ── 掉线恢复：检查是否有 checkpoint ──
    resume_cp = ckpt_mgr.get_resume_point(task.id)
    if resume_cp and not resume_cp.test_passed:
        print(f"   📂 发现 checkpoint（步骤 {resume_cp.step_index + 1}）")
        task.retry_count = resume_cp.retry_count

    # ── 执行（带 checkpoint）──
    result = run_agent_with_checkpoint(state, task, ckpt_mgr, resume_checkpoint=resume_cp)
    task.result_summary = result[:200]
    task.retry_count += 1

    if not task.branch:
        task.branch = f"ai-factory/sprint-{state.sprint_number}/task-{task.id}"

    return state


def node_design(state: SprintState, task: Task) -> SprintState:
    """设计任务：三步收敛（参考 → 约束 → 原型）."""
    print(f"\n🎨 设计任务: {task.title}")

    # 从 task.design_data 恢复设计状态（断点续跑）
    design = _load_design_state(task)

    while design.current_phase != DesignPhase.FINALIZED:

        if design.current_phase == DesignPhase.REFERENCE:
            # Step 1: 生成 5 个参考方案
            print(f"\n📌 Step 1: 生成设计参考方案...")

            prompt = build_reference_prompt(task.description)
            cmd = _build_agent_command(state.agent_type, prompt, "")
            returncode, output = run_command(cmd, state.project_root, timeout=120)

            if returncode != 0:
                print(f"   ❌ 生成方案失败: {output[-200:]}")
                break

            # 解析 AI 输出的方案
            design.options = _parse_design_options(output)

            if not design.options:
                print(f"   ❌ 无法解析方案，请手动输入")
                break

            print(format_options_for_display(design.options))
            design.current_phase = DesignPhase.REFERENCE_CHOSEN
            _save_design_state(task, design)

            # 等待人选择
            choice = input("选择 (A-E): ").strip().upper()
            idx = ord(choice) - ord('A') if choice else 0
            if 0 <= idx < len(design.options):
                design.chosen_option = design.options[idx]
                print(f"   ✅ 选择: {design.chosen_option.name}")
                design.current_phase = DesignPhase.CONSTRAINTS
                _save_design_state(task, design)
            else:
                print("   ⚠️ 无效选择，跳过此任务")
                break

        elif design.current_phase == DesignPhase.CONSTRAINTS:
            # Step 2: 问约束问题
            print(f"\n📌 Step 2: 确定设计约束...")

            questions = build_constraint_questions(task.description, design.chosen_option)
            print(questions)

            # 收集回答
            design.constraints.theme = input("配色 [浅色/深色/自动]: ").strip() or "浅色"
            design.constraints.navigation = input("导航 [侧边栏/顶部/混合]: ").strip() or "侧边栏"
            design.constraints.density = input("密度 [紧凑/适中/宽松]: ").strip() or "适中"
            design.constraints.primary_color = input("主色调: ").strip() or "深蓝"
            design.constraints.target_user = input("用户群体 [内部/外部/移动优先]: ").strip() or "内部"

            print(format_constraints_summary(design.constraints))
            confirm = input("确认？(回车=确认): ").strip()

            if not confirm or confirm.lower() == "y":
                design.current_phase = DesignPhase.CONSTRAINTS_DONE
                _save_design_state(task, design)
                print(f"   ✅ 约束已确认")

        elif design.current_phase in (DesignPhase.CONSTRAINTS_DONE, DesignPhase.PROTOTYPE_REVIEWED):
            # Step 3: 生成/修改原型
            if design.current_phase == DesignPhase.CONSTRAINTS_DONE:
                print(f"\n📌 Step 3: 生成 HTML 原型...")
                prompt = build_prototype_prompt(
                    task.description, design.chosen_option, design.constraints
                )
            else:
                print(f"\n📌 微调原型 (第 {design.revision_count + 1} 轮)...")
                feedback = input("你的修改意见: ").strip()
                if not feedback:
                    design.current_phase = DesignPhase.FINALIZED
                    _save_design_state(task, design)
                    print(f"   ✅ 设计已确认，进入开发")
                    break
                prompt = build_revision_prompt(feedback, design.constraints)
                design.revision_count += 1

            cmd = _build_agent_command(state.agent_type, prompt, "")
            returncode, output = run_command(cmd, state.project_root, timeout=180)

            if returncode != 0:
                print(f"   ❌ 生成失败: {output[-200:]}")
                break

            # 保存 HTML 原型
            prototype_path = Path(state.project_root) / f"design_{task.id}.html"
            html_content = _extract_html(output)
            prototype_path.write_text(html_content, encoding="utf-8")
            design.prototype_path = str(prototype_path)

            print(f"   ✅ 原型已保存: {design.prototype_path}")
            print(f"   👁️ 请在浏览器中打开查看")
            design.current_phase = DesignPhase.PROTOTYPE_REVIEWED
            _save_design_state(task, design)

            # 检查修改上限
            if design.revision_count >= design.max_revisions:
                print(f"   ⚠️ 已修改 {design.revision_count} 轮（上限 {design.max_revisions}），自动确认")
                design.current_phase = DesignPhase.FINALIZED
                _save_design_state(task, design)
                break

            # 等待确认
            action = input("操作: [确认=回车 / 修改=输入意见 / 取消=q]: ").strip()
            if action.lower() == 'q':
                break
            elif not action:
                design.current_phase = DesignPhase.FINALIZED
                _save_design_state(task, design)
                print(f"   ✅ 设计已确认，进入开发")

        else:
            break

    # 设计完成，把约束信息附加到任务上下文，方便后续写代码
    if design.current_phase == DesignPhase.FINALIZED and design.prototype_path:
        task.context_notes += f"\n\n## 设计约束\n{format_constraints_summary(design.constraints)}\n\n## 原型文件\n{design.prototype_path}\n\n请严格按照设计约束和原型实现。"
        task.status = TaskStatus.PASSED
    else:
        task.status = TaskStatus.BLOCKED

    return state


def _load_design_state(task: Task) -> DesignTask:
    """从 task.design_data 恢复设计状态."""
    if task.design_data:
        d = task.design_data
        options = [DesignOption(**o) for o in d.get("options", [])]
        chosen = DesignOption(**d["chosen_option"]) if d.get("chosen_option") else None
        constraints = DesignConstraints(**d["constraints"]) if d.get("constraints") else DesignConstraints()
        return DesignTask(
            task_id=task.id,
            current_phase=DesignPhase(d.get("current_phase", "reference")),
            options=options,
            chosen_option=chosen,
            constraints=constraints,
            prototype_path=d.get("prototype_path", ""),
            revision_count=d.get("revision_count", 0),
        )
    return DesignTask(task_id=task.id)


def _save_design_state(task: Task, design: DesignTask):
    """保存设计状态到 task.design_data."""
    task.design_data = {
        "current_phase": design.current_phase.value,
        "options": [
            {"name": o.name, "description": o.description, "style_tokens": o.style_tokens}
            for o in design.options
        ],
        "chosen_option": {
            "name": design.chosen_option.name,
            "description": design.chosen_option.description,
            "style_tokens": design.chosen_option.style_tokens,
        } if design.chosen_option else None,
        "constraints": {
            "theme": design.constraints.theme,
            "navigation": design.constraints.navigation,
            "density": design.constraints.density,
            "primary_color": design.constraints.primary_color,
            "target_user": design.constraints.target_user,
            "component_library": design.constraints.component_library,
            "icon_set": design.constraints.icon_set,
            "font": design.constraints.font,
            "extra_notes": design.constraints.extra_notes,
        },
        "prototype_path": design.prototype_path,
        "revision_count": design.revision_count,
    }


def _parse_design_options(output: str) -> list[DesignOption]:
    """从 AI 输出中解析设计方案."""
    options = []
    # 尝试找 JSON 块
    import re as _re
    json_match = _re.search(r'\[[\s\S]*\]', output)
    if json_match:
        try:
            data = json.loads(json_match.group())
            for item in data:
                options.append(DesignOption(
                    name=item.get("name", ""),
                    description=item.get("description", ""),
                    style_tokens=item.get("style_tokens", {}),
                ))
        except json.JSONDecodeError:
            pass

    # fallback: 按行解析 A: xxx
    if not options:
        for line in output.split("\n"):
            match = _re.match(r'^\s*(?:\*\*)?[A-E][.):]\s*(.+)', line)
            if match:
                options.append(DesignOption(name=match.group(1).strip()))

    return options


def _extract_html(output: str) -> str:
    """从 AI 输出中提取 HTML 代码."""
    import re as _re
    # 尝试找 ```html 块
    html_match = _re.search(r'```html\s*\n([\s\S]*?)```', output)
    if html_match:
        return html_match.group(1).strip()

    # 尝试找 <!DOCTYPE> 或 <html> 开头
    html_start = _re.search(r'(<!DOCTYPE[^>]*>|<html)', output, _re.IGNORECASE)
    if html_start:
        return output[html_start.start():].strip()

    return output.strip()


def node_test(state: SprintState, ckpt_mgr: CheckpointManager) -> SprintState:
    """执行测试（全量回归检测）."""
    task = state.current_task
    if not task:
        return state

    print(f"🧪 执行测试...")

    # 全量测试（检测回归）
    result = run_tests(state, full_regression=True)
    state.test_result = result
    task.test_output = result.output

    if result.passed:
        task.status = TaskStatus.PASSED
        print(f"   ✅ 测试通过 ({result.total} tests, {result.duration_seconds}s)")

        # 更新 checkpoint 标记测试通过
        ckpt_mgr.ping(task.id)
    else:
        task.status = TaskStatus.FAILED
        print(f"   ❌ 测试失败 ({result.failures} failures)")
        if result.output:
            print(f"   错误摘要: {result.output[-300:]}")

    return state


def route_after_test(state: SprintState, fix_history: list[FixAttempt]) -> str:
    """测试后的路由判断（含防打转检测）."""
    task = state.current_task
    if not task:
        return "retrospective"

    if task.status == TaskStatus.PASSED:
        return "review"

    # ── 防打转检测 ──
    if state.test_result:
        fix_history.append(FixAttempt(
            attempt=task.retry_count,
            approach=task.result_summary[:100],
            error_message=state.test_result.output[:300],
        ))

        stuck, reason = is_spinning(fix_history)
        if stuck:
            print(f"   🔄 检测到原地打转: {reason}")
            print(f"   💡 强制：先写诊断分析再动手")
            # 把诊断提示词附加到任务上下文
            task.context_notes += f"\n\n## ⚠️ 原地打转检测\n{reason}\n\n{build_diagnosis_prompt(task, fix_history, state.test_result.output)}"

    if task.retry_count >= 3:
        print(f"   ⚠️ 任务 {task.id} 已重试 {task.retry_count} 次，升级到人工")
        task.status = TaskStatus.BLOCKED
        return "review"

    if state.test_result:
        task.context_notes += f"\n\n## 上轮失败原因\n{state.test_result.output[-500:]}"

    return "execute"


def node_review(state: SprintState) -> SprintState:
    """Sprint Review."""
    state.phase = SprintPhase.REVIEWING
    task = state.current_task
    if not task:
        return state

    print(f"\n{'='*60}")
    print(f"👀 Sprint Review: {task.title}")
    print(f"{'='*60}")
    print(f"状态: {task.status.value} | 重试: {task.retry_count} 次")
    if state.test_result:
        print(f"测试: {'✅ PASS' if state.test_result.passed else '❌ FAIL'}")
    print(f"\n结果摘要: {task.result_summary[:200]}")
    print(f"\n选择: [a]批准 / [r]打回 / [s]跳过 / [m]我来改")
    return state


def node_retrospective(state: SprintState, monitor=None) -> SprintState:
    """Sprint Retrospective."""
    state.phase = SprintPhase.RETROSPECTIVE
    memory = Memory(state.project_root)

    print(f"\n📝 Sprint {state.sprint_number} Retrospective")

    memory.update_task_log(state.tasks)
    print(f"   ✅ TASK_LOG.md 已更新")

    summary = memory.generate_sprint_summary(state)
    memory.save_sprint_summary(state.sprint_number, summary)
    print(f"   ✅ Sprint 摘要已保存")

    new_patterns = []
    for task in state.tasks:
        if task.status == TaskStatus.FAILED and task.retry_count >= 1:
            new_patterns.append({
                "pattern": f"Task '{task.title}' 测试失败",
                "cause": "待分析",
                "fix": f"参考: {task.test_output[-200]}" if task.test_output else "待补充",
            })
    if new_patterns:
        memory.update_error_patterns(new_patterns)
        print(f"   ✅ ERROR_PATTERNS.md 已更新 ({len(new_patterns)} 条)")

    done = len(state.completed_tasks)
    total = len(state.tasks)
    print(f"\n📊 本轮统计: {done}/{total} 完成")

    return state


# ── SprintRunner ──────────────────────────────────────────

class SprintRunner:
    """Sprint 运行器 — 集成 checkpoint + 掉线恢复 + 防打转."""

    def __init__(self, project_root: str, config: dict | None = None):
        self.project_root = project_root
        self.config = config or {}
        self.memory = Memory(project_root)
        self.ckpt_mgr = CheckpointManager(project_root)

    def run_sprint(self, tasks: list[Task], sprint_number: int = 1) -> SprintState:
        """运行一个完整的 Sprint."""
        state = SprintState(
            sprint_number=sprint_number,
            tasks=tasks,
            project_root=self.project_root,
            agent_type=self.config.get("agent_type", "opencode"),
            test_command=self.config.get("test_command", "pytest tests/ -x -q"),
        )

        # 加载记忆
        memories = self.memory.load_all()
        state.architecture_doc = memories.get("architecture", "")
        state.decisions_doc = memories.get("decisions", "")
        state.error_patterns = memories.get("error_patterns", "")
        state.backlog_doc = memories.get("backlog", "")
        state.last_sprint_summary = self.memory.get_last_sprint_summary()

        # ── 掉线恢复：检查是否有未完成的 Sprint ──
        recovery = self._check_sprint_recovery(sprint_number, tasks)
        if recovery:
            print(f"\n🔄 检测到未完成的 Sprint {sprint_number}，从断点恢复")
            tasks = recovery

        # Phase 1: Requirements Review
        node_requirements_review(state)

        # Phase 2: Planning
        node_planning(state)
        if not self._wait_for_planning_approval(state):
            return state

        # Phase 3-5: Execute → Test → Review 循环
        fix_history: list[FixAttempt] = []

        for i, task in enumerate(state.tasks):
            state.current_task_index = i
            fix_history.clear()

            # 跳过已完成的任务
            if task.status in (TaskStatus.DONE, TaskStatus.SKIPPED):
                continue

            # ── 设计任务：走三步收敛流程 ──
            if task.task_type == TaskType.DESIGN:
                node_design(state, task)
                if task.status in (TaskStatus.PASSED, TaskStatus.BLOCKED):
                    node_review(state)
                    decision = self._wait_for_review(state, task)
                    if decision == ReviewDecision.APPROVE:
                        task.status = TaskStatus.DONE
                        task.completed_at = time.strftime("%Y-%m-%dT%H:%M:%S")
                    elif decision == ReviewDecision.SKIP:
                        task.status = TaskStatus.SKIPPED
                    elif decision == ReviewDecision.REJECT:
                        task.status = TaskStatus.PENDING
                        task.retry_count = 0
                continue

            # ── 普通开发任务：Execute → Test → Review 循环 ──
            while task.status not in (TaskStatus.PASSED, TaskStatus.DONE, TaskStatus.SKIPPED, TaskStatus.BLOCKED):
                # Execute（带 checkpoint）
                node_execute(state, self.ckpt_mgr)

                # Test
                node_test(state, self.ckpt_mgr)

                # 路由（含防打转检测）
                next_step = route_after_test(state, fix_history)
                if next_step == "review":
                    break

            # Review
            if task.status in (TaskStatus.PASSED, TaskStatus.BLOCKED):
                node_review(state)
                decision = self._wait_for_review(state, task)

                if decision == ReviewDecision.APPROVE:
                    task.status = TaskStatus.DONE
                    task.completed_at = time.strftime("%Y-%m-%dT%H:%M:%S")
                    self.ckpt_mgr.clear(task.id)
                elif decision == ReviewDecision.SKIP:
                    task.status = TaskStatus.SKIPPED
                    self.ckpt_mgr.clear(task.id)
                elif decision == ReviewDecision.REJECT:
                    task.status = TaskStatus.PENDING
                    task.retry_count = 0

        # Phase 6: Retrospective
        node_retrospective(state)

        return state

    def _check_sprint_recovery(self, sprint_number: int, tasks: list[Task]) -> Optional[list[Task]]:
        """检查是否有未完成的 Sprint 需要恢复."""
        for task in tasks:
            cp = self.ckpt_mgr.get_resume_point(task.id)
            if cp and cp.sprint_number == sprint_number:
                # 找到有 checkpoint 的任务，标记前面的任务为已完成
                for t in tasks:
                    if t.id == cp.task_id:
                        break
                    if t.status == TaskStatus.PENDING:
                        t.status = TaskStatus.DONE
                return tasks
        return None

    def _wait_for_planning_approval(self, state: SprintState) -> bool:
        try:
            choice = input("\n确认执行？(回车=是, q=退出): ").strip().lower()
            return choice != 'q'
        except EOFError:
            return True

    def _wait_for_review(self, state: SprintState, task: Task) -> ReviewDecision:
        try:
            choice = input("选择: ").strip().lower()
            mapping = {
                'a': ReviewDecision.APPROVE,
                'r': ReviewDecision.REJECT,
                's': ReviewDecision.SKIP,
                'm': ReviewDecision.MODIFY,
            }
            return mapping.get(choice, ReviewDecision.APPROVE)
        except EOFError:
            return ReviewDecision.APPROVE


# ── CLI 入口 ──────────────────────────────────────────

def main():
    import argparse

    parser = argparse.ArgumentParser(description="AI Factory Sprint Runner")
    parser.add_argument("--project", required=True, help="项目根目录")
    parser.add_argument("--tasks", type=int, default=5, help="本轮最大任务数")
    parser.add_argument("--agent", default="opencode", help="AI Agent 类型")
    parser.add_argument("--test-cmd", default="pytest tests/ -x -q", help="测试命令")
    parser.add_argument("--sprint", type=int, default=1, help="Sprint 编号")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    memory = Memory(args.project)
    memory.ensure_dirs()

    backlog_content = memory.read("backlog")
    tasks = parse_backlog(backlog_content)[:args.tasks]

    if not tasks:
        print("❌ BACKLOG.md 中没有找到任务。请添加任务后重试。")
        sys.exit(1)

    print(f"🏭 AI Factory - Sprint {args.sprint}")
    print(f"📁 项目: {args.project}")
    print(f"🤖 Agent: {args.agent}")
    print(f"🧪 测试: {args.test_cmd}")

    config = {"agent_type": args.agent, "test_command": args.test_cmd}
    runner = SprintRunner(args.project, config)
    state = runner.run_sprint(tasks, args.sprint)

    print(f"\n🏁 Sprint {args.sprint} 完成")
    print(f"   完成: {len(state.completed_tasks)}/{len(state.tasks)}")


def parse_backlog(content: str) -> list[Task]:
    """从 BACKLOG.md 解析任务列表.

    支持格式：
    ## T01: 任务标题 [code]        ← 类型可选，默认 code
    ## T02: 设计任务 [design]      ← 设计任务
    描述文字
    - [ ] 验收条件1
    - [ ] 验收条件2
    """
    tasks = []
    current_task = None

    for line in content.split("\n"):
        header_match = re.match(r"^##\s+(?:T(\d+)|(\d+)\.?)[:\s]+(.+)", line)
        if header_match:
            if current_task:
                tasks.append(current_task)
            task_id = header_match.group(1) or header_match.group(2) or str(len(tasks) + 1)
            task_id = task_id.zfill(2)
            raw_title = header_match.group(3).strip()

            # 提取任务类型 [code] / [design]
            task_type = TaskType.CODE
            type_match = re.search(r'\[(code|design)\]', raw_title, re.IGNORECASE)
            if type_match:
                task_type = TaskType(type_match.group(1).lower())
                raw_title = raw_title[:type_match.start()].strip()

            current_task = Task(id=f"T{task_id}", title=raw_title, task_type=task_type)
            continue

        if current_task is None:
            continue

        criteria_match = re.match(r"^-\s+\[[ x]\]\s+(.+)", line)
        if criteria_match:
            current_task.acceptance_criteria.append(criteria_match.group(1).strip())
            continue

        stripped = line.strip()
        if stripped and not stripped.startswith("#") and not stripped.startswith("-"):
            current_task.description += stripped + "\n"

    if current_task:
        tasks.append(current_task)

    return tasks


if __name__ == "__main__":
    main()
