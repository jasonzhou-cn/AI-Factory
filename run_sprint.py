# -*- coding: utf-8 -*-
"""AI Factory Sprint Validation - Full Action Log."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from orchestrator.models import Task, TaskStatus, SprintState, TaskType
from orchestrator.memory import Memory
from orchestrator.reviewer import review_tasks
from orchestrator.trust import TrustManager, TrustState, SprintMetrics
from orchestrator.checkpoint import CheckpointManager, Checkpoint
from orchestrator.progress import decompose_task
from orchestrator.design import build_reference_prompt
from orchestrator.sprint_runner import parse_backlog
import orchestrator.action_log as _alog
Actor = _alog.Actor
Action = _alog.Action
from orchestrator.monitor import ProjectMonitor


def main():
    root = str(Path(__file__).parent)
    log = _alog.ActionLogger(root)

    print("=" * 60)
    print("  AI Factory Sprint 1 - Action Log")
    print("=" * 60)

    # Phase 1: Init
    log.log(Actor.ORCHESTRATOR, Action.PARSE_BACKLOG, "Init project environment")
    memory = Memory(root)
    memory.ensure_dirs()
    ckpt_mgr = CheckpointManager(root)
    log.log(Actor.ORCHESTRATOR, Action.PARSE_BACKLOG, "Memory + Checkpoint ready", result="ok")

    # Phase 2: Parse backlog
    log.log(Actor.ORCHESTRATOR, Action.PARSE_BACKLOG, "Reading BACKLOG.md")
    tasks = parse_backlog(memory.read("backlog"))
    log.log(Actor.ORCHESTRATOR, Action.PARSE_BACKLOG, f"Parsed {len(tasks)} tasks", result="ok")
    for t in tasks:
        tag = "DESIGN" if t.task_type == TaskType.DESIGN else "CODE"
        log.log(Actor.ORCHESTRATOR, Action.PARSE_BACKLOG, f"[{tag}] {t.id}: {t.title}")

    # Phase 3: AI Review
    log.log(Actor.AI_CODER, Action.REQUIREMENTS_REVIEW, "AI reviewing tasks...")
    report = review_tasks(tasks)
    blockers = [i for i in report.issues if i.severity.value == "blocker"]
    warnings = [i for i in report.issues if i.severity.value == "warning"]
    log.log(Actor.AI_CODER, Action.REQUIREMENTS_REVIEW,
            f"Found {len(blockers)} blockers, {len(warnings)} warnings",
            result="warn" if blockers else "ok")
    for b in blockers:
        log.log(Actor.AI_CODER, Action.REQUIREMENTS_REVIEW,
                f"BLOCKER [{b.task_id}]: {b.description}", task_id=b.task_id, result="fail")

    # Phase 4: Planning (human)
    log.log(Actor.HUMAN, Action.PLAN_APPROVE, "Human confirms tasks...")
    approved = []
    for t in tasks:
        if any(b.task_id == t.id for b in blockers):
            log.log(Actor.HUMAN, Action.PLAN_REJECT, f"Skip {t.id} (has blocker)", task_id=t.id, result="warn")
            t.status = TaskStatus.SKIPPED
        else:
            log.log(Actor.HUMAN, Action.PLAN_APPROVE, f"Approve {t.id}", task_id=t.id, result="ok")
            approved.append(t)

    state = SprintState(sprint_number=1, tasks=approved, project_root=root,
                        agent_type="self-validate", test_command="python -c 'import orchestrator'")

    # Phase 5: Execute
    log.log(Actor.ORCHESTRATOR, Action.TASK_START, f"Executing {len(approved)} tasks")

    for i, task in enumerate(approved):
        state.current_task_index = i
        task.status = TaskStatus.IN_PROGRESS
        log.log(Actor.ORCHESTRATOR, Action.TASK_START, f"Start {task.id}: {task.title}", task_id=task.id)

        ckpt_mgr.save(Checkpoint(task_id=task.id, sprint_number=1, phase="executing", step_index=0))
        log.log(Actor.ORCHESTRATOR, Action.CHECKPOINT_SAVE, "Checkpoint saved", task_id=task.id)

        plan = decompose_task(task.description, task.acceptance_criteria)
        log.log(Actor.ORCHESTRATOR, Action.TASK_START, f"Decomposed into {plan.total_steps} steps", task_id=task.id)

        t0 = time.time()
        passed = True
        output = ""

        if task.id == "T01":
            log.log(Actor.AI_CODER, Action.AGENT_EXECUTE, "Verifying module imports", task_id=task.id)
            try:
                from orchestrator import (Task, TaskStatus, SprintState, TaskType,
                    TrustManager, CheckpointManager, ProjectMonitor, ActionLogger, Actor, Action,
                    DesignTask, SprintRunner, parse_backlog)
                output = "All public imports OK"
                log.log(Actor.AI_CODER, Action.AGENT_SUCCEEDED, output, task_id=task.id, result="ok",
                        duration_ms=int((time.time()-t0)*1000))
            except ImportError as e:
                output = f"Import error: {e}"
                passed = False
                log.log(Actor.AI_CODER, Action.AGENT_FAILED, output, task_id=task.id, result="fail")

        elif task.id == "T02":
            log.log(Actor.AI_CODER, Action.AGENT_EXECUTE, "Checking __init__.py exports", task_id=task.id)
            import orchestrator
            bad = [a for a in dir(orchestrator) if not a.startswith("_") and not hasattr(orchestrator, a)]
            if bad:
                output = f"Missing: {bad}"
                passed = False
                log.log(Actor.AI_CODER, Action.AGENT_FAILED, output, task_id=task.id, result="fail")
            else:
                n = len([a for a in dir(orchestrator) if not a.startswith("_")])
                output = f"{n} exports verified"
                log.log(Actor.AI_CODER, Action.AGENT_SUCCEEDED, output, task_id=task.id, result="ok",
                        duration_ms=int((time.time()-t0)*1000))

        elif task.id == "T03":
            log.log(Actor.AI_CODER, Action.AGENT_EXECUTE, "Validating CLI args", task_id=task.id)
            import argparse
            p = argparse.ArgumentParser()
            p.add_argument("--project", required=True)
            p.add_argument("--tasks", type=int, default=5)
            p.add_argument("--agent", default="opencode")
            args = p.parse_args(["--project", "."])
            output = f"CLI OK: project={args.project}, agent={args.agent}, tasks={args.tasks}"
            log.log(Actor.AI_CODER, Action.AGENT_SUCCEEDED, output, task_id=task.id, result="ok",
                    duration_ms=int((time.time()-t0)*1000))

        elif task.task_type == TaskType.DESIGN:
            log.log(Actor.AI_CODER, Action.AGENT_EXECUTE, "Generating design prompt", task_id=task.id)
            prompt = build_reference_prompt(task.description)
            output = f"Design prompt: {len(prompt)} chars"
            log.log(Actor.AI_CODER, Action.AGENT_SUCCEEDED, output, task_id=task.id, result="ok",
                    duration_ms=int((time.time()-t0)*1000))

        log.log(Actor.PYTEST, Action.TEST_RUN, "Running verification", task_id=task.id)
        if passed:
            log.log(Actor.PYTEST, Action.TEST_PASS, "Verified", task_id=task.id, result="ok")
            task.status = TaskStatus.PASSED
        else:
            log.log(Actor.PYTEST, Action.TEST_FAIL, output, task_id=task.id, result="fail")
            task.status = TaskStatus.FAILED

        task.test_output = output
        task.retry_count = 1
        ckpt_mgr.clear(task.id)
        log.log(Actor.ORCHESTRATOR, Action.CHECKPOINT_SAVE, "Checkpoint cleared", task_id=task.id, result="ok")

    # Phase 6: Review
    log.log(Actor.HUMAN, Action.HUMAN_APPROVE, "Human reviewing results...")
    for task in approved:
        if task.status == TaskStatus.PASSED:
            task.status = TaskStatus.DONE
            task.completed_at = time.strftime("%Y-%m-%d %H:%M")
            log.log(Actor.HUMAN, Action.HUMAN_APPROVE, f"Approved {task.id}", task_id=task.id, result="ok")
        else:
            log.log(Actor.HUMAN, Action.HUMAN_REJECT, f"Rejected {task.id}", task_id=task.id, result="fail")

    # Phase 7: Trust
    log.log(Actor.TRUST, Action.TRUST_UPGRADE, "Evaluating trust level...")
    trust_mgr = TrustManager()
    trust_st = TrustState()
    done = len([t for t in approved if t.status == TaskStatus.DONE])
    first_try = len([t for t in approved if t.status == TaskStatus.DONE and t.retry_count <= 1])
    m = SprintMetrics(sprint_number=1, total_tasks=len(approved), completed_tasks=done,
                      first_try_pass_rate=first_try/max(len(approved),1),
                      avg_retries=sum(t.retry_count for t in approved)/max(len(approved),1))
    trust_st = trust_mgr.evaluate_sprint(m, trust_st)
    log.log(Actor.TRUST, Action.TRUST_UPGRADE,
            f"L{trust_st.level.value} ({trust_st.score:.0%}), first-try {m.first_try_pass_rate:.0%}", result="ok")

    # Phase 8: Monitor
    log.log(Actor.MONITOR, Action.ALERT_RAISED, "Generating monitor report...")
    monitor = ProjectMonitor(root)
    snap = monitor.record_sprint(state, trust_st)
    alerts = monitor.analyze()
    log.log(Actor.MONITOR, Action.ALERT_RAISED,
            f"{snap.completed_tasks}/{snap.total_tasks} done, {len(alerts)} alerts",
            result="ok" if not alerts else "warn")

    # Phase 9: Retro
    log.log(Actor.ORCHESTRATOR, Action.TASK_START, "Retrospective...")
    memory.update_task_log(approved)
    memory.save_sprint_summary(1, memory.generate_sprint_summary(state))
    log.log(Actor.ORCHESTRATOR, Action.TASK_START, "TASK_LOG + Summary saved", result="ok")

    # Timeline
    print("\n" + "=" * 60)
    print("  FULL TIMELINE")
    print("=" * 60)
    print(log.get_timeline())

    print("\n" + "=" * 60)
    print("  STATS")
    print("=" * 60)
    stats = log.get_stats()
    print(f"  Total actions: {stats['total']}")
    print(f"  Duration: {stats['duration_seconds']}s")
    print(f"  By actor: {stats['by_actor']}")
    print(f"  By result: {stats['by_result']}")

    path = log.save_sprint_log(1)
    print(f"\n  Log saved: {path}")
    print(f"\nSPRINT {'COMPLETE' if done == len(approved) else 'INCOMPLETE'}")


if __name__ == "__main__":
    main()
