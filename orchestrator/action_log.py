# -*- coding: utf-8 -*-
"""AI Factory - 行动日志：记录每个角色的每个动作，全程可追溯."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Optional


class Actor(str, Enum):
    """谁在做事."""
    ORCHESTRATOR = "orchestrator"     # 我（OpenClaw / 项目经理）
    AI_CODER = "ai_coder"            # OpenCode（码农）
    OMO_HOOK = "omo_hook"            # OMO 插件（质检员）
    PYTEST = "pytest"                # 测试框架
    HUMAN = "human"                  # 你（人）
    TRUST = "trust"                  # 信任度系统
    MONITOR = "monitor"              # 项目监控


class Action(str, Enum):
    """做了什么."""
    # 规划阶段
    PARSE_BACKLOG = "parse_backlog"
    REQUIREMENTS_REVIEW = "requirements_review"
    PLAN_APPROVE = "plan_approve"
    PLAN_REJECT = "plan_reject"

    # 执行阶段
    TASK_START = "task_start"
    AGENT_EXECUTE = "agent_execute"
    AGENT_SUCCEEDED = "agent_succeeded"
    AGENT_FAILED = "agent_failed"
    AGENT_TIMEOUT = "agent_timeout"

    # 测试阶段
    TEST_RUN = "test_run"
    TEST_PASS = "test_pass"
    TEST_FAIL = "test_fail"

    # Hook 阶段
    HOOK_TRIGGERED = "hook_triggered"
    HOOK_COMPLETED = "hook_completed"

    # 修复阶段
    BUG_DETECTED = "bug_detected"
    FIX_ATTEMPTED = "fix_attempted"
    FIX_SUCCEEDED = "fix_succeeded"
    FIX_SPIN_DETECTED = "fix_spin_detected"

    # 检查点
    CHECKPOINT_SAVE = "checkpoint_save"
    CHECKPOINT_RESUME = "checkpoint_resume"

    # 决策
    HUMAN_APPROVE = "human_approve"
    HUMAN_REJECT = "human_reject"
    HUMAN_SKIP = "human_skip"

    # 信任度
    TRUST_UPGRADE = "trust_upgrade"
    TRUST_DOWNGRADE = "trust_downgrade"

    # 监控
    STALL_DETECTED = "stall_detected"
    ALERT_RAISED = "alert_raised"


@dataclass
class LogEntry:
    """一条行动记录."""
    timestamp: str = ""
    actor: str = ""              # Actor 枚举值
    action: str = ""             # Action 枚举值
    task_id: str = ""            # 关联的任务
    sprint: int = 0              # Sprint 编号
    message: str = ""            # 人能读懂的描述
    detail: str = ""             # 技术细节（命令输出、错误堆栈等）
    duration_ms: int = 0         # 耗时（毫秒）
    result: str = ""             # "ok" / "fail" / "warn"

    def to_dict(self) -> dict:
        return asdict(self)

    def format_line(self) -> str:
        """一行可读格式."""
        ts = self.timestamp[11:19] if len(self.timestamp) > 19 else self.timestamp
        actor_icon = {
            "orchestrator": "📋",
            "ai_coder": "🤖",
            "omo_hook": "🔍",
            "pytest": "🧪",
            "human": "👤",
            "trust": "📊",
            "monitor": "📈",
        }.get(self.actor, "❓")

        result_icon = {"ok": "✅", "fail": "❌", "warn": "⚠️"}.get(self.result, "")
        task = f"[{self.task_id}] " if self.task_id else ""

        return f"{ts} {actor_icon} {task}{self.message} {result_icon}"


class ActionLogger:
    """行动日志记录器."""

    def __init__(self, project_root: str):
        self.project_root = Path(project_root)
        self.log_dir = self.project_root / ".ai-factory"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.entries: list[LogEntry] = []
        self._start_time = time.time()

    def log(
        self,
        actor: Actor,
        action: Action,
        message: str,
        task_id: str = "",
        sprint: int = 0,
        detail: str = "",
        result: str = "",
    ) -> LogEntry:
        """记录一条行动."""
        elapsed = int((time.time() - self._start_time) * 1000)
        entry = LogEntry(
            timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
            actor=actor.value,
            action=action.value,
            task_id=task_id,
            sprint=sprint,
            message=message,
            detail=detail[:500] if detail else "",
            duration_ms=elapsed,
            result=result,
        )
        self.entries.append(entry)

        # 实时打印到控制台
        print(entry.format_line())

        # 追加写入文件（掉线也不丢）
        self._append_to_file(entry)

        return entry

    def _append_to_file(self, entry: LogEntry):
        """追加到日志文件."""
        log_file = self.log_dir / "action_log.jsonl"
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry.to_dict(), ensure_ascii=False) + "\n")

    def save_sprint_log(self, sprint_number: int):
        """保存本轮 Sprint 的完整日志."""
        sprint_entries = [e for e in self.entries if e.sprint == sprint_number]
        log_file = self.log_dir / f"sprint_{sprint_number}_actions.md"

        lines = [
            f"# Sprint {sprint_number} 行动日志",
            f"",
            f"生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"总行动数: {len(sprint_entries)}",
            f"",
            f"| 时间 | 角色 | 任务 | 动作 | 结果 |",
            f"|------|------|------|------|------|",
        ]

        for e in sprint_entries:
            ts = e.timestamp[11:19]
            actor_name = {
                "orchestrator": "项目经理",
                "ai_coder": "AI 码农",
                "omo_hook": "质检员",
                "pytest": "测试",
                "human": "人",
                "trust": "信任度",
                "monitor": "监控",
            }.get(e.actor, e.actor)

            result_icon = {"ok": "✅", "fail": "❌", "warn": "⚠️"}.get(e.result, "-")
            task = e.task_id or "-"
            lines.append(f"| {ts} | {actor_name} | {task} | {e.message} | {result_icon} |")

        log_file.write_text("\n".join(lines), encoding="utf-8")
        return str(log_file)

    def get_timeline(self, task_id: str = "") -> str:
        """获取时间线视图."""
        entries = self.entries
        if task_id:
            entries = [e for e in entries if e.task_id == task_id]

        if not entries:
            return "暂无记录"

        lines = []
        for e in entries:
            lines.append(e.format_line())

        return "\n".join(lines)

    def get_stats(self) -> dict:
        """获取统计信息."""
        by_actor = {}
        by_action = {}
        by_result = {"ok": 0, "fail": 0, "warn": 0, "": 0}

        for e in self.entries:
            by_actor[e.actor] = by_actor.get(e.actor, 0) + 1
            by_action[e.action] = by_action.get(e.action, 0) + 1
            by_result[e.result] = by_result.get(e.result, 0) + 1

        return {
            "total": len(self.entries),
            "by_actor": by_actor,
            "by_action": by_action,
            "by_result": by_result,
            "duration_seconds": int(time.time() - self._start_time),
        }

    def clear(self):
        """清空内存中的条目（文件保留）."""
        self.entries.clear()
