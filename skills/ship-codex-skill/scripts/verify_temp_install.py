from __future__ import annotations

import argparse
import json
import re
import stat
import sys
import tempfile
import unicodedata
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

from _skill_utils import (
    IGNORED_DIRS,
    IGNORED_FILES,
    copy_skill_tree,
    is_relative_to,
    manifest,
    protected_skills_destination,
)
from validate_skill import run_validation


MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_EXTRACTED_BYTES = 100 * 1024 * 1024
MAX_SINGLE_FILE_BYTES = 20 * 1024 * 1024
MAX_EXTRACTED_FILES = 1000
MAX_COMPRESSION_RATIO = 1000
REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
WINDOWS_RESERVED_NAMES = {
    "AUX",
    "CON",
    "NUL",
    "PRN",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def validate_repo_path(value: str) -> PurePosixPath:
    if (
        not value
        or "\\" in value
        or ":" in value
        or any(ord(character) < 32 for character in value)
    ):
        raise ValueError("仓库内 Skill 路径包含不安全字符")
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
        or not path.parts
    ):
        raise ValueError("仓库内 Skill 路径不安全")
    return path


def download_archive(repo: str, ref: str, destination: Path) -> str:
    if not REPO_PATTERN.fullmatch(repo):
        raise ValueError("--repo 必须使用 owner/repo 格式")
    if not ref or any(token in ref for token in ("..", "\\", "\r", "\n")):
        raise ValueError("--ref 包含不安全字符")

    owner, name = repo.split("/", 1)
    encoded_ref = urllib.parse.quote(ref, safe="")
    url = f"https://codeload.github.com/{owner}/{name}/zip/{encoded_ref}"
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "ship-codex-skill/0.1.0-rc.3"},
    )
    total = 0
    with urllib.request.urlopen(request, timeout=30) as response:
        content_length = response.headers.get("Content-Length")
        if content_length and int(content_length) > MAX_ARCHIVE_BYTES:
            raise ValueError("GitHub 压缩包超过 100 MiB 限制")
        with destination.open("wb") as handle:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_ARCHIVE_BYTES:
                    raise ValueError("GitHub 压缩包超过 100 MiB 限制")
                handle.write(chunk)
    return url


def normalized_archive_path(path: PurePosixPath) -> str:
    return "/".join(
        unicodedata.normalize("NFC", part).casefold()
        for part in path.parts
    )


def validate_archive_component(component: str) -> None:
    if (
        component in {"", ".", ".."}
        or component.endswith((" ", "."))
        or ":" in component
        or any(ord(character) < 32 for character in component)
    ):
        raise ValueError(f"压缩包包含 Windows 不安全名称：{component!r}")

    device_name = component.split(".", 1)[0].upper()
    if device_name in WINDOWS_RESERVED_NAMES:
        raise ValueError(f"压缩包包含 Windows 保留名称：{component!r}")


def select_skill_entries(
    bundle: zipfile.ZipFile,
    repo_skill_path: PurePosixPath,
) -> Tuple[List[Tuple[zipfile.ZipInfo, PurePosixPath]], int]:
    selected: List[Tuple[zipfile.ZipInfo, PurePosixPath]] = []
    normalized_files: List[str] = []
    total_bytes = 0

    for info in bundle.infolist():
        raw_name = info.orig_filename
        if (
            "\\" in raw_name
            or "//" in raw_name
            or "\x00" in raw_name
            or any(ord(character) < 32 for character in raw_name)
        ):
            raise ValueError("压缩包包含不安全的成员名称")

        member = PurePosixPath(raw_name)
        if member.is_absolute() or ".." in member.parts:
            raise ValueError("压缩包包含绝对路径或路径穿越条目")
        if len(member.parts) < 2:
            continue

        relative = PurePosixPath(*member.parts[1:])
        try:
            skill_relative = relative.relative_to(repo_skill_path)
        except ValueError:
            continue
        if not skill_relative.parts or info.is_dir():
            continue

        for component in skill_relative.parts:
            validate_archive_component(component)

        unix_mode = info.external_attr >> 16
        file_type = stat.S_IFMT(unix_mode)
        if stat.S_ISLNK(unix_mode):
            raise ValueError(f"压缩包包含不允许的符号链接：{relative}")
        if file_type and not stat.S_ISREG(unix_mode):
            raise ValueError(f"压缩包包含不允许的特殊文件：{relative}")
        if info.flag_bits & 0x1:
            raise ValueError(f"压缩包包含加密文件：{relative}")
        if info.file_size > MAX_SINGLE_FILE_BYTES:
            raise ValueError(
                f"单个文件超过 {MAX_SINGLE_FILE_BYTES} 字节限制：{relative}"
            )
        if (
            info.file_size > 1024 * 1024
            and info.compress_size > 0
            and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO
        ):
            raise ValueError(f"压缩比异常，疑似压缩炸弹：{relative}")

        normalized = normalized_archive_path(skill_relative)
        for existing in normalized_files:
            if (
                normalized == existing
                or normalized.startswith(existing + "/")
                or existing.startswith(normalized + "/")
            ):
                raise ValueError(
                    "压缩包包含重复、大小写冲突或文件/目录冲突："
                    f"{skill_relative.as_posix()}"
                )
        normalized_files.append(normalized)

        total_bytes += info.file_size
        if total_bytes > MAX_EXTRACTED_BYTES:
            raise ValueError(
                f"解压后总大小超过 {MAX_EXTRACTED_BYTES} 字节限制"
            )
        if len(selected) + 1 > MAX_EXTRACTED_FILES:
            raise ValueError(
                f"文件数量超过 {MAX_EXTRACTED_FILES} 个限制"
            )
        selected.append((info, skill_relative))

    if not selected:
        raise ValueError("仓库中没有找到指定 Skill 路径")
    return selected, total_bytes


