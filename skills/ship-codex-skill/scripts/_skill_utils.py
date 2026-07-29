from __future__ import annotations

import hashlib
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


IGNORED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "__pycache__",
    "node_modules",
}

IGNORED_FILES = {".DS_Store", "Thumbs.db"}


def read_utf8(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def strip_yaml_scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def _leading_spaces(value: str) -> int:
    return len(value) - len(value.lstrip(" "))


def _parse_metadata_mapping(
    lines: List[str],
    start: int,
) -> tuple[Dict[str, str], int]:
    result: Dict[str, str] = {}
    index = start
    while index < len(lines):
        raw_line = lines[index]
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            index += 1
            continue
        if _leading_spaces(raw_line) == 0:
            break
        if _leading_spaces(raw_line) < 2 or ":" not in raw_line.strip():
            raise ValueError(
                f"frontmatter 第 {index + 2} 行不是受支持的 metadata key: value"
            )
        key, value = raw_line.strip().split(":", 1)
        key = key.strip()
        if not key or key in result:
            raise ValueError(
                f"frontmatter metadata 字段无效或重复：{key or '<empty>'}"
            )
        result[key] = strip_yaml_scalar(value)
        index += 1
    return result, index


def _parse_block_scalar(
    lines: List[str],
    start: int,
    style: str,
) -> tuple[str, int]:
    collected: List[str] = []
    index = start
    while index < len(lines):
        raw_line = lines[index]
        if raw_line.strip() and _leading_spaces(raw_line) == 0:
            break
        if raw_line.strip():
            collected.append(raw_line)
        else:
            collected.append("")
        index += 1

    nonempty_indents = [
        _leading_spaces(line)
        for line in collected
        if line.strip()
    ]
    indent = min(nonempty_indents, default=0)
    normalized = [
        line[indent:] if line.strip() else ""
        for line in collected
    ]
    if style.startswith(">"):
        value = " ".join(part.strip() for part in normalized if part.strip())
    else:
        value = "\n".join(normalized)
    if style.endswith("-"):
        return value.rstrip("\n"), index
    return value.rstrip("\n") + ("\n" if normalized else ""), index


def parse_skill_frontmatter(skill_md: Path) -> Dict[str, Any]:
    content = read_utf8(skill_md)
    match = re.match(r"^---\n(.*?)\n---(?:\n|$)", content, re.DOTALL)
    if not match:
        raise ValueError("SKILL.md 缺少有效的 YAML frontmatter")

    lines = match.group(1).splitlines()
    result: Dict[str, Any] = {}
    index = 0
    while index < len(lines):
        raw_line = lines[index]
        line_number = index + 2
        line = raw_line.strip()
        if not line or line.startswith("#"):
            index += 1
            continue
        if raw_line[:1].isspace() or ":" not in raw_line:
            raise ValueError(
                f"frontmatter 第 {line_number} 行不是受支持的单行 key: value 格式"
            )
        key, value = raw_line.split(":", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"frontmatter 第 {line_number} 行缺少键名")
        if key in result:
            raise ValueError(f"frontmatter 出现重复字段：{key}")
        value = value.strip()
        if value in {"|", "|-", "|+", ">", ">-", ">+"}:
            parsed, index = _parse_block_scalar(lines, index + 1, value)
            result[key] = parsed
            continue
        if not value and key == "metadata":
            parsed, index = _parse_metadata_mapping(lines, index + 1)
            result[key] = parsed
            continue
        if not value:
            raise ValueError(
                f"frontmatter 字段 {key} 缺少值；仅 metadata 支持嵌套映射"
            )
        result[key] = strip_yaml_scalar(value)
        index += 1
    return result


def parse_interface_metadata(openai_yaml: Path) -> Dict[str, str]:
    content = read_utf8(openai_yaml)
    if not re.search(r"(?m)^interface:\s*$", content):
        return {}

    result: Dict[str, str] = {}
    for match in re.finditer(r"(?m)^\s{2}([a-z_]+):\s*(.*?)\s*$", content):
        result[match.group(1)] = strip_yaml_scalar(match.group(2))
    return result


def should_ignore(path: Path, root: Path) -> bool:
    if path.is_symlink():
        return True
    relative = path.relative_to(root)
    if any(part in IGNORED_DIRS for part in relative.parts):
        return True
    return path.name in IGNORED_FILES


def iter_files(root: Path) -> Iterable[Path]:
    for path in sorted(root.rglob("*"), key=lambda item: item.as_posix().lower()):
        if path.is_file() and not should_ignore(path, root):
            yield path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest(root: Path) -> Dict[str, str]:
    return {
        path.relative_to(root).as_posix(): sha256_file(path)
        for path in iter_files(root)
    }


def copy_skill_tree(source: Path, destination: Path) -> None:
    def ignore(directory: str, names: list[str]) -> set[str]:
        del directory
        return {
            name
            for name in names
            if name in IGNORED_DIRS or name in IGNORED_FILES
        }

    shutil.copytree(source, destination, ignore=ignore)


def is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def protected_skills_roots() -> List[Path]:
    roots = [
        Path.home() / ".agents" / "skills",
        Path.home() / ".codex" / "skills",
    ]
    codex_home = os.environ.get("CODEX_HOME")
    if codex_home:
        roots.append(Path(codex_home).expanduser() / "skills")
    if os.name != "nt":
        roots.append(Path("/etc/codex/skills"))

    unique: Dict[str, Path] = {}
    for root in roots:
        resolved = root.resolve()
        unique[str(resolved).casefold()] = resolved
    return list(unique.values())


def protected_skills_destination(path: Path) -> Optional[str]:
    resolved = path.resolve()
    for root in protected_skills_roots():
        if is_relative_to(resolved, root):
            return str(root)

    parts = [part.casefold() for part in resolved.parts]
    for index in range(len(parts) - 1):
        pair = parts[index : index + 2]
        if pair in ([".agents", "skills"], [".codex", "skills"]):
            return str(Path(*resolved.parts[: index + 2]))
    return None


def write_utf8_lf(path: Path, content: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
