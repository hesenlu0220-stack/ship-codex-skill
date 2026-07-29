# Ship Codex Skill 工作流

## 模式边界

### Check

只读检查确定性结构和敏感信息线索，不判断领域语义、代码安全或发布就绪：

- `SKILL.md`、`name`、`description`
- 可选 `license`、`compatibility`、`metadata`、`allowed-tools`
- 文件夹名与 Skill 名称
- 可选 `agents/openai.yaml` 中已经提供的界面字段
- 脚手架 TODO 和 Python 语法
- 仓库级文件是否误放进 Skill
- 密钥、私人路径、邮箱、云端资料链接和敏感文件名线索
- 无法作为 UTF-8 文本扫描的文件清单

使用 Python 3.10+ 并增加 `-B`。`check` 不修改目标 Skill，`-B` 同时禁止工具目录产生 Python 字节码缓存。

### Package

只创建本地发布目录：

```text
output/
├── .gitattributes
├── LICENSE
├── README.md
└── skills/
    └── <skill-name>/
```

不要初始化 Git，也不要创建远程仓库。

结构警告、扫描警告或未扫描文件默认阻断打包。只有用户看过并明确接受每一项时，才使用 `--allow-warnings`。

输出不能位于目标 Skill 内部或任何受保护的 Skills 根目录。参数、许可证署名、模板和源清单必须在创建目标目录前全部验证。打包先在目标同级临时目录完成，复制清单和 SHA-256 一致后才重命名；失败不得遗留目标目录。

逐项输出可比较文件路径和 SHA-256。比较排除 `.git`、`.hg`、`.svn`、缓存、虚拟环境、`node_modules`、`.DS_Store` 与 `Thumbs.db`。

### Verify Install

只读取公开 GitHub 仓库。下载目标必须位于隔离目录，不能位于任何 `.agents/skills`、`.codex/skills`、项目级或管理级 Skills 根目录。提供 `--source` 时，目标也不能位于源 Skill 内部。所有本地路径检查必须先于联网。目标已存在时停止。

下载保护包括压缩包、解压总量、单文件和文件数量限制，以及路径穿越、链接、特殊文件、Windows 保留名称、数据流名称、大小写冲突和文件/目录冲突检查。

## 人工检查点

以下事项不能由结构脚本证明：

- `description` 是否能正确触发且不会误触发
- 工作流是否符合领域真实要求
- 正向和负向提示词测试是否通过
- 输出是否虚构事实或错误使用来源
- 警告中的路径、邮箱和云端链接是否确实可以公开
- 许可证署名和版本号是否合适
- 是否允许任何外部发布或当前安装覆盖
- 仓库作者是否可信、下载代码是否安全
- 是否应从独立 Skill 升级为带清单的 Plugin

## 阶段门

1. 结构校验错误为零。
2. 严重敏感信息发现为零。
3. 用户审核所有警告和未扫描文件。
4. 打包副本与源 Skill 哈希一致。
5. 临时下载副本与发布源哈希一致。

任一阶段失败时停止，不自动进入下一阶段。

## 已知限制

- 结构校验基于有限规则，不是完整 YAML、业务语义或安全审计。
- 敏感信息扫描基于有限模式，可能漏报或误报。
- 文件清单与哈希比较会排除 VCS、缓存、虚拟环境、`node_modules` 和操作系统杂项。
- 临时下载验证不证明仓库可信，也不会启用 Skill。
- 本项目是实验性的独立 GitHub Skill；面向他人的正式可安装分发应使用 Plugin。

## v0.1.0-rc.3 随包回归测试

从 Skill 根目录运行：

```text
python -B scripts/tests/test_hardening.py
```

测试脚本可重复覆盖：

- 正向 `check`、原子 `package` 和清单输出。
- `license`、`compatibility`、`metadata`、`allowed-tools` 可选字段。
- 缺少 `SKILL.md`、警告阻断、参数错误和模板错误。
- 已有输出、受保护 Skills 根目录、`--dest` 位于 `--source` 内部。
- 失败后不遗留最终输出目录。
- 路径穿越、反斜杠、链接、特殊文件、大小限制、数量限制、Windows 保留名称、数据流名称、大小写冲突及文件/目录冲突。
