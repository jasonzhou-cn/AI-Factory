"""AI Factory - Checkpoint 管理器：掉线恢复 + 进度追踪."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional


@dataclass
class Checkpoint:
    """执行检查点."""
    task_id: str = ""
    sprint_number: int = 0
    phase: str = ""                     # "reading" / "editing" / "testing" / "fixing"
    step_index: int = 0
    completed_steps: list[str] = field(default_factory=list)
    modified_files: list[str] = field(default_factory=list)
    test_passed: bool = False
    agent_output: str = ""              # 最后一次 agent 输出的摘要
    error_snapshot: str = ""            # 如果在修 bug，记录当前错误
    retry_count: int = 0
    timestamp: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S"))
    alive_ping: str = ""               # 最后一次心跳时间

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Checkpoint:
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class CheckpointManager:
    """管理 checkpoint 的保存、读取、恢复."""

    def __init__(self, project_root: str):
        self.project_root = Path(project_root)
        self.checkpoint_dir = self.project_root / ".ai-factory" / "checkpoints"
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

    def save(self, checkpoint: Checkpoint):
        """保存 checkpoint."""
        path = self.checkpoint_dir / f"{checkpoint.task_id}.json"
        path.write_text(
            json.dumps(checkpoint.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def load(self, task_id: str) -> Optional[Checkpoint]:
        """加载 checkpoint."""
        path = self.checkpoint_dir / f"{task_id}.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return Checkpoint.from_dict(data)
        except Exception:
            return None

    def clear(self, task_id: str):
        """清除 checkpoint（任务完成后）."""
        path = self.checkpoint_dir / f"{task_id}.json"
        if path.exists():
            path.unlink()

    def ping(self, task_id: str):
        """更新心跳时间."""
        cp = self.load(task_id)
        if cp:
            cp.alive_ping = time.strftime("%Y-%m-%dT%H:%M:%S")
            self.save(cp)

    def is_alive(self, task_id: str, timeout_seconds: int = 120) -> bool:
        """检查进程是否还活着（基于心跳）."""
        cp = self.load(task_id)
        if not cp or not cp.alive_ping:
            return False
        try:
            last_ping = time.mktime(time.strptime(cp.alive_ping, "%Y-%m-%dT%H:%M:%S"))
            now = time.time()
            return (now - last_ping) < timeout_seconds
        except Exception:
            return False

    def get_resume_point(self, task_id: str) -> Optional[Checkpoint]:
        """获取恢复点."""
        cp = self.load(task_id)
        if not cp:
            return None

        age_seconds = 0
        try:
            ts = time.mktime(time.strptime(cp.timestamp, "%Y-%m-%dT%H:%M:%S"))
            age_seconds = time.time() - ts
        except Exception:
            pass

        # 超过 1 小时的 checkpoint 可能已过期
        if age_seconds > 3600:
            print(f"   ⚠️  Checkpoint 已过期（{age_seconds/60:.0f} 分钟前），可能需要重做")
            return cp  # 返回但标记为可能过期

        return cp

    def build_resume_prompt(self, checkpoint: Checkpoint) -> str:
        """构建恢复执行的提示词."""
        steps_text = "\n".join(
            f"  ✅ {i+1}. {step}"
            for i, step in enumerate(checkpoint.completed_steps)
        )
        files_text = ", ".join(checkpoint.modified_files) if checkpoint.modified_files else "无"

        return f"""
## 任务恢复

你之前的执行中断了，现在从断点继续。

### 已完成的步骤：
{steps_text}

### 已修改的文件：
{files_text}

### 当前状态：
- 阶段：{checkpoint.phase}
- 重试次数：{checkpoint.retry_count}
- 测试状态：{"通过" if checkpoint.test_passed else "未通过/未执行"}

### 请从以下步骤继续：
不要重复已完成的步骤。直接从下一步开始。
如果不确定状态，先检查已修改的文件是否和预期一致。
"""