def extract_skill(
    archive: Path,
    repo_skill_path: PurePosixPath,
    staging_skill: Path,
) -> Dict[str, int]:
    extracted_bytes = 0
    with zipfile.ZipFile(archive) as bundle:
        selected, declared_bytes = select_skill_entries(
            bundle,
            repo_skill_path,
        )
        for info, skill_relative in selected:
            destination = staging_skill.joinpath(*skill_relative.parts)
            if not is_relative_to(destination, staging_skill):
                raise ValueError("压缩包包含路径穿越条目")
            destination.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as source, destination.open("wb") as target:
                file_bytes = 0
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    file_bytes += len(chunk)
                    extracted_bytes += len(chunk)
                    if file_bytes > MAX_SINGLE_FILE_BYTES:
                        raise ValueError(
                            f"解压时单个文件超过限制：{skill_relative}"
                        )
                    if extracted_bytes > MAX_EXTRACTED_BYTES:
                        raise ValueError("解压时总大小超过限制")
                    target.write(chunk)
            if file_bytes != info.file_size:
                raise ValueError(
                    f"压缩包声明大小与实际内容不一致：{skill_relative}"
                )

    if extracted_bytes != declared_bytes:
        raise ValueError("压缩包声明总大小与实际解压大小不一致")
    return {
        "file_count": len(selected),
        "total_bytes": extracted_bytes,
    }


def compare_manifests(
    source: Path,
    installed: Path,
) -> Dict[str, Any]:
    source_manifest = manifest(source)
    installed_manifest = manifest(installed)
    source_files = set(source_manifest)
    installed_files = set(installed_manifest)
    missing = sorted(source_files - installed_files)
    extra = sorted(installed_files - source_files)
    changed = sorted(
        path
        for path in source_files & installed_files
        if source_manifest[path] != installed_manifest[path]
    )
    return {
        "matches": not missing and not extra and not changed,
        "missing": missing,
        "extra": extra,
        "changed": changed,
        "file_count": len(installed_manifest),
        "comparison_scope": {
            "ignored_directories": sorted(IGNORED_DIRS),
            "ignored_files": sorted(IGNORED_FILES),
        },
        "manifest": [
            {"path": path, "sha256": digest}
            for path, digest in installed_manifest.items()
        ],
    }


