from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

from _skill_utils import (
    IGNORED_DIRS,
    IGNORED_FILES,
    copy_skill_tree,
    is_relative_to,
    manifest,
    parse_skill_frontmatter,
    protected_skills_destination,
    read_utf8,
    write_utf8_lf,
)
from scan_sensitive_data import scan_tree
from validate_skill import run_validation


SCRIPT_ROOT = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_ROOT.parent
ASSETS_DIR = SKILL_ROOT / "assets"


class ReviewRequiredError(ValueError):
    def __init__(self, issues: List[str]) -> None:
        super().__init__("存在需要人工审核的项目，默认拒绝打包")
        self.issues = issues


def render_template(path: Path, values: Dict[str, str]) -> str:
    content = read_utf8(path)
    for key, value in values.items():
        content = content.replace("{{" + key + "}}", value)
    unresolved = sorted(
        part.split("}}", 1)[0]
        for part in content.split("{{")[1:]
        if "}}" in part
    )
    if unresolved:
        raise ValueError("模板存在未替换字段：" + ", ".join(unresolved))
    return content


def collect_review_issues(
    validation: Dict[str, Any],
    scan: Dict[str, Any],
) -> List[str]:
    issues = [
        f"结构警告：{warning}"
        for warning in validation["warnings"]
    ]
    issues.extend(
        "扫描警告："
        f"{finding['rule']} | {finding['file']}:{finding['line']} | "
        f"{finding['sample']}"
        for finding in scan["findings"]
        if finding["severity"] == "warning"
    )
    issues.extend(
        f"未扫描文件：{item['file']} | {item['reason']}"
        for item in scan["skipped"]
    )
    return issues


def validate_package_parameters(
    skill_path: Path,
    output_dir: Path,
    holder: str,
    year: int,
) -> str:
    if not skill_path.is_dir():
        raise ValueError(f"目标 Skill 不是目录：{skill_path}")
    if output_dir.exists():
        raise FileExistsError(f"输出目录已存在，拒绝覆盖：{output_dir}")
    if is_relative_to(output_dir, skill_path):
        raise ValueError("输出目录不能位于目标 Skill 内部")
    protected_root = protected_skills_destination(output_dir)
    if protected_root:
        raise ValueError(
            "输出目录不能位于受保护的 Skills 根目录内："
            f"{protected_root}"
        )

    normalized_holder = holder.strip()
    if not normalized_holder:
        raise ValueError("许可证署名不能为空")
    if len(normalized_holder) > 200:
        raise ValueError("许可证署名不能超过 200 个字符")
    if any(ord(character) < 32 for character in normalized_holder):
        raise ValueError("许可证署名不能包含换行或控制字符")
    if not 1000 <= year <= 9999:
        raise ValueError("许可证年份必须是四位数")
    return normalized_holder


