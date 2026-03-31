"""AI Factory - 信任度管理器：动态调整人类介入频率."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class AutonomyLevel(int, Enum):
    """四级自动化."""
    MANUAL = 1          # 每个任务人确认
    SEMI_AUTO = 2       # 测试失败时找人
    QUASI_AUTO = 3      # Sprint 结束后批量 review
    FULL_AUTO = 4       # 多个 Sprint 连续跑，只做周期审计


@dataclass
class TaskMetrics:
    """单个任务的执行指标."""
    task_id: str = ""
    test_passed_on_first_try: bool = False
    retry_count: int = 0
    modified_files_in_scope: bool = True    # 是否只改了相关文件
    human_intervened: bool = False


@dataclass
class SprintMetrics:
    """单个 Sprint 的执行指标."""
    sprint_number: int = 0
    total_tasks: int = 0
    completed_tasks: int = 0
    first_try_pass_rate: float = 0.0        # 首次测试通过率
    avg_retries: float = 0.0                # 平均重试次数
    blocker_count: int = 0                  # blocker 数
    out_of_scope_changes: int = 0           # 越界修改次数
    new_error_patterns: int = 0             # 新增错误模式数
    human_interventions: int = 0            # 人介入次数
    duration_minutes: float = 0.0


@dataclass
class TrustState:
    """信任度状态."""
    score: float = 0.0                      # 0.0 - 1.0
    level: AutonomyLevel = AutonomyLevel.MANUAL
    consecutive_good_sprints: int = 0       # 连续"好"Sprint 数
    total_sprints: int = 0
    last_upgrade_at: Optional[str] = None
    last_downgrade_at: Optional[str] = None
    history: list[dict] = field(default_factory=list)


class TrustManager:
    """管理信任度和自动化级别."""

    # 升级阈值
    UPGRADE_THRESHOLDS = {
        AutonomyLevel.MANUAL: {
            "consecutive_good": 2,          # 连续 2 个好 Sprint
            "min_first_try_rate": 0.6,      # 首次通过率 ≥ 60%
        },
        AutonomyLevel.SEMI_AUTO: {
            "consecutive_good": 3,
            "min_first_try_rate": 0.7,
            "max_blockers": 0,              # 零 blocker
        },
        AutonomyLevel.QUASI_AUTO: {
            "consecutive_good": 5,
            "min_first_try_rate": 0.8,
            "max_avg_retries": 1.0,
            "max_out_of_scope": 0,
        },
    }

    # 降级触发器（任何一条命中就降级）
    DOWNGRADE_TRIGGERS = [
        "single_task_retries_3",            # 单个任务重试 ≥ 3
        "out_of_scope_changes",             # 越界修改
        "error_patterns_surge",             # 错误模式激增
        "human_found_issue",                # 人发现 AI 没发现的问题
    ]

    def evaluate_sprint(self, metrics: SprintMetrics, state: TrustState) -> TrustState:
        """根据 Sprint 指标更新信任度."""
        state.total_sprints += 1

        # 判断本轮是否"好"
        is_good = self._is_good_sprint(metrics, state.level)

        if is_good:
            state.consecutive_good_sprints += 1
        else:
            state.consecutive_good_sprints = 0

        # 检查是否应该降级
        should_downgrade = self._check_downgrade(metrics)
        if should_downgrade:
            state = self._downgrade(state, "sprint metrics triggered downgrade")
        else:
            # 检查是否应该升级
            should_upgrade = self._check_upgrade(state)
            if should_upgrade:
                state = self._upgrade(state)

        # 更新分数
        state.score = self._calculate_score(metrics, state)

        # 记录历史
        state.history.append({
            "sprint": metrics.sprint_number,
            "level": state.level.value,
            "score": round(state.score, 2),
            "is_good": is_good,
        })

        return state

    def _is_good_sprint(self, metrics: SprintMetrics, level: AutonomyLevel) -> bool:
        """判断 Sprint 是否达标."""
        if metrics.total_tasks == 0:
            return False

        # 基本门槛
        if metrics.completed_tasks / metrics.total_tasks < 0.5:
            return False
        if metrics.blocker_count > 2:
            return False

        # 按级别要求
        thresholds = self.UPGRADE_THRESHOLDS.get(level, {})
        min_rate = thresholds.get("min_first_try_rate", 0.5)
        if metrics.first_try_pass_rate < min_rate:
            return False

        return True

    def _check_downgrade(self, metrics: SprintMetrics) -> bool:
        """检查是否需要降级."""
        if metrics.blocker_count > 2:
            return True
        if metrics.out_of_scope_changes > 1:
            return True
        if metrics.new_error_patterns > 3:
            return True
        return False

    def _check_upgrade(self, state: TrustState) -> bool:
        """检查是否可以升级."""
        thresholds = self.UPGRADE_THRESHOLDS.get(state.level, {})
        required = thresholds.get("consecutive_good", 999)
        return state.consecutive_good_sprints >= required

    def _upgrade(self, state: TrustState) -> TrustState:
        """升级自动化级别."""
        if state.level.value < AutonomyLevel.FULL_AUTO.value:
            old = state.level
            state.level = AutonomyLevel(state.level.value + 1)
            state.last_upgrade_at = time.strftime("%Y-%m-%dT%H:%M:%S")
            print(f"   ⬆️  自动化升级: {old.name} → {state.level.name}")
        return state

    def _downgrade(self, state: TrustState, reason: str) -> TrustState:
        """降级自动化级别."""
        if state.level.value > AutonomyLevel.MANUAL.value:
            old = state.level
            state.level = AutonomyLevel(state.level.value - 1)
            state.consecutive_good_sprints = 0
            state.last_downgrade_at = time.strftime("%Y-%m-%dT%H:%M:%S")
            print(f"   ⬇️  自动化降级: {old.name} → {state.level.name} ({reason})")
        return state

    def _calculate_score(self, metrics: SprintMetrics, state: TrustState) -> float:
        """计算信任度分数 0.0 - 1.0."""
        scores = []

        # 首次通过率权重 40%
        if metrics.total_tasks > 0:
            scores.append(metrics.first_try_pass_rate * 0.4)

        # 完成率权重 30%
        if metrics.total_tasks > 0:
            scores.append((metrics.completed_tasks / metrics.total_tasks) * 0.3)

        # blocker 影响权重 15%
        blocker_score = max(0, 1 - metrics.blocker_count * 0.3)
        scores.append(blocker_score * 0.15)

        # 连续好 Sprint 权重 15%
        streak_score = min(1.0, state.consecutive_good_sprints / 5)
        scores.append(streak_score * 0.15)

        return min(1.0, sum(scores))

    def get_notification_policy(self, level: AutonomyLevel) -> dict:
        """获取当前级别的通知策略."""
        policies = {
            AutonomyLevel.MANUAL: {
                "on_task_complete": "notify",       # 每个任务完成都通知
                "on_test_fail": "notify",           # 测试失败立即通知
                "on_sprint_end": "notify",          # Sprint 结束通知
                "on_blocker": "notify_and_wait",    # blocker 通知并等回复
                "sprint_report": "always",
            },
            AutonomyLevel.SEMI_AUTO: {
                "on_task_complete": "silent",
                "on_test_fail": "notify",           # 只有失败才通知
                "on_sprint_end": "notify",
                "on_blocker": "notify_and_wait",
                "sprint_report": "always",
            },
            AutonomyLevel.QUASI_AUTO: {
                "on_task_complete": "silent",
                "on_test_fail": "silent",           # 自己处理
                "on_sprint_end": "notify",          # Sprint 结束才通知
                "on_blocker": "notify_no_wait",     # 通知但不等，跳过继续
                "sprint_report": "always",
            },
            AutonomyLevel.FULL_AUTO: {
                "on_task_complete": "silent",
                "on_test_fail": "silent",
                "on_sprint_end": "silent",          # 连续跑
                "on_blocker": "log_only",           # 只记日志
                "sprint_report": "periodic",        # 周期性汇总报告
            },
        }
        return policies.get(level, policies[AutonomyLevel.MANUAL])
