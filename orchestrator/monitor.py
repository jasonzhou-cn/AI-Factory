"""AI Factory - 项目监控层：跨 Sprint 趋势分析和主动告警."""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from .models import Task, TaskStatus, SprintState
from .trust import TrustState


class AlertSeverity(str, Enum):
    INFO = "info"           # FYI
    WARNING = "warning"     # 建议关注
    CRITICAL = "critical"   # 需要立即处理


@dataclass
class Alert:
    """项目级告警."""
    severity: AlertSeverity
    title: str
    description: str
    recommendation: str
    sprint_number: int = 0
    auto_action: str = ""   # 自动触发的纠偏动作


@dataclass
class SprintSnapshot:
    """单个 Sprint 的快照（用于趋势分析）."""
    sprint_number: int = 0
    total_tasks: int = 0
    completed_tasks: int = 0
    blocked_tasks: int = 0
    first_try_pass_rate: float = 0.0
    avg_retries: float = 0.0
    trust_level: int = 1
    trust_score: float = 0.0
    modules_touched: list[str] = field(default_factory=list)
    error_patterns_added: int = 0
    human_interventions: int = 0
    duration_minutes: float = 0.0
    timestamp: str = ""


class ProjectMonitor:
    """跨 Sprint 项目监控器."""

    def __init__(self, project_root: str):
        self.project_root = Path(project_root)
        self.snapshots: list[SprintSnapshot] = []

    def record_sprint(self, state: SprintState, trust: TrustState) -> SprintSnapshot:
        """记录一个 Sprint 的快照."""
        modules = set()
        for task in state.tasks:
            # 简单启发式：从 branch 或文件路径提取模块名
            if task.branch:
                parts = task.branch.split("/")
                if len(parts) >= 3:
                    modules.add(parts[2])  # ai-factory/sprint-N/task-xxx → sprint-N

        snapshot = SprintSnapshot(
            sprint_number=state.sprint_number,
            total_tasks=len(state.tasks),
            completed_tasks=len(state.completed_tasks),
            blocked_tasks=len([t for t in state.tasks if t.status == TaskStatus.BLOCKED]),
            first_try_pass_rate=self._calc_first_try_rate(state),
            avg_retries=self._calc_avg_retries(state),
            trust_level=trust.level.value,
            trust_score=trust.score,
            modules_touched=list(modules),
            human_interventions=trust.history[-1].get("human_interventions", 0) if trust.history else 0,
            timestamp=time.strftime("%Y-%m-%d %H:%M"),
        )
        self.snapshots.append(snapshot)
        return snapshot

    def analyze(self) -> list[Alert]:
        """分析趋势，生成告警."""
        alerts = []
        if len(self.snapshots) < 2:
            return alerts

        # 1. 进度停滞检测
        alerts.extend(self._check_stall())

        # 2. 质量下滑检测
        alerts.extend(self._check_quality_decline())

        # 3. 模块反复出现检测
        alerts.extend(self._check_repeated_modules())

        # 4. 信任度虚高检测
        alerts.extend(self._check_trust_inflation())

        # 5. BLOCKED 任务堆积
        alerts.extend(self._check_blocked_backlog())

        return alerts

    def generate_health_report(self) -> str:
        """生成项目健康报告."""
        if not self.snapshots:
            return "# 项目健康报告\n\n暂无数据。"

        total_tasks = sum(s.total_tasks for s in self.snapshots)
        total_completed = sum(s.completed_tasks for s in self.snapshots)
        total_blocked = sum(s.blocked_tasks for s in self.snapshots)
        latest = self.snapshots[-1]

        lines = [
            f"# 项目健康报告 - {time.strftime('%Y-%m-%d')}",
            "",
            "## 总览",
            f"- 已完成 Sprint: {len(self.snapshots)}",
            f"- 总任务: {total_tasks} | 完成: {total_completed} | 阻塞: {total_blocked}",
            f"- 整体完成率: {total_completed / total_tasks * 100:.0f}%" if total_tasks else "- 暂无数据",
            f"- 当前信任度: {latest.trust_score:.0%} (L{latest.trust_level})",
            "",
            "## 趋势",
        ]

        # Sprint 完成率趋势
        rates = []
        for s in self.snapshots:
            rate = s.completed_tasks / s.total_tasks * 100 if s.total_tasks else 0
            rates.append(f"Sprint {s.sprint_number}: {rate:.0f}%")
        lines.append("- " + " → ".join(rates))
        lines.append("")

        # 告警
        alerts = self.analyze()
        if alerts:
            lines.append("## ⚠️ 需要关注")
            for i, alert in enumerate(alerts, 1):
                icon = {"info": "ℹ️", "warning": "⚠️", "critical": "🚨"}[alert.severity.value]
                lines.append(f"{i}. {icon} **{alert.title}**")
                lines.append(f"   {alert.description}")
                lines.append(f"   建议: {alert.recommendation}")
                lines.append("")

        # 质量指标
        avg_pass_rate = sum(s.first_try_pass_rate for s in self.snapshots) / len(self.snapshots)
        avg_retries = sum(s.avg_retries for s in self.snapshots) / len(self.snapshots)
        lines.extend([
            "## 📊 质量指标",
            f"- 平均首次通过率: {avg_pass_rate:.0%}",
            f"- 平均每任务重试: {avg_retries:.1f} 次",
            "",
        ])

        return "\n".join(lines)

    def _check_stall(self) -> list[Alert]:
        """检测进度停滞."""
        alerts = []
        recent = self.snapshots[-3:] if len(self.snapshots) >= 3 else self.snapshots[-2:]

        low_count = sum(1 for s in recent if s.total_tasks > 0 and
                        s.completed_tasks / s.total_tasks < 0.5)

        if low_count >= 2:
            alerts.append(Alert(
                severity=AlertSeverity.WARNING,
                title="进度停滞",
                description=f"最近 {len(recent)} 个 Sprint 完成率都低于 50%",
                recommendation="检查任务是否太难或需求不清。考虑拆分任务或重新评估范围。",
                sprint_number=recent[-1].sprint_number,
                auto_action="暂停新 Sprint，等当前阻塞任务解决后再继续",
            ))
        return alerts

    def _check_quality_decline(self) -> list[Alert]:
        """检测质量下滑."""
        alerts = []
        if len(self.snapshots) < 3:
            return alerts

        rates = [s.first_try_pass_rate for s in self.snapshots[-3:]]
        if rates[0] > rates[1] > rates[2] and rates[2] < 0.5:
            alerts.append(Alert(
                severity=AlertSeverity.WARNING,
                title="质量下滑",
                description=f"首次通过率连续下降: {rates[0]:.0%} → {rates[1]:.0%} → {rates[2]:.0%}",
                recommendation="可能进入了不熟悉的新领域。考虑降低信任度或增加人工 review。",
                sprint_number=self.snapshots[-1].sprint_number,
                auto_action="自动降级信任度一级",
            ))
        return alerts

    def _check_repeated_modules(self) -> list[Alert]:
        """检测同一模块反复出现."""
        alerts = []
        if len(self.snapshots) < 3:
            return alerts

        recent = self.snapshots[-3:]
        module_counter = Counter()
        for s in recent:
            module_counter.update(s.modules_touched)

        for module, count in module_counter.most_common(3):
            if count >= 3:
                alerts.append(Alert(
                    severity=AlertSeverity.WARNING,
                    title=f"模块 '{module}' 反复出现",
                    description=f"最近 3 个 Sprint 中有 {count} 次涉及该模块",
                    recommendation="可能存在架构问题（耦合太紧？接口不清？）。建议做一次架构评审。",
                    sprint_number=self.snapshots[-1].sprint_number,
                    auto_action="生成重构建议，推荐加入 BACKLOG",
                ))
        return alerts

    def _check_trust_inflation(self) -> list[Alert]:
        """检测信任度虚高."""
        alerts = []
        if len(self.snapshots) < 3:
            return alerts

        recent = self.snapshots[-3:]
        trust_rising = all(
            recent[i].trust_score <= recent[i + 1].trust_score
            for i in range(len(recent) - 1)
        )
        interventions_rising = sum(s.human_interventions for s in recent) > 3

        if trust_rising and interventions_rising:
            alerts.append(Alert(
                severity=AlertSeverity.CRITICAL,
                title="信任度虚高",
                description="信任度在上升，但人工介入也在增加。指标不可信。",
                recommendation="强制降级信任度，增加人工验收比例。",
                sprint_number=self.snapshots[-1].sprint_number,
                auto_action="强制降级信任度一级",
            ))
        return alerts

    def _check_blocked_backlog(self) -> list[Alert]:
        """检测 BLOCKED 任务堆积."""
        alerts = []
        recent = self.snapshots[-2:] if len(self.snapshots) >= 2 else self.snapshots
        total_blocked = sum(s.blocked_tasks for s in recent)

        if total_blocked >= 3:
            alerts.append(Alert(
                severity=AlertSeverity.WARNING,
                title="BLOCKED 任务堆积",
                description=f"最近 {len(recent)} 个 Sprint 累积了 {total_blocked} 个阻塞任务",
                recommendation="需要人集中处理阻塞任务，或重新定义这些任务。",
                sprint_number=recent[-1].sprint_number,
                auto_action="在下一轮 Sprint Planning 时优先展示 BLOCKED 任务",
            ))
        return alerts

    def _calc_first_try_rate(self, state: SprintState) -> float:
        """计算首次通过率."""
        if not state.tasks:
            return 0.0
        first_try = sum(1 for t in state.tasks
                       if t.status == TaskStatus.DONE and t.retry_count <= 1)
        return first_try / len(state.tasks)

    def _calc_avg_retries(self, state: SprintState) -> float:
        """计算平均重试次数."""
        if not state.tasks:
            return 0.0
        return sum(t.retry_count for t in state.tasks) / len(state.tasks)
