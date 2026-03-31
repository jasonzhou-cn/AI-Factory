# Architecture — AI Factory

## Overview
AI 自动化开发框架。Scrum 驱动，让 AI 独立完成软件开发，人在关键节点做决策。

## 技术栈
- 语言: Python 3.11+
- 测试: pytest
- 核心模块: 纯 Python，无外部依赖
- CLI 工具: 支持 OpenCode / Claude Code / Codex

## 目录结构
```
orchestrator/
├── models.py          ← 数据模型
├── sprint_runner.py   ← Sprint 状态机
├── memory.py          ← 文件驱动记忆
├── reviewer.py        ← AI 需求审查
├── trust.py           ← 四级信任度
├── acceptance.py      ← 三层验收
├── debugger.py        ← Bug 诊断 + 防打转
├── monitor.py         ← 项目监控
├── checkpoint.py      ← 断线恢复
├── progress.py        ← 进度追踪
└── design.py          ← 设计任务
```

## 测试策略
- 每个模块独立可测试
- 测试命令: `python -m pytest tests/ -v`
