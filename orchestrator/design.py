"""AI Factory - 设计任务处理器：选项驱动的设计流程."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum


class DesignPhase(str, Enum):
    """设计子阶段."""
    REFERENCE = "reference"           # Step 1: 找参考
    REFERENCE_CHOSEN = "chosen"       # 人选择了一个方向
    CONSTRAINTS = "constraints"       # Step 2: 定约束
    CONSTRAINTS_DONE = "done"         # 人回答了约束问题
    PROTOTYPE = "prototype"           # Step 3: 生成原型
    PROTOTYPE_REVIEWED = "reviewed"   # 人看了原型
    FINALIZED = "finalized"           # 确认完成，可以进开发


@dataclass
class DesignOption:
    """一个设计方案."""
    name: str = ""                    # "A: Notion 风格"
    description: str = ""             # 描述文字
    style_tokens: dict = field(default_factory=dict)  # {"color": "dark", "density": "compact", ...}
    reference_url: str = ""           # 参考链接（如有）


@dataclass
class DesignConstraints:
    """设计约束（人回答的 5 个问题）."""
    theme: str = ""                   # "light" / "dark" / "auto"
    navigation: str = ""              # "sidebar" / "top" / "hybrid"
    density: str = ""                 # "compact" / "comfortable" / "spacious"
    primary_color: str = ""           # 主色
    target_user: str = ""             # "internal" / "external" / "mobile-first"
    component_library: str = "shadcn/ui"  # 默认用 shadcn/ui
    icon_set: str = "lucide"          # 默认用 Lucide
    font: str = "Inter"               # 默认用 Inter
    extra_notes: str = ""


@dataclass
class DesignTask:
    """设计任务的状态."""
    task_id: str = ""
    current_phase: DesignPhase = DesignPhase.REFERENCE
    options: list[DesignOption] = field(default_factory=list)
    chosen_option: DesignOption | None = None
    constraints: DesignConstraints = field(default_factory=DesignConstraints)
    prototype_path: str = ""          # HTML 原型文件路径
    revision_count: int = 0
    max_revisions: int = 3            # 最多改几轮


def build_reference_prompt(task_description: str) -> str:
    """Step 1: 让 AI 生成 5 个设计参考方案."""
    return f"""
## 设计任务：{task_description}

请生成 5 个不同的设计风格方向供用户选择。

### 输出格式（严格 JSON）：
```json
[
  {{
    "name": "A: 风格名称",
    "description": "一句话描述风格特点（15字以内）",
    "style_tokens": {{
      "theme": "light/dark",
      "navigation": "sidebar/top/hybrid",
      "density": "compact/comfortable/spacious",
      "vibe": "modern/corporate/playful/minimal"
    }}
  }}
]
```

### 约束：
- 5 个方案之间必须有明显差异（不是微调）
- 不要描述"好看"，要描述具体风格特征
- 不需要生成任何代码或截图，只输出方案描述
"""


def build_constraint_questions(task_description: str, chosen: DesignOption) -> str:
    """Step 2: 基于选择的方向，问 5 个约束问题."""
    return f"""
## 用户选择了：{chosen.name}
{chosen.description}

### 请回答以下问题（每个问题选一个答案）：

1. **配色**：浅色 / 深色 / 自动跟随系统？
2. **导航**：侧边栏 / 顶部导航 / 混合？
3. **信息密度**：紧凑（信息多）/ 适中 / 宽松（大量留白）？
4. **主色调**：用什么颜色？（如：深蓝、绿色、黑白灰）
5. **用户群体**：内部员工 / 外部客户 / 移动端优先？

### 自动选择（你不需要回答）：
- 组件库：shadcn/ui（业界标准，AI 生成能力强）
- 图标：Lucide（统一风格，免费）
- 字体：Inter（清晰可读，免费）

如果自动选择的你不满意，在回答中说明。
"""


def build_prototype_prompt(
    task_description: str,
    chosen: DesignOption,
    constraints: DesignConstraints,
) -> str:
    """Step 3: 生成 HTML 原型."""
    return f"""
## 设计任务：{task_description}

### 选择的方向：{chosen.name}
{chosen.description}

### 设计约束：
- 配色：{constraints.theme}
- 导航方式：{constraints.navigation}
- 信息密度：{constraints.density}
- 主色调：{constraints.primary_color}
- 用户群体：{constraints.target_user}
- 组件库：{constraints.component_library}
- 图标：{constraints.icon_set}
- 字体：{constraints.font}
{f"- 补充：{constraints.extra_notes}" if constraints.extra_notes else ""}

### 要求：
1. 生成一个完整的单文件 HTML（含内联 CSS）
2. 使用 Tailwind CSS CDN
3. 图标用 Lucide CDN
4. 只包含 HTML 结构和样式，不需要 JavaScript 交互逻辑
5. 包含以下关键页面元素（根据任务需求）：
   - 导航结构
   - 主要内容区域
   - 至少一个列表/表格
   - 空状态展示

### 重要：只输出 HTML 代码，不要解释。
"""


def build_revision_prompt(
    feedback: str,
    constraints: DesignConstraints,
) -> str:
    """基于用户反馈微调."""
    return f"""
## 微调修改

用户反馈：{feedback}

### 当前约束（保持不变，除非反馈中有修改）：
- 配色：{constraints.theme}
- 主色调：{constraints.primary_color}
- 导航方式：{constraints.navigation}
- 信息密度：{constraints.density}

### 要求：
1. 只修改用户提到的部分
2. 不要改用户没提到的部分
3. 输出完整的 HTML（替换整个文件）

### 重要：只输出 HTML 代码，不要解释。
"""


def should_accept_design(task: DesignTask) -> tuple[bool, str]:
    """判断设计任务是否可以进入开发阶段."""
    if task.current_phase != DesignPhase.PROTOTYPE_REVIEWED:
        return False, f"当前阶段是 {task.current_phase.value}，还没到确认阶段"

    if task.revision_count >= task.max_revisions:
        return True, f"已修改 {task.revision_count} 轮（上限 {task.max_revisions}），自动进入开发"

    return True, "设计已确认"


def format_options_for_display(options: list[DesignOption]) -> str:
    """格式化方案供用户选择."""
    lines = ["请从以下方案中选择：\n"]
    for i, opt in enumerate(options):
        lines.append(f"  {chr(65+i)}. {opt.name}")
        lines.append(f"     {opt.description}")
        if opt.style_tokens:
            tokens = []
            for k, v in opt.style_tokens.items():
                tokens.append(f"{k}={v}")
            lines.append(f"     风格: {', '.join(tokens)}")
        lines.append("")
    lines.append("输入 A-E 选择一个方向：")
    return "\n".join(lines)


def format_constraints_summary(constraints: DesignConstraints) -> str:
    """格式化约束确认."""
    return f"""
确认设计约束：
  配色：{constraints.theme or '未定'}
  导航：{constraints.navigation or '未定'}
  密度：{constraints.density or '未定'}
  主色：{constraints.primary_color or '未定'}
  用户：{constraints.target_user or '未定'}
  组件库：{constraints.component_library}
  图标：{constraints.icon_set}
  字体：{constraints.font}

确认？(回车=确认，输入修改项)
"""
