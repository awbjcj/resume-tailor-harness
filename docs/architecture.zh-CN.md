# Résumé Tailor Harness 架构

[English](../Project_Architecture_Blueprint.md) · [项目主页](../README.zh-CN.md)

## 运行时与数据存储

![网页与 SDK 通过 API 调度任务，命令行直接调用共享服务，平台和工作区分别保存数据](diagrams/system-architecture.zh-CN.svg)

[打开运行架构大图](diagrams/system-architecture.zh-CN.html)。

网页和 Python SDK 调用 FastAPI。网页通过 SSE 接收进度，SDK 可轮询同一个运行记录。后台任务由 API 进程内的线程池执行。独立命令行在本地进程中调用共享业务服务。托管模式按账号选定工作区。本地模式使用默认工作区。

| 数据 | 保存位置 |
| --- | --- |
| 职位、申请、文档尝试和事件 | 工作区 SQLite |
| 事实、来源、PDF、会话、恢复记录和运行日志 | 工作区文件 |
| 账号、额度、模型用量和 OpenAI 额度周期 | 平台 `system.db` |

## 简历写作与人工审核

![从档案事实与已验证技能，到起草、程序校验、模型评审与保存](diagrams/agent-workflow.zh-CN.svg)

[打开评审流程大图](diagrams/agent-workflow.zh-CN.html)。

定制流程先选取可以追溯到来源的事实，再使用已验证的技能起草。程序会检查来源、技能名称和数字证据，任何一项失败都会拦截。模型事实核验默认也会拦截，但可以改成建议项。评审与修订都有次数和费用限制。内部尝试保留历史，外部提交的草稿通过评审才保存。PDF 可按指定版本单独生成。

Career Lab 修订和其他长任务使用有大小限制的工作上下文。中断后，如果保存的恢复记录仍有效，用户可以确认继续；系统会再次检查原始内容、技能与模型设置。会话中建议的工作区操作会显示变更前后内容，由用户选择并批准后才执行。[恢复设计](adr/0014-bounded-context-and-explicit-draft-recovery.md)

## 模型、历史披露与部署

- 通用模型按设置直连或通过 Sub2API 调用。如果 Sub2API 返回该分组中没有账号支持所选模型，运行错误会提示模型选择问题。官方面试音频与可选的快速技能分类使用各自的直连 OpenAI 适配器。启用记账后，两者在平台数据库共用一个额度周期。[语音与额度配置](official-voice-interview.md)
- 可选 H-1B MCP 服务从磁盘读取劳工部披露快照。应用只展示口径已确认的财年累计统计，缺失数据与零件数分别处理。历史记录用于研究雇主，当期签证支持政策以招聘公告或雇主答复为准。[H-1B 集成设计](../src/resume_tailor_harness/h1b/CLAUDE.md)
- Docker 镜像同时打包网页资源与 API。本地可用 `make dev` 启动网页和 API，或用 `make full-stack` 加上 H-1B 服务。Railway 上简历应用和 H-1B 服务各自拥有单副本和独立存储卷。[Railway 部署](deploy-railway.md)

技术名词与实现约束见[英文架构蓝图](../Project_Architecture_Blueprint.md)。
