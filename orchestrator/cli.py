# -*- coding: utf-8 -*-
"""AI Factory - 统一 CLI 入口.

任何协调人都可以通过命令行调用这个框架：
  ai-factory init          初始化项目
  ai-factory review        AI 审查 BACKLOG
  ai-factory plan          显示 Sprint 计划
  ai-factory execute T01   执行单个任务
  ai-factory test T01      测试单个任务
  ai-factory status        显示当前状态
  ai-factory log           显示行动日志
  ai-factory trust         显示信任度
  ai-factory report        生成 Sprint 报告
"""
import argparse
import json
import sys
from pathlib import Path


def find_project_root() -> str:
    """向上查找项目根目录（含 BACKLOG.md 的目录）."""
    cwd = Path.cwd()
    for p in [cwd] + list(cwd.parents):
        if (p / "BACKLOG.md").exists():
            return str(p)
        if (p / ".ai-factory").exists():
            return str(p)
    return str(cwd)


def cmd_init(args):
    """初始化 AI Factory 项目."""
    root = args.project or find_project_root()
    from .memory import Memory
    from .checkpoint import CheckpointManager

    mem = Memory(root)
    mem.ensure_dirs()
    ckpt = CheckpointManager(root)

    print(f"[OK] AI Factory initialized at: {root}")
    print(f"  Memory dir:   {mem.memory_dir}")
    print(f"  Checkpoint:   {ckpt.checkpoint_dir}")
    print(f"  Action log:   {mem.memory_dir / 'action_log.jsonl'}")
    print()
    print("Next steps:")
    print("  1. Create BACKLOG.md with your tasks")
    print("  2. Create ARCHITECTURE.md with your tech stack")
    print("  3. Run: ai-factory review")
    print("  4. Run: ai-factory execute T01")


def cmd_review(args):
    """审查 BACKLOG 中的任务."""
    root = find_project_root()
    from .memory import Memory
    from .reviewer import review_tasks
    from .sprint_runner import parse_backlog

    mem = Memory(root)
    tasks = parse_backlog(mem.read("backlog"))
    report = review_tasks(tasks)

    output = {
        "tasks_count": len(tasks),
        "issues": [
            {"task": i.task_id, "severity": i.severity.value,
             "category": i.category.value, "description": i.description}
            for i in report.issues
        ],
        "warnings": [
            {"task": i.task_id, "description": i.description}
            for i in report.warnings
        ],
    }

    if args.json:
        print(json.dumps(output, indent=2, ensure_ascii=False))
    else:
        print(f"Reviewed {len(tasks)} tasks:")
        print(f"  Blockers: {len([i for i in report.issues if i.severity.value == 'blocker'])}")
        print(f"  Warnings: {len(report.warnings)}")
        for i in report.issues:
            print(f"  [{i.severity.value}] {i.task_id}: {i.description[:60]}")


def cmd_execute(args):
    """执行单个任务（供协调人调用）."""
    root = find_project_root()
    from .memory import Memory
    from .checkpoint import CheckpointManager
    from .progress import decompose_task
    from .sprint_runner import parse_backlog

    mem = Memory(root)
    tasks = parse_backlog(mem.read("backlog"))
    task = next((t for t in tasks if t.id == args.task_id), None)

    if not task:
        print(f"Task {args.task_id} not found in BACKLOG.md")
        sys.exit(1)

    ckpt = CheckpointManager(root)

    # 检查断点恢复
    cp = ckpt.get_resume_point(task.id)
    if cp:
        print(f"[RESUME] Found checkpoint at step {cp.step_index + 1}")

    # 拆分子步骤
    plan = decompose_task(task.description, task.acceptance_criteria)

    # 输出给协调人的指令
    output = {
        "task_id": task.id,
        "title": task.title,
        "type": task.task_type.value,
        "acceptance_criteria": task.acceptance_criteria,
        "sub_steps": [
            {"index": s.index, "description": s.description, "verification": s.verification}
            for s in plan.steps
        ],
        "context": task.context_notes,
        "checkpoint": {
            "step": cp.step_index + 1 if cp else 1,
            "completed": cp.completed_steps if cp else [],
        } if cp else None,
    }

    if args.json:
        print(json.dumps(output, indent=2, ensure_ascii=False))
    else:
        print(f"Task: {task.id} - {task.title}")
        print(f"Type: {task.task_type.value}")
        print(f"Criteria: {len(task.acceptance_criteria)}")
        for i, s in enumerate(plan.steps):
            print(f"  Step {i+1}: {s.description}")


