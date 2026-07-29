---
name: ship-codex-skill
description: 对已经创建或基本完成的 Codex Skill 做只读结构校验、敏感信息线索扫描、本地 GitHub 目录打包，或从公开 GitHub 仓库下载到隔离目录验证。适用于本地试验独立 Skill 的发布准备；不适用于定义新 Skill 的业务能力、证明业务或代码安全、覆盖已安装版本、创建可安装 Plugin，或创建、上传、推送和发布任何远程仓库。
---

# 加固 Codex Skill 发布准备

## 定位

把低自由度的结构检查、线索扫描、文件复制和哈希比较机械化。把领域正确性、安全结论、警告接受、当前安装覆盖和所有远程写入保留为人工检查点。

这是实验性的独立 GitHub Skill，用于本地创作和试用，不是带 `.codex-plugin/plugin.json` 的官方 Plugin 分发包。

## 安全边界

- 只读取目标 Skill；不要修改它。
- 默认拒绝覆盖、合并或删除已有目录。
- 不要把临时验证目录放在任何 `.agents/skills`、`.codex/skills` 或其他受支持的 Skills 根目录内。
- 不要初始化 Git、创建远程仓库、上传、推送、打标签或发布 Release。
- 不要把结构规则或敏感信息线索扫描通过描述成业务正确、代码安全或已经适合发布。
- 外部下载前说明仓库、分支、Skill 路径和本地隔离目录，并按环境要求取得网络权限。
- 始终从本 Skill 所在目录解析 `scripts/`、`references/` 和 `assets/`。

## 模式选择

如果用户没有明确要求打包或联网验证，只运行只读 `check`。不要默认组合三个模式。

| 模式 | 必要输入 | 本地写入 | 网络 |
|---|---|---|---|
| `check` | 目标 Skill 路径 | 不修改目标 Skill；用 `python -B` 禁止工具生成字节码缓存 | 无 |
| `package` | 目标路径、全新输出目录、许可证署名 | 只创建输出目录 | 无 |
| `verify-install` | `owner/repo`、仓库内路径、分支或标签、全新隔离目录 | 只创建隔离副本 | 只读下载 |

只有用户明确要求 `package` 时才执行 `check + package`。只有用户明确要求从公开 GitHub 仓库验证时才执行 `verify-install`。

## Check

使用 Python 3.10+ 和相对于本 Skill 根目录的脚本。始终增加 `-B`，避免校验过程生成 `__pycache__`：

```text
python -B scripts/validate_skill.py <skill-path>
python -B scripts/scan_sensitive_data.py <skill-path> --strict
```

`validate_skill.py` 只检查可确定的结构规则。它接受 Agent Skills 常见的可选 frontmatter：`license`、`compatibility`、`metadata` 和 `allowed-tools`；其他字段或不受支持的 YAML 结构会给出明确错误。`agents/openai.yaml` 是可选文件；存在时才检查其中已提供的界面字段。

`scan_sensitive_data.py` 只扫描已知密钥模式、私人路径、邮箱、云端链接和敏感文件名线索。完整列出警告与未扫描文件。存在严重发现、警告或未扫描文件时，不要笼统报告“通过”。

校验范围和人工检查点见 [references/workflow.md](references/workflow.md)。

## Package

先完成 `check`，再运行：

```text
python -B scripts/package_repository.py <skill-path> <output-dir> \
  --holder "<license-holder>"
```

脚本在 `<output-dir>/skills/<skill-name>` 中复制可比较发布文件，并从 `assets/` 生成仓库根目录的 `README.md`、`LICENSE` 和 `.gitattributes`。

输出目录不能位于目标 Skill 内部，也不能位于 `.agents/skills`、`.codex/skills` 或其他受保护的 Skills 根目录。模板渲染、参数校验和源清单计算必须先完成；再在输出目录的同级临时目录构建并校验，最后重命名为目标目录。失败时不得遗留目标输出目录。

默认阻断所有结构警告、扫描警告和未扫描文件，并完整打印原因。只有用户已经看到并明确接受每一项时，才增加：

```text
--allow-warnings
```

比较范围排除 VCS、缓存、虚拟环境、`node_modules` 和操作系统杂项；不要声称比较了这些被排除内容。输出目录已存在时停止。完成后逐项报告可比较文件清单及 SHA-256、比较排除范围、复制一致性和所有已接受警告。不要自动初始化 Git。

## Verify Install

仅支持公开 GitHub 仓库。运行：

```text
python -B scripts/verify_temp_install.py \
  --repo <owner/repo> \
  --path <path/to/skill> \
  --ref <branch-or-tag> \
  --dest <temporary-parent-dir> \
  --source <optional-local-skill-path>
```

脚本把副本放到 `<temporary-parent-dir>/<skill-name>`，并保护官方 `.agents/skills`、兼容 `.codex/skills`、项目级 Skills 根目录和管理级 Skills 根目录。

如果提供 `--source`，临时安装目标不能位于 `--source` 内部。所有路径检查必须在联网前完成。

下载和解压必须限制压缩包大小、解压总大小、单文件大小和文件数量，并拒绝路径穿越、符号链接、特殊文件、Windows 保留名称、NTFS 数据流名称、大小写冲突、文件/目录冲突及异常压缩比。

如果提供 `--source`，只比较可比较发布文件的清单和 SHA-256；比较会排除与 `package` 相同的缓存、VCS 和依赖目录。完成时逐项输出可比较文件及 SHA-256。结构警告默认停止，只有用户明确审核后才可使用 `--allow-warnings`。

## 回归测试

修改脚本或发布说明后，从本 Skill 根目录运行：

```text
python -B scripts/tests/test_hardening.py
```

测试必须覆盖正向流程、frontmatter 可选字段、受保护路径、源目录嵌套、警告阻断、失败清理、清单输出和恶意压缩包。只有测试全部通过后才重新打包。

验证结果只表示副本可在限制内下载、通过结构规则，并在可选情况下与本地源的可比较文件一致。不要把它描述成代码安全、来源可信、业务正确或已经启用。

## 完成报告

按以下顺序报告：

1. 执行的模式。
2. 目标、输出路径以及比较范围。
3. 通过项。
4. 错误、警告和未扫描文件。
5. 是否修改源 Skill。
6. 是否接触任何受保护的 Skills 根目录。
7. 是否发生网络读取。
8. 明确说明未执行任何远程写入。

任一阶段失败时停止并保留错误证据。不要为了完成流程而绕过检查。