def package_repository(
    skill_path: Path,
    output_dir: Path,
    holder: str,
    year: int,
    allow_warnings: bool = False,
) -> Dict[str, Any]:
    skill_path = skill_path.resolve()
    output_dir = output_dir.resolve()
    normalized_holder = validate_package_parameters(
        skill_path,
        output_dir,
        holder,
        year,
    )

    validation = run_validation(skill_path)
    if not validation["valid"]:
        raise ValueError("目标 Skill 结构校验失败：" + "；".join(validation["errors"]))

    scan = scan_tree(skill_path)
    if scan["critical_count"]:
        raise ValueError("敏感信息扫描发现严重问题，停止打包")
    review_issues = collect_review_issues(validation, scan)
    if review_issues and not allow_warnings:
        raise ReviewRequiredError(review_issues)

    frontmatter = parse_skill_frontmatter(skill_path / "SKILL.md")
    skill_name = frontmatter["name"]
    description = frontmatter["description"]
    custom_readme = skill_path / "assets" / "README.release.template.md"
    readme_template = (
        custom_readme
        if custom_readme.is_file()
        else ASSETS_DIR / "README.template.md"
    )

    values = {
        "DESCRIPTION": description,
        "HOLDER": normalized_holder,
        "SKILL_NAME": skill_name,
        "YEAR": str(year),
    }

    rendered_readme = render_template(readme_template, values)
    rendered_license = render_template(
        ASSETS_DIR / "LICENSE.MIT.template",
        values,
    )
    rendered_gitattributes = read_utf8(
        ASSETS_DIR / "gitattributes.template"
    )
    source_manifest = manifest(skill_path)

    output_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=f".{output_dir.name}.staging-",
        dir=output_dir.parent,
    ) as temp_dir:
        staged_output = Path(temp_dir) / output_dir.name
        staged_skill = staged_output / "skills" / skill_name
        staged_skill.parent.mkdir(parents=True)
        copy_skill_tree(skill_path, staged_skill)
        write_utf8_lf(staged_output / "README.md", rendered_readme)
        write_utf8_lf(staged_output / "LICENSE", rendered_license)
        write_utf8_lf(
            staged_output / ".gitattributes",
            rendered_gitattributes,
        )

        destination_manifest = manifest(staged_skill)
        if source_manifest != destination_manifest:
            raise RuntimeError("复制前后的 Skill 文件清单或 SHA-256 不一致")
        if output_dir.exists():
            raise FileExistsError(f"输出目录已存在，拒绝覆盖：{output_dir}")
        staged_output.rename(output_dir)

    destination_skill = output_dir / "skills" / skill_name
    manifest_rows = [
        {"path": path, "sha256": digest}
        for path, digest in source_manifest.items()
    ]

    return {
        "output_dir": str(output_dir),
        "packaged_skill": str(destination_skill),
        "skill_name": skill_name,
        "skill_file_count": len(source_manifest),
        "manifest": manifest_rows,
        "hashes_match": True,
        "comparison_scope": {
            "ignored_directories": sorted(IGNORED_DIRS),
            "ignored_files": sorted(IGNORED_FILES),
        },
        "validation_warnings": validation["warnings"],
        "scan_warnings": [
            finding
            for finding in scan["findings"]
            if finding["severity"] == "warning"
        ],
        "scan_skipped": scan["skipped"],
        "review_issues": review_issues,
        "warnings_accepted": bool(review_issues and allow_warnings),
        "remote_writes": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="创建本地 GitHub Skill 发布包")
    parser.add_argument("skill_path", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--holder", required=True)
    parser.add_argument("--year", type=int, default=dt.date.today().year)
    parser.add_argument(
        "--allow-warnings",
        action="store_true",
        help="仅在用户已明确审核全部警告和未扫描文件后使用",
    )
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()

    try:
        result = package_repository(
            args.skill_path,
            args.output_dir,
            args.holder,
            args.year,
            args.allow_warnings,
        )
    except ReviewRequiredError as exc:
        print(f"打包停止：{exc}", file=sys.stderr)
        for issue in exc.issues:
            print(f"- {issue}", file=sys.stderr)
        print(
            "请先审核以上项目；只有用户明确接受后才可使用 --allow-warnings。",
            file=sys.stderr,
        )
        return 2
    except Exception as exc:
        print(f"打包失败：{exc}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("本地 GitHub 发布包：完成")
        print(f"输出目录：{result['output_dir']}")
        print(f"可比较 Skill 文件：{result['skill_file_count']}")
        print("可比较文件清单与 SHA-256：")
        for item in result["manifest"]:
            print(f"- {item['path']}  {item['sha256']}")
        print(
            "比较排除目录："
            + ", ".join(result["comparison_scope"]["ignored_directories"])
        )
        print(
            "比较排除文件："
            + ", ".join(result["comparison_scope"]["ignored_files"])
        )
        print("复制前后清单与 SHA-256：一致")
        if result["review_issues"]:
            print("已由用户明确接受的人工审核项：")
            for issue in result["review_issues"]:
                print(f"- {issue}")
        else:
            print("人工审核项：0")
        print("远程写入：未执行")
    return 0


if __name__ == "__main__":
    sys.exit(main())
