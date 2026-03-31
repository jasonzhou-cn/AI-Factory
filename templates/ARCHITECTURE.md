# Architecture

_项目架构文档。人维护，AI 读取。_

## 整体架构

```text
[描述你的项目整体架构]
```

## 模块划分

| 模块 | 职责 | 入口文件 |
|------|------|---------|
| module-a | xxx | src/a/main.py |
| module-b | xxx | src/b/main.py |

## 数据流

```text
输入 → 处理 → 输出
```

## 关键接口

```python
# 列出核心接口定义
class CoreAPI:
    def method_a(self, param: str) -> dict: ...
    def method_b(self, param: int) -> list: ...
```

## 技术栈

- 语言: Python 3.10+
- 框架: 
- 数据库: 
- 测试: pytest

## 约束

- [ ] 不得修改 xxx
- [ ] 所有公共 API 必须有类型标注
- [ ] 测试覆盖率 ≥ 80%
