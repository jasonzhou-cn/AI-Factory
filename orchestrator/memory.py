"""AI Factory - 记忆层：读写 .ai-factory/ 下的文档."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from .models import Task, SprintState


MEMORY_FILES = {
    "architecture": "ARCHITECTURE.md",
    "decisions": "DECISIONS.md",
    "task_log": "TASK_LOG.md",
    "error_patterns": "ERROR_PATTERNS.md",
    "backlog": "BACKLOG.md",
}


class Memory:
    """管理项目记忆文件的读写."""

    def __init__(self, project_root: str, memory_dir: str = ".ai-factory"):
        self.project_root = Path(project_root)
        self.memory_dir = self.project_root / memory_dir
        self.sprints_dir = self.memory_dir / "sprints"

    def ensure_dirs(self):
        """创建必要的目录."""
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.sprints_dir.mkdir(parents=True, exist_ok=True)

    def read(self, name: str) -> str:
        """读取记忆文件内容."""
        # 先查 .ai-factory/ 下的
        path = self.memory_dir / MEMORY_FILES.get(name, f"{name}.md")
        if path.exists():
            return path.read_text(encoding="utf-8")

        # 再查项目根目录下的
        root_path = self.project_root / MEMORY_FILES.get(name, f"{name}.md")
        if root_path.exists():
            return root_path.read_text(encoding="utf-8")

        return ""

    def write(self, name: str, content: str):
        """写入记忆文件."""
        self.ensure_dirs()
        path = self.memory_dir / MEMORY_FILES.get(name, f"{name}.md")
        path.write_text(content, encoding="utf-8")

    def append(self, name: str, content: str):
        """追加到记忆文件."""
        existing = self.read(name)
        self.write(name, existing + "\n" + content if existing else content)

    def load_all(self) -> dict[str, str]:
        """加载所有记忆文件."""
        return {name: self.read(name) for name in MEMORY_FILES}

    def save_sprint_summary(self, sprint_number: int, content: str):
        """保存 Sprint 摘要."""
        self.ensure_dirs()
        path = self.sprints_dir / f"sprint-{sprint_number:03d}.md"
        path.write_text(content, encoding="utf-8")

    def get_last_sprint_summary(self) -> str:
        """获取最近一次 Sprint 摘要."""
        if not self.sprints_dir.exists():
            return ""
        files = sorted(self.sprints_dir.glob("sprint-*.md"))
        if not files:
            return ""
        return files[-1].read_text(encoding="utf-8")

    def generate_sprint_summary(self, state: SprintState) -> str:
        """根据 SprintState 生成 Sprint 摘要."""
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        lines = [
            f"# Sprint {state.sprint_number} - {now}",
            "",
            "## 任务结果",
            "",
            "| ID | 任务 | 状态 | 重试次数 | 结果 |",
            "|---|------|------|---------|------|",
        ]
        for task in state.tasks:
            lines.append(task.to_md_row())

        lines.append("")
        completed = state.completed_tasks
        failed = [t for t in state.tasks if t.status.value in ("failed", "blocked", "skipped")]
        lines.append(f"**完成**: {len(completed)}/{len(state.tasks)}")

        if failed:
            lines.append("")
            lines.append("## 失败/阻塞的任务")
            for task in failed:
                lines.append(f"- **{task.title}**: {task.result_summary}")

        lines.append("")
        lines.append("## 关键发现")
        lines.append("")
        lines.append("_（AI 自动填写：本轮遇到了什么问题、发现了什么、下轮要注意什么）_")
        lines.append("")

        return "\n".join(lines)

    def update_task_log(self, tasks: list[Task]):
        """更新 TASK_LOG.md."""
        lines = [
            "# Task Log",
            "",
            f"_Last updated: {datetime.now().isoformat()}_",
            "",
            "| ID | 任务 | 状态 | Branch | 重试 | 备注 |",
            "|---|------|------|--------|------|------|",
        ]
        for task in tasks:
            lines.append(task.to_md_row())
        self.write("task_log", "\n".join(lines) + "\n")

    def update_error_patterns(self, new_patterns: list[dict]):
        """追加新的错误模式到 ERROR_PATTERNS.md."""
        if not new_patterns:
            return
        existing = self.read("error_patterns")
        if not existing:
            existing = (
                "# Error Patterns\n\n"
                "_AI 自动维护。每次 Sprint Retrospective 时更新。_\n\n"
                "| 错误模式 | 根因 | 正确做法 | 发现时间 |\n"
                "|---------|------|---------|--------|\n"
            )

        now = datetime.now().strftime("%Y-%m-%d")
        for p in new_patterns:
            row = f"| {p.get('pattern','')} | {p.get('cause','')} | {p.get('fix','')} | {now} |"
            if row not in existing:
                existing += row + "\n"

        self.write("error_patterns", existing)

    def build_agent_context(self, task: Task) -> str:
        """为 AI Agent 构建单个任务的执行上下文."""
        memories = self.load_all()
        context_parts = [
            f"## 当前任务\n\n**{task.title}**\n\n{task.description}",
            "",
            "## 验收条件",
        ]
        for i, criteria in enumerate(task.acceptance_criteria, 1):
            context_parts.append(f"{i}. {criteria}")

        if task.context_notes:
            context_parts.extend(["", "## 上下文", task.context_notes])

        if memories.get("architecture"):
            # 取架构文档的前 2000 字符，避免上下文过长
            arch = memories["architecture"][:2000]
            context_parts.extend(["", "## 项目架构（摘要）", arch])

        if memories.get("error_patterns"):
            patterns = memories["error_patterns"][:1000]
            context_parts.extend(["", "## 已知坑（避免重复犯错）", patterns])

        return "\n".join(context_parts)