def cmd_status(args):
    """显示项目当前状态."""
    root = find_project_root()
    from .memory import Memory
    from .sprint_runner import parse_backlog

    mem = Memory(root)
    tasks = parse_backlog(mem.read("backlog"))

    status_counts = {}
    for t in tasks:
        s = t.status.value
        status_counts[s] = status_counts.get(s, 0) + 1

    if args.json:
        print(json.dumps({"total": len(tasks), "by_status": status_counts}, indent=2))
    else:
        print(f"Project: {root}")
        print(f"Tasks: {len(tasks)}")
        for s, c in status_counts.items():
            print(f"  {s}: {c}")


def cmd_log(args):
    """显示行动日志."""
    root = find_project_root()
    log_file = Path(root) / ".ai-factory" / "action_log.jsonl"

    if not log_file.exists():
        print("No action log found. Run a sprint first.")
        return

    lines = log_file.read_text(encoding="utf-8").strip().split("\n")
    entries = [json.loads(l) for l in lines if l.strip()]

    if args.task:
        entries = [e for e in entries if e.get("task_id") == args.task]

    if args.json:
        print(json.dumps(entries[-args.last:], indent=2, ensure_ascii=False))
    else:
        for e in entries[-args.last:]:
            ts = e["timestamp"][11:19]
            actor = {"orchestrator": "CLI", "ai_coder": "AI", "human": "You",
                     "pytest": "TEST", "trust": "TRUST", "monitor": "MON",
                     "omo_hook": "OMO"}.get(e["actor"], e["actor"])
            result = {"ok": "+", "fail": "-", "warn": "!"}.get(e["result"], " ")
            task = f"[{e['task_id']}] " if e.get("task_id") else ""
            print(f"{ts} [{actor}] {task}{e['message']} [{result}]")


def cmd_trust(args):
    """显示信任度状态."""
    root = find_project_root()
    from .trust import TrustManager, TrustState

    state_file = Path(root) / ".ai-factory" / "trust_state.json"
    if state_file.exists():
        data = json.loads(state_file.read_text())
        print(json.dumps(data, indent=2))
    else:
        print("Trust: L1 (0%), no sprints recorded yet")


def main():
    parser = argparse.ArgumentParser(
        prog="ai-factory",
        description="AI Factory - Scrum-driven AI development framework",
    )
    parser.add_argument("--project", help="Project root (auto-detected if omitted)")

    sub = parser.add_subparsers(dest="command")

    sub.add_parser("init", help="Initialize project")
    sub.add_parser("review", help="Review BACKLOG tasks").add_argument("--json", action="store_true", help="Output as JSON")
    sub.add_parser("plan", help="Show sprint plan")

    exec_p = sub.add_parser("execute", help="Execute a task")
    exec_p.add_argument("task_id", help="Task ID (e.g. T01)")
    exec_p.add_argument("--json", action="store_true", help="Output as JSON")

    test_p = sub.add_parser("test", help="Test a task")
    test_p.add_argument("task_id", help="Task ID")

    sub.add_parser("status", help="Show project status").add_argument("--json", action="store_true", help="Output as JSON")
    sub.add_parser("trust", help="Show trust level")

    log_p = sub.add_parser("log", help="Show action log")
    log_p.add_argument("--task", help="Filter by task ID")
    log_p.add_argument("--last", type=int, default=30, help="Last N entries")
    log_p.add_argument("--json", action="store_true", help="Output as JSON")

    sub.add_parser("report", help="Generate sprint report")

    args = parser.parse_args()

    handlers = {
        "init": cmd_init,
        "review": cmd_review,
        "execute": cmd_execute,
        "status": cmd_status,
        "log": cmd_log,
        "trust": cmd_trust,
    }

    handler = handlers.get(args.command)
    if handler:
        handler(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