def verify_install(
    repo: str,
    repo_path_value: str,
    ref: str,
    dest_parent: Path,
    source: Optional[Path],
    allow_warnings: bool = False,
) -> Dict[str, Any]:
    repo_skill_path = validate_repo_path(repo_path_value)
    skill_name = repo_skill_path.name
    if not re.fullmatch(r"[a-z0-9-]+", skill_name):
        raise ValueError("Skill 路径的最后一段必须是合法 Skill 名称")

    dest_parent = dest_parent.resolve()
    final_skill = dest_parent / skill_name
    source_path = source.resolve() if source else None
    if source_path and not source_path.is_dir():
        raise ValueError(f"--source 不是目录：{source_path}")
    if source_path and is_relative_to(final_skill, source_path):
        raise ValueError(
            "--dest 不能使临时安装目标位于 --source 内部："
            f"{final_skill}"
        )

    protected_root = protected_skills_destination(final_skill)
    if protected_root:
        raise ValueError(
            "临时安装目录不能位于受保护的 Skills 根目录内："
            f"{protected_root}"
        )
    if final_skill.exists():
        raise FileExistsError(f"临时安装目标已存在，拒绝覆盖：{final_skill}")

    with tempfile.TemporaryDirectory(prefix="ship-codex-skill-") as temp_dir:
        temp_root = Path(temp_dir)
        archive = temp_root / "repository.zip"
        staging_skill = temp_root / skill_name
        url = download_archive(repo, ref, archive)
        extraction = extract_skill(archive, repo_skill_path, staging_skill)

        validation = run_validation(staging_skill)
        if not validation["valid"]:
            raise ValueError(
                "下载的 Skill 结构校验失败：" + "；".join(validation["errors"])
            )
        if validation["warnings"] and not allow_warnings:
            raise ValueError(
                "下载的 Skill 存在结构警告，默认停止："
                + "；".join(validation["warnings"])
                + "。用户明确审核后才可使用 --allow-warnings"
            )

        comparison = (
            compare_manifests(source_path, staging_skill)
            if source_path
            else {
                "matches": None,
                "missing": [],
                "extra": [],
                "changed": [],
                "file_count": len(manifest(staging_skill)),
                "comparison_scope": {
                    "ignored_directories": sorted(IGNORED_DIRS),
                    "ignored_files": sorted(IGNORED_FILES),
                },
                "manifest": [
                    {"path": path, "sha256": digest}
                    for path, digest in manifest(staging_skill).items()
                ],
            }
        )
        if source_path and not comparison["matches"]:
            raise ValueError(
                "下载版本与本地源 Skill 不一致："
                f"缺失 {len(comparison['missing'])}，"
                f"多余 {len(comparison['extra'])}，"
                f"内容变化 {len(comparison['changed'])}"
            )

        dest_parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix=f".{skill_name}.staging-",
            dir=dest_parent,
        ) as destination_temp:
            staged_final = Path(destination_temp) / skill_name
            copy_skill_tree(staging_skill, staged_final)
            if manifest(staging_skill) != manifest(staged_final):
                raise RuntimeError(
                    "隔离副本复制前后的文件清单或 SHA-256 不一致"
                )
            if final_skill.exists():
                raise FileExistsError(
                    f"临时安装目标已存在，拒绝覆盖：{final_skill}"
                )
            staged_final.rename(final_skill)

    return {
        "repo": repo,
        "ref": ref,
        "repo_skill_path": repo_skill_path.as_posix(),
        "download_url": url,
        "installed_path": str(final_skill),
        "extracted_files": extraction["file_count"],
        "extracted_bytes": extraction["total_bytes"],
        "source_compared": source_path is not None,
        "source_matches": comparison["matches"],
        "file_count": comparison["file_count"],
        "manifest": comparison["manifest"],
        "comparison_scope": comparison["comparison_scope"],
        "validation_warnings": validation["warnings"],
        "warnings_accepted": bool(validation["warnings"] and allow_warnings),
        "protected_skills_touched": False,
        "remote_writes": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="把公开 GitHub Skill 下载到隔离目录并验证"
    )
    parser.add_argument("--repo", required=True)
    parser.add_argument("--path", required=True, dest="repo_path")
    parser.add_argument("--ref", default="main")
    parser.add_argument("--dest", required=True, type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument(
        "--allow-warnings",
        action="store_true",
        help="仅在用户已明确审核下载副本的结构警告后使用",
    )
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()

    try:
        result = verify_install(
            args.repo,
            args.repo_path,
            args.ref,
            args.dest,
            args.source,
            args.allow_warnings,
        )
    except Exception as exc:
        print(f"临时安装验证失败：{exc}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("GitHub 临时安装验证：通过")
        print(f"临时路径：{result['installed_path']}")
        print(
            "解压限制内文件："
            f"{result['extracted_files']} 个，"
            f"{result['extracted_bytes']} 字节"
        )
        print(f"可比较发布文件：{result['file_count']}")
        print("可比较文件清单与 SHA-256：")
        for item in result["manifest"]:
            print(f"- {item['path']}  {item['sha256']}")
        if result["source_compared"]:
            print("与本地源 Skill 的可比较发布文件：SHA-256 一致")
        print(
            "比较会排除："
            + ", ".join(result["comparison_scope"]["ignored_directories"])
            + "；"
            + ", ".join(result["comparison_scope"]["ignored_files"])
        )
        if result["validation_warnings"]:
            print("已由用户明确接受的结构警告：")
            for warning in result["validation_warnings"]:
                print(f"- {warning}")
        print("受保护的 Skills 根目录：未接触")
        print("注意：该结果不证明代码安全、仓库可信或 Skill 已启用。")
        print("远程写入：未执行")
    return 0


if __name__ == "__main__":
    sys.exit(main())
