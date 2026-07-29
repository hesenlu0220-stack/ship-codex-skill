# {{SKILL_NAME}}

> 实验性独立 Skill，仅用于本地试用和仓库内工作流；这不是官方 Plugin 分发包。

{{DESCRIPTION}}

## 安装

请在本仓库根目录执行以下命令。命令会创建官方个人 Skill 父目录；如果目标已存在则停止，不覆盖、不合并。

Windows PowerShell：

```powershell
$source = (Resolve-Path -LiteralPath ".\skills\{{SKILL_NAME}}").Path
$targetRoot = Join-Path $HOME ".agents\skills"
$target = Join-Path $targetRoot "{{SKILL_NAME}}"
if (Test-Path -LiteralPath $target) {
  throw "目标已存在，拒绝覆盖：$target"
}
New-Item -ItemType Directory -Path $targetRoot -Force | Out-Null
Copy-Item -LiteralPath $source -Destination $target -Recurse
```

macOS 或 Linux：

```bash
set -eu
source="./skills/{{SKILL_NAME}}"
target_root="$HOME/.agents/skills"
target="$target_root/{{SKILL_NAME}}"
test -f "$source/SKILL.md"
test ! -e "$target" || { echo "目标已存在，拒绝覆盖：$target" >&2; exit 1; }
mkdir -p "$target_root"
cp -R "$source" "$target"
```

Codex 会自动发现新 Skill；如果没有出现，再重新启动 Codex。

## 仓库结构

```text
{{SKILL_NAME}}/
├── README.md
├── LICENSE
└── skills/
    └── {{SKILL_NAME}}/
        ├── SKILL.md
        └── agents/
            └── openai.yaml  # 可选
```

实际 Skill 可能另外包含 `scripts/`、`references/` 或 `assets/`。如果包含 Python 脚本，还需要可用的 Python 3。

## 校验边界

本发布包生成过程只检查有限的结构规则、敏感信息线索和可比较发布文件的 SHA-256。它不证明业务正确、代码安全、作者可信或已经适合生产使用。

文件清单会排除 VCS、缓存、虚拟环境、`node_modules` 和操作系统杂项；被跳过或需要人工审核的内容应在安装前单独检查。

## 分发说明

独立 Skill 适合本地创作、试验和仓库级工作流。如果要作为供他人安装的公共扩展分发，应改为包含 `.codex-plugin/plugin.json` 的 Plugin。

## 许可证

[MIT License](LICENSE)
