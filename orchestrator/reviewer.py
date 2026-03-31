"""AI Factory - 需求审查器：AI 审查需求的合理性，向人反馈问题."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from .models import Task


class Severity(str, Enum):
    BLOCKER = "blocker"       # 必须人处理，否则不能继续
    WARNING = "warning"       # 建议修复，但不阻塞
    INFO = "info"             # FYI，AI 自己处理了


class Category(str, Enum):
    CLARITY = "clarity"           # 验收条件不明确
    CONSISTENCY = "consistency"   # 与已有任务/架构矛盾
    COMPLETENESS = "completeness" # 缺少依赖/前置条件
    SCOPE = "scope"               # 任务太大/太小/越界
    RISK = "risk"                 # 安全/权限/数据风险
    AUTONOMOUS = "autonomous"     # AI 自己处理了


@dataclass
class ReviewIssue:
    """单个审查问题."""
    task_id: str
    task_title: str
    severity: Severity
    category: Category
    description: str                  # 问题描述
    original: str = ""                # 原始内容（如验收条件）
    suggested_fix: str = ""           # 建议修复
    auto_fixed: bool = False          # AI 是否已经自动修复
    needs_human: bool = False         # 是否需要人确认


@dataclass
class ReviewReport:
    """需求审查报告."""
    issues: list[ReviewIssue] = field(default_factory=list)
    tasks_reviewed: int = 0
    tasks_clean: int = 0

    @property
    def blockers(self) -> list[ReviewIssue]:
        return [i for i in self.issues if i.severity == Severity.BLOCKER]

    @property
    def warnings(self) -> list[ReviewIssue]:
        return [i for i in self.issues if i.severity == Severity.WARNING]

    @property
    def has_blockers(self) -> bool:
        return len(self.blockers) > 0

    @property
    def auto_fixed_count(self) -> int:
        return sum(1 for i in self.issues if i.auto_fixed)

    def to_markdown(self) -> str:
        """生成给人看的审查报告."""
        lines = [
            f"# ⚠️ 需求审查报告",
            "",
            f"审查了 **{self.tasks_reviewed}** 个任务，"
            f"**{self.tasks_clean}** 个无问题，"
            f"**{len(self.issues)}** 个有问题。",
            "",
        ]

        if self.auto_fixed_count:
            lines.append(f"其中 **{self.auto_fixed_count}** 个 AI 已自动修复。")
            lines.append("")

        # Blockers
        blockers = self.blockers
        if blockers:
            lines.append("## 🚫 必须处理（阻塞）")
            lines.append("")
            for issue in blockers:
                lines.append(f"### Task {issue.task_id}: {issue.task_title}")
                lines.append(f"**问题**: {issue.description}")
                if issue.original:
                    lines.append(f"- ❌ 原始: {issue.original}")
                if issue.suggested_fix:
                    lines.append(f"- ✅ 建议: {issue.suggested_fix}")
                lines.append("")

        # Warnings
        warnings = self.warnings
        if warnings:
            lines.append("## ⚠️ 建议处理（不阻塞）")
            lines.append("")
            for issue in warnings:
                fixed_tag = " 🤖 已自动修复" if issue.auto_fixed else ""
                lines.append(f"- **{issue.task_id}** {issue.description}{fixed_tag}")
                if issue.suggested_fix and not issue.auto_fixed:
                    lines.append(f"  建议: {issue.suggested_fix}")
            lines.append("")

        # Auto-fixed
        auto_fixed = [i for i in self.issues if i.auto_fixed and i.severity == Severity.INFO]
        if auto_fixed:
            lines.append("## 🤖 AI 已处理")
            lines.append("")
            for issue in auto_fixed:
                lines.append(f"- **{issue.task_id}** {issue.description}")
            lines.append("")

        return "\n".join(lines)


# ── 模糊词汇检测 ──────────────────────────────────────────

VAGUE_WORDS = [
    "好用的", "快速的", "合理的", "合适的", "尽量",
    "大概", "差不多", "可能", "也许", "某种程度",
    "nice", "good", "fast", "reasonable", "appropriate",
    "maybe", "somehow", "etc", "and so on",
]


def check_clarity(task: Task) -> list[ReviewIssue]:
    """检查验收条件是否明确可测试."""
    issues = []

    # 没有验收条件
    if not task.acceptance_criteria:
        issues.append(ReviewIssue(
            task_id=task.id,
            task_title=task.title,
            severity=Severity.BLOCKER,
            category=Category.CLARITY,
            description="没有验收条件，无法判断是否完成",
            suggested_fix="添加可测试的验收条件，例如：'调用 X 接口返回 Y 结果'",
        ))
        return issues

    # 检查模糊词汇
    for criteria in task.acceptance_criteria:
        for word in VAGUE_WORDS:
            if word.lower() in criteria.lower():
                issues.append(ReviewIssue(
                    task_id=task.id,
                    task_title=task.title,
                    severity=Severity.WARNING,
                    category=Category.CLARITY,
                    description=f'验收条件包含模糊词汇 "{word}"',
                    original=criteria,
                    suggested_fix="用可量化的指标替换，例如：'≤ 2 秒' 替代 '快速的'",
                ))

    # 检查是否有可测试性（包含动词如"返回"、"显示"、"等于"）
    testable_verbs = ["返回", "显示", "包含", "等于", "大于", "小于", "等于",
                      "return", "display", "contain", "equal", "pass", "assert"]
    has_testable = any(
        any(verb in c.lower() for verb in testable_verbs)
        for c in task.acceptance_criteria
    )
    if not has_testable and task.acceptance_criteria:
        issues.append(ReviewIssue(
            task_id=task.id,
            task_title=task.title,
            severity=Severity.WARNING,
            category=Category.CLARITY,
            description="验收条件可能不可测试 — 缺少可验证的动词",
            suggested_fix="确保每个验收条件包含 '返回/显示/包含/等于' 等可验证的描述",
        ))

    return issues


def check_scope(task: Task, max_retries: int = 3) -> list[ReviewIssue]:
    """检查任务粒度是否合理."""
    issues = []

    # 描述太长可能任务太大
    desc_len = len(task.description) + sum(len(c) for c in task.acceptance_criteria)
    if desc_len > 2000:
        issues.append(ReviewIssue(
            task_id=task.id,
            task_title=task.title,
            severity=Severity.WARNING,
            category=Category.SCOPE,
            description="任务描述过长，可能需要拆分",
            suggested_fix=f"考虑拆成 2-3 个更小的任务（当前 {desc_len} 字符）",
        ))

    # 没有描述的任务
    if not task.description.strip():
        issues.append(ReviewIssue(
            task_id=task.id,
            task_title=task.title,
            severity=Severity.BLOCKER,
            category=Category.CLARITY,
            description="任务描述为空",
            suggested_fix="添加任务描述，说明要做什么、为什么做",
        ))

    return issues


def check_risk(task: Task) -> list[ReviewIssue]:
    """检查安全/权限/数据风险."""
    issues = []
    text = (task.title + " " + task.description + " " +
            " ".join(task.acceptance_criteria)).lower()

    # 删除操作
    delete_keywords = ["删除", "delete", "remove", "drop", "清理", "purge"]
    if any(kw in text for kw in delete_keywords):
        issues.append(ReviewIssue(
            task_id=task.id,
            task_title=task.title,
            severity=Severity.BLOCKER,
            category=Category.RISK,
            description="涉及删除操作，需要确认策略",
            suggested_fix="请确认：硬删除 vs 软删除？是否需要确认弹窗？是否有回收站？",
            needs_human=True,
        ))

    # 认证/权限
    auth_keywords = ["登录", "认证", "权限", "login", "auth", "permission", "role", "admin"]
    if any(kw in text for kw in auth_keywords):
        issues.append(ReviewIssue(
            task_id=task.id,
            task_title=task.title,
            severity=Severity.BLOCKER,
            category=Category.RISK,
            description="涉及认证/权限，需要人确认设计方案",
            needs_human=True,
        ))

    return issues


def check_dependencies(task: Task, all_tasks: list[Task]) -> list[ReviewIssue]:
    """检查任务依赖是否满足."""
    issues = []
    text = (task.title + " " + task.description).lower()

    # 简单启发式：如果描述中提到其他任务的功能，检查是否已完成
    for other in all_tasks:
        if other.id == task.id:
            continue
        # 如果当前任务描述中提到另一个任务的标题关键词
        other_keywords = other.title.split()
        if len(other_keywords) >= 2:
            match_count = sum(1 for kw in other_keywords if kw.lower() in text)
            if match_count >= 2 and other.status.value in ("pending", "in_progress"):
                issues.append(ReviewIssue(
                    task_id=task.id,
                    task_title=task.title,
                    severity=Severity.WARNING,
                    category=Category.COMPLETENESS,
                    description=f'可能依赖 Task {other.id} "{other.title}"（尚未完成）',
                    suggested_fix="确认依赖关系，必要时调整任务顺序",
                ))

    return issues


def review_tasks(tasks: list[Task]) -> ReviewReport:
    """审查所有任务，生成报告."""
    report = ReviewReport(tasks_reviewed=len(tasks))

    for task in tasks:
        task_issues = []
        task_issues.extend(check_clarity(task))
        task_issues.extend(check_scope(task))
        task_issues.extend(check_risk(task))
        task_issues.extend(check_dependencies(task, tasks))

        if task_issues:
            report.issues.extend(task_issues)
        else:
            report.tasks_clean += 1

    return report
