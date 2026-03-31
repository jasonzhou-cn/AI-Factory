# Architecture — AI Factory

## Overview
AI 自动化开发框架。Scrum 驱动，让 AI 独立完成软件开发，人在关键节点做决策。

## 技术栈
- **语言**: Python 3.11+
- **测试**: pytest
- **核心模块**: 纯 Python，无外部依赖（subprocess + json + pathlib）
- **CLI 工具**: 支持 OpenCode / Claude Code / Codex

## 目录结构
```
ai-factory/
├── orchestrator/          ← 核心引擎
│   ├── models.py          ← 数据模型 (Task, SprintState, etc.)
│   ├── sprint_runner.py   ← Sprint 状态机 + CLI
│   ├── memory.py          ← 文件驱动记忆系统
│   ├── reviewer.py        ← AI 需求审查
│   ├── trust.py           ← 四级信任度
│   ├── acceptance.py      ← 三层验收测试
│   ├── debugger.py        ← Bug 诊断 + 防打转
│   ├── monitor.py         ← 项目监控 + 趋势告警
│   ├── checkpoint.py      ← 断线恢复
│   ├── progress.py        ← 进度追踪 + 防偷懒
│   └── design.py          ← 设计任务处理
├── templates/             ← 记忆文件模板
├── hooks/                 ← 质量门禁配置
└── skills/                ← AI Agent 执行 Skill
```

## 设计决策
- 文件驱动记忆，不绑定特定 AI 工具
- Sprint 循环：Review → Plan → Execute → Test → Review → Retrospect
- 信任度动态升降，不是静态的
- 设计任务独立流程（选项驱动三步收敛）

## 测试策略
- 每个模块独立可测试（导入即验证）
- 集成测试：parse_backlog → review_tasks → 完整流程
- 测试命令: `python -m pytest tests/ -v`
