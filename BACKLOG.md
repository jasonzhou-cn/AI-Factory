# Backlog

## T01: 核心模块单元测试 [code]

框架目前没有 tests/ 目录，需要补充核心模块测试。

- [ ] 新建 tests/test_models.py，测试 Task/SprintState 的基本操作
- [ ] 新建 tests/test_trust.py，测试信任度升降逻辑
- [ ] 新建 tests/test_checkpoint.py，测试保存/加载/恢复/清除
- [ ] 新建 tests/test_debugger.py，测试同质性检测算法
- [ ] 所有测试通过 pytest

## T02: __init__.py 导出清理 [code]

当前 __init__.py 导出列表和实际模块不完全一致，存在不一致会导致导入报错。

- [ ] 检查每个模块的公共类/函数是否都在 __init__.py 中导出
- [ ] 删除 __init__.py 中不存在的导出
- [ ] 运行 `python -c "from orchestrator import *"` 不报错

## T03: CLI 参数增强 [code]

当前 CLI 只支持 --project/--tasks/--agent/--test-cmd/--sprint，缺少实用功能。

- [ ] 添加 --resume 参数：从上次 checkpoint 继续
- [ ] 添加 --trust-level 参数：覆盖初始信任度 (1-4)
- [ ] 添加 --dry-run 参数：只做审查不做执行
- [ ] 测试新增参数的解析

## T04: 框架介绍页面 [design]

需要一个简单的介绍页面展示框架。

- [ ] 设计参考已确认（5 个方案选 1）
- [ ] 设计约束已确认
- [ ] HTML 原型已生成并确认
