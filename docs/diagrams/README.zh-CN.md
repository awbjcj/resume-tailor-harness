# 架构与流程图

[English](README.md) · [中文架构说明](../architecture.zh-CN.md)

| 图示 | 大图 | 文档内嵌图 |
| --- | --- | --- |
| 系统上下文 | [HTML](system-context.zh-CN.html) | [SVG](system-context.zh-CN.svg) |
| 运行架构 | [HTML](system-architecture.zh-CN.html) | [SVG](system-architecture.zh-CN.svg) |
| 简历评审 | [HTML](agent-workflow.zh-CN.html) | [SVG](agent-workflow.zh-CN.svg) |
| 简历和申请流程 | [HTML](resume-lifecycle.zh-CN.html) | [SVG](resume-lifecycle.zh-CN.svg) |

运行架构中的阴影区域表示同一个 Python 进程。后台运行使用进程内线程，网页通过 SSE 接收进度。工作区数据与平台数据分别存储。系统上下文将邮箱和可选的 H-1B 研究归为外部数据来源。简历流程中的虚线指向控制台中的可选邮箱审核步骤。

修改布局或文字时，在仓库根目录运行 `python docs/diagrams/generate.py`，用 Diagram Design 检查图形几何与版面，再导出两个语言版本的 SVG。连接关系发生变化时，同时更新相应的 Mermaid 文件。源代码位置及导出命令见[英文图示说明](README.md#editing)。
