"""AI Factory - 数据模型定义."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class TaskStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    DONE = "done"
    SKIPPED = "skipped"


class ReviewDecision(str, Enum):
    APPROVE = "approve"       # ✅ 通过
    REJECT = "reject"         # ❌ 打回重做
    SKIP = "skip"             # 🚫 放弃这个任务
    MODIFY = "modify"         # 人直接改


class SprintPhase(str, Enum):
    PLANNING = "planning"
    EXECUTING = "executing"
    TESTING = "testing"
    REVIEWING = "reviewing"
    RETROSPECTIVE = "retrospective"
    DONE = "done"


class TaskType(str, Enum):
    CODE = "code"             # 普通开发任务（写代码 + 跑测试）
    DESIGN = "design"         # 设计任务（选项驱动 + 原型确认）


@dataclass
class Task:
    """单个开发任务."""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    title: str = ""
    description: str = ""
    task_type: TaskType = TaskType.CODE   # 任务类型
    acceptance_criteria: list[str] = field(default_factory=list)
    context_notes: str = ""          # 相关文件路径、依赖说明
    priority: int = 0                # 数字越小优先级越高
    status: TaskStatus = TaskStatus.PENDING
    retry_count: int = 0
    branch: str = ""
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    completed_at: Optional[str] = None
    result_summary: str = ""         # 执行结果摘要
    test_output: str = ""            # 测试输出
    design_data: Optional[dict] = None  # 设计任务的中间状态（JSON）

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "acceptance_criteria": self.acceptance_criteria,
            "status": self.status.value,
            "retry_count": self.retry_count,
            "branch": self.branch,
            "result_summary": self.result_summary,
        }

    def to_md_row(self) -> str:
        """生成 TASK_LOG.md 中的一行."""
        status_icon = {
            TaskStatus.PENDING: "⏳",
            TaskStatus.IN_PROGRESS: "🔄",
            TaskStatus.PASSED: "✅",
            TaskStatus.FAILED: "❌",
            TaskStatus.BLOCKED: "🚫",
            TaskStatus.DONE: "✅",
            TaskStatus.SKIPPED: "⏭️",
        }.get(self.status, "?")
        return (
            f"| {self.id} | {self.title} | {status_icon} {self.status.value} "
            f"| {self.branch or '-'} | {self.retry_count}/3 | {self.result_summary or '-'} |"
        )


@dataclass
class TestResult:
    """测试执行结果."""
    passed: bool = False
    total: int = 0
    failures: int = 0
    errors: int = 0
    output: str = ""
    duration_seconds: float = 0.0


@dataclass
class SprintState:
    """Sprint 全局状态 — LangGraph 的 state."""
    sprint_number: int = 1
    phase: SprintPhase = SprintPhase.PLANNING
    tasks: list[Task] = field(default_factory=list)
    current_task_index: int = 0
    test_result: Optional[TestResult] = None

    # 记忆内容（从文件加载）
    architecture_doc: str = ""
    decisions_doc: str = ""
    error_patterns: str = ""
    backlog_doc: str = ""
    last_sprint_summary: str = ""

    # 人机交互
    human_input: str = ""
    review_decision: Optional[ReviewDecision] = None

    # 执行上下文
    project_root: str = ""
    agent_type: str = "opencode"
    test_command: str = "pytest tests/ -x -q"

    @property
    def current_task(self) -> Optional[Task]:
        if 0 <= self.current_task_index < len(self.tasks):
            return self.tasks[self.current_task_index]
        return None

    @property
    def completed_tasks(self) -> list[Task]:
        return [t for t in self.tasks if t.status == TaskStatus.DONE]

    @property
    def pending_tasks(self) -> list[Task]:
        return [t for t in self.tasks if t.status == TaskStatus.PENDING]
