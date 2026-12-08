# Easy Skills Manager

当前版本：**2.2.0**。统一管理用户级 Agent Skills：本地、GitHub 或脚本安装到 `~/.easy-skills/registry/` 的实体子目录，再以直接 symlink 同步到各端。支持创建、审计、修复、列表、更新、同步、回退和只读对账；不修改 MCP，不管理项目级目录。

## 常用命令

```sh
python3 scripts/detect_agents.py --markdown
python3 scripts/install_skill.py /path/to/my-skill --agents all
python3 scripts/install_skill.py owner/repo --subdir packages/my-skill --agents qoder --apply
python3 scripts/install_skill.py generator --source-type script --script /path/to/script --apply
python3 scripts/manage_registry.py list --json
python3 scripts/manage_registry.py --json info my-skill
python3 scripts/manage_registry.py update my-skill --apply
python3 scripts/manage_registry.py sync my-skill --agents antigravity-t3 --apply
python3 scripts/manage_registry.py unsync my-skill --agents codex --apply
python3 scripts/manage_registry.py doctor my-skill --json
python3 scripts/manage_registry.py remove my-skill --apply
```

也可在 Agent 会话中调用 `$easy-skills-manager`，例如「列出公共仓库里的技能」「审计这个包」「把 my-skill 同步到 qoder」。创建、审计与结构修复见 [SKILL.md](SKILL.md)。原生命令默认只读或 dry-run，正式修改必须显式 `--apply`；远端/脚本预览不克隆、不执行、不创建暂存目录，不能确定的名称与校验标为待获取。脚本通过 `$SKILL_OUTPUT_DIR` 产出唯一包；本地来源要求包名等于目录名；GitHub 多包仓库使用相对 `--subdir`。

## 2.2.0 的同步范围

- `all` 为全部可用用户端点。AGY 优先新版 `~/.gemini/config/skills`，不可用才回退可用的两套旧目录；无论选择哪类全局目录，都再加已发现的 T3 AGY profile。`antigravity-global`、`antigravity`、`antigravity-cli`、`antigravity-t3@<完整 ID>` 可单选；`antigravity-t3` 为集合。同一物理目录不重复操作。主配置和 profile 下的 `plugins/migrated-settings/skills` 永远只读，引用包时拦截整次 remove。
- OpenCode 只写 `~/.config/opencode/skills`。`opencode` CLI 与配置父目录均存在时，`all` 和 `opencode` 都在正式同步时自动创建缺失的 skills/；不代写 Claude/共享目录。根据 `$SHELL` 检查 `~/.zshrc` 或 `~/.bashrc`：两个兼容开关任一为 `1`/大小写不敏感 `true` 时不再添加；尊重显式 `0`/`false`。未配置才原子追加 `export OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1` 的唯一标记块。报告实际路径，**请新开终端，并从新环境重启 OpenCode 应用后生效**。只认顶层无条件的字面导出，支持反斜杠续行。条件分支、循环或函数里的开关不视作已生效；与未知 shell、不可写文件或残缺标记一样，只告警并保留原文件，不阻断链接。
- Codex 使用 `${CODEX_HOME:-~/.codex}/skills`；Claude 不因兼容目录而报告 CLI 活跃；Qoder IDE/CLI 共用 `${QODER_CONFIG_DIR:-~/.qoder}/skills`，后续管理请保持相同覆盖。各端证据、项目级产品能力与刷新方式见[端点矩阵](references/agent-matrix.md)。
- 仅显式一个具体端点 + `--apply` 可以备份接管同名实体或外部链接；多选、集合、`all` 遇冲突按端跳过并告警。解除操作不跟随间接链接。首次铺设也不得在本地源树里创建端点目录或链接。`linked`、`unchanged` 都入账；单端失败按回滚后的磁盘状态记账，已确认缺失的链接出账，无法观测的旧记录保留。

## 事务、诊断与回退

实体包首装同卷 rename；已有目录使用同卷原子交换（macOS `renameatx_np`，Linux `renameat2`），不支持则失败保旧包。忽略 `.antigravitycli`、`.easy-coding`、Git 元数据和缓存；只保留有效包内相对链接，拒绝源目标重叠。即使不选择同步端点，registry 发布目录、包目标及实际暂存位置也不能落入只读迁移插件树。v1 账本兼容普通 alias 和 `synced_to: null`；只读不迁移，首次写回前在锁内备份原始字节至 `~/.easy-skills/manifest.v1.original.yaml`。所有写入口同锁读改写，提交失败撤销本次文件变更；进程强制中断可能停在实体与账本两个提交点之间。

