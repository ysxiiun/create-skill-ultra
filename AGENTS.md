# AGENTS.md

`easy-skills-manager` 2.2.0 的主入口是 `SKILL.md`。保留原生创建、审计和结构修复工作流；用户级端点差异见 `references/agent-matrix.md`。

- 只读命令和 dry-run 不创建锁、配置、备份、暂存或链接；写操作必须显式 `--apply`。不部署 MCP、不扫描项目父目录。
- 实体包只放在公共 registry 的直接子目录；外部来源先预检，发布、端点变更与账本提交共用稳定锁。真实目录更新不能降级为先删后拷。
- `all`、多选、集合跳过同名冲突；仅显式单个具体端点可备份接管。只读迁移引用阻断删除，未知账本路径不授予解除权限。
- OpenCode 是原生 skills 目录缺失时可自动初始化的端点。正向同步成功提交后可追加 shell profile；detect、doctor、unsync、remove、restore 均不写 profile。

验证在临时 HOME 中执行，不调用真实 Agent。macOS 双解释器命令见 README 的「开发验证」；新增 Python 脚本须可执行。两套测试均需 OK，包校验须 `pass` 且无警告和错误。
