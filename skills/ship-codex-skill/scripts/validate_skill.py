from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.dont_write_bytecode = True

from _skill_utils import parse_interface_metadata, parse_skill_frontmatter, read_utf8


ALLOWED_FRONTMATTER_KEYS = {
    "allowed-tools",
    "compatibility",
    "description",
    "license",
    "metadata",
    "name",
}
EXPECTED_TOP_LEVEL_DIRS = {"agents", "assets", "references", "scripts"}
EXTRANEOUS_ROOT_FILES = {
    "CHANGELOG.md",
    "INSTALLATION_GUIDE.md",
    "LICENSE",
    "LICENSE.md",
    "QUICK_REFERENCE.md",
    "README.md",
}


def run_validation(skill_path: Path) -> Dict[str, Any]:
    skill_path = skill_path.resolve()
    errors: List[str] = []
    warnings: List[str] = []
    details: Dict[str, Any] = {"skill_path": str(skill_path)}

    if not skill_path.is_dir():
        return {
            "valid": False,
            "errors": [f"目标不是目录：{skill_path}"],
            "warnings": [],
            "details": details,
        }

    skill_md = skill_path / "SKILL.md"
    if not skill_md.is_file():
        return {
            "valid": False,
            "errors": ["缺少 SKILL.md"],
            "warnings": [],
            "details": details,
        }

    try:
        frontmatter = parse_skill_frontmatter(skill_md)
    except (OSError, UnicodeError, ValueError) as exc:
        return {
            "valid": False,
            "errors": [str(exc)],
            "warnings": [],
            "details": details,
        }

    unexpected = sorted(set(frontmatter) - ALLOWED_FRONTMATTER_KEYS)
    if unexpected:
        errors.append(
            "frontmatter 包含当前校验器不支持的字段："
            + ", ".join(unexpected)
            + "。支持 name、description、license、compatibility、metadata、allowed-tools"
        )

    raw_name = frontmatter.get("name", "")
    raw_description = frontmatter.get("description", "")
    name = raw_name.strip() if isinstance(raw_name, str) else ""
    description = (
        raw_description.strip()
        if isinstance(raw_description, str)
        else ""
    )
    details["name"] = name
    details["description_length"] = len(description)

    if "name" in frontmatter and not isinstance(raw_name, str):
        errors.append("frontmatter name 必须是字符串")
    if not name:
        errors.append("frontmatter 缺少 name")
    else:
        if not re.fullmatch(r"[a-z0-9-]+", name):
            errors.append("name 只能包含小写字母、数字和连字符")
        if name.startswith("-") or name.endswith("-") or "--" in name:
            errors.append("name 不能以连字符开头/结尾，也不能包含连续连字符")
        if len(name) > 64:
            errors.append("name 超过 64 个字符")
        if skill_path.name != name:
            errors.append(
                f"Skill 文件夹名 {skill_path.name!r} 与 frontmatter name {name!r} 不一致"
            )

    if "description" in frontmatter and not isinstance(raw_description, str):
        errors.append("frontmatter description 必须是字符串")
    if not description:
        errors.append("frontmatter 缺少 description")
    else:
        if len(description) > 1024:
            errors.append("description 超过 1024 个字符")
        if "<" in description or ">" in description:
            errors.append("description 不能包含尖括号")
        if "TODO" in description.upper():
            errors.append("description 仍包含 TODO")

    for key in ("license", "compatibility", "allowed-tools"):
        if key not in frontmatter:
            continue
        value = frontmatter[key]
        if not isinstance(value, str) or not value.strip():
            errors.append(f"frontmatter {key} 必须是非空字符串")

    if "metadata" in frontmatter:
        metadata = frontmatter["metadata"]
        if not isinstance(metadata, dict):
            errors.append("frontmatter metadata 必须是键值映射")
        else:
            invalid_metadata = [
                str(key)
                for key, value in metadata.items()
                if (
                    not isinstance(key, str)
                    or not key.strip()
                    or not isinstance(value, str)
                    or not value.strip()
                )
            ]
            if invalid_metadata:
                errors.append(
                    "frontmatter metadata 的键和值必须是非空字符串："
                    + ", ".join(invalid_metadata)
                )
    details["optional_frontmatter_fields"] = sorted(
        set(frontmatter) - {"name", "description"}
    )

    content = read_utf8(skill_md)
    line_count = len(content.splitlines())
    details["skill_md_lines"] = line_count
    if "[TODO" in content or "TODO:" in content:
        errors.append("SKILL.md 仍包含脚手架 TODO")
    if line_count > 500:
        warnings.append(f"SKILL.md 共 {line_count} 行，建议控制在 500 行以内")

    openai_yaml = skill_path / "agents" / "openai.yaml"
    details["openai_yaml"] = "present" if openai_yaml.is_file() else "absent"
    if not openai_yaml.is_file():
        pass
    else:
        try:
            interface = parse_interface_metadata(openai_yaml)
        except (OSError, UnicodeError, ValueError) as exc:
            errors.append(str(exc))
        else:
            for key in ("display_name", "short_description", "default_prompt"):
                if key in interface and not interface[key].strip():
                    warnings.append(
                        f"agents/openai.yaml 的可选字段 interface.{key} 为空"
                    )
            short_description = interface.get("short_description", "")
            if short_description and not 25 <= len(short_description) <= 64:
                warnings.append(
                    "interface.short_description 建议保持在 25–64 个字符"
                )
            default_prompt = interface.get("default_prompt", "")
            if name and default_prompt and f"${name}" not in default_prompt:
                warnings.append(f"interface.default_prompt 建议明确包含 ${name}")

    root_files = {path.name for path in skill_path.iterdir() if path.is_file()}
    extra_docs = sorted(root_files & EXTRANEOUS_ROOT_FILES)
    if extra_docs:
        warnings.append(
            "这些仓库级文件通常不应放在 Skill 文件夹内："
            + ", ".join(extra_docs)
        )

    root_dirs = {path.name for path in skill_path.iterdir() if path.is_dir()}
    unknown_dirs = sorted(
        item
        for item in root_dirs
        if item not in EXPECTED_TOP_LEVEL_DIRS and not item.startswith(".")
    )
    if unknown_dirs:
        warnings.append("发现非标准顶层目录：" + ", ".join(unknown_dirs))

    symlinks = sorted(
        path.relative_to(skill_path).as_posix()
        for path in skill_path.rglob("*")
        if path.is_symlink()
    )
    if symlinks:
        errors.append("Skill 内不允许符号链接：" + ", ".join(symlinks))

    scripts_dir = skill_path / "scripts"
    if scripts_dir.is_dir():
        for script in sorted(scripts_dir.rglob("*.py")):
            if "__pycache__" in script.parts:
                continue
            try:
                compile(read_utf8(script), str(script), "exec")
            except (SyntaxError, UnicodeError) as exc:
                errors.append(f"Python 语法错误 {script.relative_to(skill_path)}：{exc}")

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "details": details,
    }


def print_human(result: Dict[str, Any]) -> None:
    status = "通过" if result["valid"] else "不通过"
    print(f"Skill 发布前结构校验：{status}")
    print(f"目标：{result['details']['skill_path']}")
    if result["errors"]:
        print("错误：")
        for item in result["errors"]:
            print(f"- {item}")
    if result["warnings"]:
        print("需要人工审核的警告：")
        for item in result["warnings"]:
            print(f"- {item}")
    if not result["errors"] and not result["warnings"]:
        print("未发现结构错误或警告。")


def main() -> int:
    parser = argparse.ArgumentParser(description="校验 Codex Skill 的发布准备结构")
    parser.add_argument("skill_path", type=Path)
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()

    result = run_validation(args.skill_path)
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_human(result)
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