`manage_registry.py doctor [NAME] [--json]` 只读输出差异。某个端点不可读取时，报告 `endpoint_unobservable`；registry 目录不可枚举时，报告 `registry_unobservable`，其余可读端点和账本照常巡检。`info` 在 `link_errors` 给出端点错误，并在 `readonly_references`、`readonly_uncertain` 分别列出该包的已知只读引用与无法判断的路径。可信本地来源计算忽略 mtime 的内容摘要；远端/脚本标为 `not_comparable`，不尝试获取。健康/仅提示返回 0，确定异常及部分操作失败返回 1，参数用法错误返回 2。JSON stdout 只含一个 JSON 值。写者持锁时，doctor 只报 `transaction_in_progress` 并暂缓对账；只有写者已退出而 `pending-transaction.json` 仍在，才报 `interrupted_transaction`。此时先停止新的写操作，用 doctor 对照日志中的交换/暂存路径、账本以及备份，人工确认恢复到一致状态后再移走日志。不要直接删除暂存目录或从未知账本字段恢复任意路径。

```sh
python3 scripts/sync_to_agents.py ~/.easy-skills/registry/my-skill --agents qoder --restore
python3 scripts/sync_to_agents.py ~/.easy-skills/registry/my-skill --agents qoder --restore --apply
```

默认备份根为 `~/.cache/easy-skills-manager/backups`，可用 `--backup-dir`（独立同步）或 `EASY_SKILLS_MANAGER_BACKUP_DIR` 覆盖，兼容 `CREATE_SKILL_ULTRA_BACKUP_DIR`。归档区分 registry/agent、物理目标和代次；端点恢复只取其最新匹配备份，并校验成员、身份和目标归属。外部链接备份保留原链接文本。兼容按旧路径哈希命名的 `pre-symlink-*`，无身份的 `pre-install-*` 需人工归属。恢复不修改 shell profile。

## 开发验证

以下命令在包根运行。`tests/run_isolated.sh` 在临时 HOME 下执行给定命令，仅暴露指定解释器、Ruby 和 Git；每个测试再独立隔离 HOME、覆盖目录、shell、备份和执行文件。GitHub 测试只克隆本地离线 Git fixture，不访问网络。macOS 示例中 Homebrew Python 无 PyYAML，`/usr/local/bin/python3` 有 PyYAML：

```sh
export EASY_TEST_PYTHON=/opt/homebrew/bin/python3
sh tests/run_isolated.sh 'python3 -B -c "import importlib.util,shutil; assert importlib.util.find_spec(\"yaml\") is None; assert shutil.which(\"ruby\")" && /usr/local/bin/python3 -B -c "import yaml; print(yaml.__version__)"'
sh tests/run_isolated.sh 'PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v'
sh tests/run_isolated.sh 'PYTHONDONTWRITEBYTECODE=1 /usr/local/bin/python3 -B -m unittest discover -s tests -v'
sh tests/run_isolated.sh 'python3 -B -m unittest discover -s tests -p "test_registry_transactions.py" -v'
sh tests/run_isolated.sh 'python3 -B -m unittest discover -s tests -p "test_agent_targets.py" -v'
sh tests/run_isolated.sh 'python3 -B -m unittest discover -s tests -p "test_opencode_profile.py" -v'
sh tests/run_isolated.sh 'python3 -B scripts/validate_skill_package.py . --json && /usr/local/bin/python3 -B scripts/validate_skill_package.py . --json'
```

两个后端均须输出 `OK`；包校验须为 `pass` 且 `warnings` / `failures` 为空。以上步骤不部署 manager、不写真实 Agent 配置或 shell profile。

## 版本沿革

版本号三位分别代表架构/流程重大变更、新功能或优化、缺陷修复。2.1.0 引入 Qoder 与配置目录覆盖，修复外部同步预览及空 YAML 集合；2.0.0 引入公共 registry、manifest 与链接同步；1.0.0 提供创建、审计、修复与复制式分发。
