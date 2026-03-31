"""AI Factory - 验收测试管理：三层测试架构."""
from __future__ import annotations

import hashlib
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .models import Task, TestResult


@dataclass
class AcceptanceResult:
    """三层验收结果."""
    layer1_auto: TestResult | None = None       # 自动化测试
    layer2_reviewer: TestResult | None = None   # AI Reviewer 测试
    layer3_human: bool = False                  # 人确认

    @property
    def all_passed(self) -> bool:
        l1 = self.layer1_auto.passed if self.layer1_auto else True
        l2 = self.layer2_reviewer.passed if self.layer2_reviewer else True
        return l1 and l2 and self.layer3_human


class AcceptanceManager:
    """管理验收测试的执行和保护."""

    def __init__(self, project_root: str):
        self.project_root = Path(project_root)
        self.acceptance_dir = self.project_root / "tests" / "acceptance"

    def get_acceptance_tests(self, task_id: str) -> list[Path]:
        """获取某任务的验收测试文件."""
        if not self.acceptance_dir.exists():
            return []
        pattern = f"test_acceptance_{task_id}_*.py"
        return list(self.acceptance_dir.glob(pattern))

    def verify_acceptance_integrity(self, task_id: str) -> dict:
        """验证验收测试没有被 AI 篡改."""
        # 检查 .ai-factory/acceptance_hashes.json 中记录的 hash
        hash_file = self.project_root / ".ai-factory" / "acceptance_hashes.json"
        if not hash_file.exists():
            return {"status": "no_hashes", "message": "No hash records found"}

        import json
        hashes = json.loads(hash_file.read_text(encoding="utf-8"))
        tests = self.get_acceptance_tests(task_id)

        for test_file in tests:
            current_hash = hashlib.sha256(test_file.read_bytes()).hexdigest()
            recorded_hash = hashes.get(str(test_file), "")
            if current_hash != recorded_hash:
                return {
                    "status": "tampered",
                    "file": str(test_file),
                    "message": f"Acceptance test {test_file.name} has been modified!",
                }

        return {"status": "intact", "message": "All acceptance tests verified"}

    def run_acceptance_tests(self, task_id: str, timeout: int = 120) -> TestResult:
        """运行 Layer 1 自动化验收测试."""
        tests = self.get_acceptance_tests(task_id)
        if not tests:
            return TestResult(passed=True, total=0, output="No acceptance tests defined")

        test_paths = " ".join(str(t) for t in tests)
        cmd = f"pytest {test_paths} -x -q --tb=short"

        try:
            result = subprocess.run(
                cmd, shell=True, cwd=str(self.project_root),
                capture_output=True, text=True, timeout=timeout,
            )
            output = result.stdout + result.stderr
            return TestResult(
                passed=result.returncode == 0,
                output=output[-2000:],
            )
        except subprocess.TimeoutExpired:
            return TestResult(passed=False, output="Acceptance tests timed out")

    def run_reviewer_tests(self, task: Task, timeout: int = 120) -> TestResult:
        """运行 Layer 2 AI Reviewer 测试（边界条件 + 错误输入）."""
        # 生成边界测试命令
        reviewer_tests = self.acceptance_dir / f"test_reviewer_{task.id}_*.py"
        test_files = list(self.acceptance_dir.glob(f"test_reviewer_{task.id}_*.py"))

        if not test_files:
            return TestResult(passed=True, total=0, output="No reviewer tests")

        test_paths = " ".join(str(t) for t in test_files)
        cmd = f"pytest {test_paths} -x -q --tb=short"

        try:
            result = subprocess.run(
                cmd, shell=True, cwd=str(self.project_root),
                capture_output=True, text=True, timeout=timeout,
            )
            output = result.stdout + result.stderr
            return TestResult(
                passed=result.returncode == 0,
                output=output[-2000:],
            )
        except subprocess.TimeoutExpired:
            return TestResult(passed=False, output="Reviewer tests timed out")

    def save_acceptance_hashes(self):
        """保存所有验收测试的 hash（在 Sprint Planning 时调用）."""
        import json

        hash_file = self.project_root / ".ai-factory" / "acceptance_hashes.json"
        hash_file.parent.mkdir(parents=True, exist_ok=True)

        hashes = {}
        if self.acceptance_dir.exists():
            for test_file in self.acceptance_dir.glob("test_acceptance_*.py"):
                hashes[str(test_file)] = hashlib.sha256(
                    test_file.read_bytes()
                ).hexdigest()

        hash_file.write_text(
            json.dumps(hashes, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    @staticmethod
    def generate_acceptance_template(task: Task) -> str:
        """为任务生成验收测试模板."""
        criteria_lines = ""
        for i, criteria in enumerate(task.acceptance_criteria, 1):
            safe_name = criteria[:40].replace(" ", "_").replace("/", "_").lower()
            criteria_lines += f"""
def test_{task.id}_criteria_{i}():
    \"\"\"验收条件 {i}: {criteria[:80]}\"\"\"
    # TODO: 根据验收条件实现具体断言
    # 示例：
    # result = your_api_call(...)
    # assert result.status_code == 200
    # assert "expected_field" in result.json()
    pass
"""

        return f'''"""验收测试 - Task {task.id}: {task.title[:60]}

⚠️ 此文件由人在 Sprint Planning 时定义。
AI 执行时不得修改此文件。
"""

{criteria_lines}
'''
