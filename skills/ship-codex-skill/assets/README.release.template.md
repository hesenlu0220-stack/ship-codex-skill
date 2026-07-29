# ship-codex-skill

> **v0.1.0-rc.3 实验候选版**：独立 GitHub Skill，仅用于本地试用和发布流程练习；这不是 OpenAI 官方 Plugin，也不是完整安全审计工具。

对已经创建或基本完成的 Codex Skill 做只读结构校验、敏感信息线索扫描、本地 GitHub 目录打包，或从公开 GitHub 仓库下载到隔离目录验证。

## 要求

- Codex
- Python 3.10+
- `verify-install` 需要访问公开 GitHub 仓库

## 安装

请在本仓库根目录执行。命令会创建官方个人 Skill 父目录；如果目标已存在则停止，不覆盖、不合并。

Windows PowerShell：

```powershell
$source = (Resolve-Path -LiteralPath ".\skills\ship-codex-skill").Path
$targetRoot = Join-Path $HOME ".agents\skills"
$target = Join-Path $targetRoot "ship-codex-skill"
if (Test-Path -LiteralPath $target) {
  throw "目标已存在，拒绝覆盖：$target"
}
New-Item -ItemType Directory -Path $targetRoot -Force | Out-Null
Copy-Item -LiteralPath $source -Destination $target -Recurse
```

macOS 或 Linux：

```bash
set -eu
source="./skills/ship-codex-skill"
target_root="$HOME/.agents/skills"
target="$target_root/ship-codex-skill"
test -f "$source/SKILL.md"
test ! -e "$target" || { echo "目标已存在，拒绝覆盖：$target" >&2; exit 1; }
mkdir -p "$target_root"
cp -R "$source" "$target"
```

Codex 会自动发现新 Skill；如果没有出现，再重新启动 Codex。

## 三种模式

| 模式 | 用途与输入 | 输出 | 网络与本地写入 |
|---|---|---|---|
| `check` | 输入目标 Skill 路径；检查结构规则和敏感信息线索 | 错误、警告、未扫描文件 | 无网络；不修改目标 Skill；用 `python -B` 禁止工具生成字节码缓存 |
| `package` | 输入目标路径、全新输出目录、许可证署名 | 本地 GitHub 目录、逐文件清单和 SHA-256 | 无网络；成功时只创建输出目录 |
| `verify-install` | 输入公开 `owner/repo`、仓库内路径、分支或标签、全新隔离目录 | 下载副本、结构结果、逐文件 SHA-256 及可选源比较 | 只读联网；成功时只写隔离目录 |

没有明确要求打包或联网验证时，默认只运行只读 `check`。打包和联网验证必须分别明确提出。

## 使用示例

只读检查：

```text
请使用 $ship-codex-skill 只读检查 C:\path\to\my-skill，不要打包或联网。
```

本地打包：

```text
请使用 $ship-codex-skill 把 C:\path\to\my-skill 打包到一个全新目录。
许可证持有人是 Example，年份是 2026。不要初始化 Git 或上传。
```

隔离验证：

```text
请使用 $ship-codex-skill 从公开仓库 owner/repo 的 main 分支下载
skills/my-skill 到全新临时目录验证，不要写入任何 Skills 安装目录。
```

## 安全边界与已知限制

- `check` 只执行有限结构规则和敏感信息线索扫描，不证明业务正确、代码安全或发布就绪。
- `check` 接受常见可选 frontmatter：`license`、`compatibility`、`metadata` 和 `allowed-tools`；其他字段或不受支持的 YAML 结构会明确报错。
- 扫描可能误报或漏报；警告与未扫描文件默认阻断 `package`，只有用户明确审核后才可继续。
- `package` 先完成参数与模板校验，再在同级临时目录构建；只有文件清单与 SHA-256 一致才生成最终目录，失败时不会遗留最终输出目录。
- `package` 和源比较排除 `.git`、`.hg`、`.svn`、`.mypy_cache`、`.pytest_cache`、`.ruff_cache`、`.venv`、`__pycache__`、`node_modules`、`.DS_Store` 和 `Thumbs.db`。
- `package` 不能写入 `.agents/skills`、`.codex/skills` 或其他受保护的 Skills 根目录。
- `verify-install` 只证明公开仓库副本在限制内下载、通过结构规则，并在可选情况下与本地源的可比较文件一致；不证明代码安全、仓库可信或 Skill 已启用。
- `verify-install` 在联网前拒绝受保护目录、已有目标，以及位于 `--source` 内部的输出目标。
- 下载保护有固定的压缩包大小、解压总量、单文件和文件数量限制；超过限制的合法大 Skill 也会被拒绝。
- 不创建或覆盖当前安装，不初始化 Git，不创建、上传、推送或发布远程仓库。
- 独立 Skill 适合本地创作和试验；面向他人的正式可安装分发应改为包含 `.codex-plugin/plugin.json` 的 Plugin。

## v0.1.0-rc.3 随包回归测试

从 Skill 目录运行：

```text
python -B scripts/tests/test_hardening.py
```

测试覆盖正向检查和打包、可选 frontmatter、受保护路径、源目录嵌套、警告阻断、失败清理、逐文件清单，以及路径穿越、反斜杠、符号链接、特殊文件、Windows 保留名称、数据流名称、大小写冲突、文件/目录冲突和压缩包资源限制。

## 仓库结构

```text
ship-codex-skill/
├── README.md
├── LICENSE
└── skills/
    └── ship-codex-skill/
        ├── SKILL.md
        ├── agents/
        │   └── openai.yaml
        ├── scripts/
        ├── references/
        └── assets/
```

## 许可证

[MIT License](LICENSE)
