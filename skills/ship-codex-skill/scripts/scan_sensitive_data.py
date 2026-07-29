from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Pattern, Tuple

sys.dont_write_bytecode = True

from _skill_utils import iter_files


MAX_TEXT_FILE_BYTES = 2 * 1024 * 1024
TEXT_SUFFIXES = {
    "",
    ".cer",
    ".conf",
    ".cfg",
    ".crt",
    ".css",
    ".env",
    ".html",
    ".ini",
    ".js",
    ".json",
    ".key",
    ".md",
    ".mjs",
    ".pem",
    ".properties",
    ".ps1",
    ".py",
    ".sh",
    ".template",
    ".toml",
    ".ts",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}

TEXT_FILENAMES = {
    ".env",
    ".netrc",
    ".npmrc",
    ".pypirc",
    "credentials",
}

SENSITIVE_FILENAME_PATTERNS: List[Tuple[str, Pattern[str]]] = [
    (
        "sensitive-env-file",
        re.compile(r"(?i)^(?:\.env(?:\..+)?|credentials)$"),
    ),
    (
        "sensitive-key-file",
        re.compile(
            r"(?i)^(?:id_(?:rsa|dsa|ecdsa|ed25519)|.+\.(?:key|pem|p12|pfx))$"
        ),
    ),
    (
        "sensitive-config-file",
        re.compile(r"(?i)^(?:\.netrc|\.npmrc|\.pypirc)$"),
    ),
]

PATTERNS: List[Tuple[str, str, Pattern[str]]] = [
    ("critical", "private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("critical", "openai-api-key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    (
        "critical",
        "github-token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b"),
    ),
    ("critical", "aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    (
        "warning",
        "secret-assignment",
        re.compile(
            r"(?i)\b(?:api[_-]?key|authorization|bearer|password|passwd|secret|token)\b"
            r"\s*[:=]\s*[\"'][^\"'\r\n]{12,}[\"']"
        ),
    ),
    (
        "warning",
        "windows-user-path",
        re.compile(r"(?i)\b[A-Z]:\\Users\\[^\\\r\n]+"),
    ),
    (
        "warning",
        "posix-user-path",
        re.compile(r"(?m)(?:/" + r"Users/|/" + r"home/)[^/\s]+"),
    ),
    (
        "warning",
        "appdata-path",
        re.compile(r"(?i)\bAppData[\\/](?:Local|Roaming)\b"),
    ),
    (
        "warning",
        "google-workspace-link",
        re.compile(
            r"https://(?:docs\.google\.com|drive\.google\.com)/[^\s)>\"']+",
            re.IGNORECASE,
        ),
    ),
    (
        "warning",
        "email-address",
        re.compile(
            r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
            re.IGNORECASE,
        ),
    ),
]


def redact(rule: str, value: str) -> str:
    del value
    if rule in {
        "private-key",
        "openai-api-key",
        "github-token",
        "aws-access-key",
        "secret-assignment",
    }:
        return "<redacted-secret>"
    if rule in {"windows-user-path", "posix-user-path", "appdata-path"}:
        return "<redacted-local-path>"
    if rule == "email-address":
        return "<redacted-email>"
    if rule == "google-workspace-link":
        return "<redacted-google-link>"
    return "<redacted>"


def is_text_candidate(path: Path) -> bool:
    name = path.name.lower()
    return (
        name in TEXT_FILENAMES
        or name.startswith(".env.")
        or path.suffix.lower() in TEXT_SUFFIXES
    )


def scan_tree(root: Path) -> Dict[str, Any]:
    root = root.resolve()
    findings: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []

    if not root.is_dir():
        return {
            "passed": False,
            "critical_count": 1,
            "warning_count": 0,
            "findings": [
                {
                    "severity": "critical",
                    "rule": "invalid-target",
                    "file": ".",
                    "line": 0,
                    "sample": "<target-is-not-a-directory>",
                }
            ],
            "skipped": [],
            "complete": False,
            "root": str(root),
        }

    for path in iter_files(root):
        relative = path.relative_to(root).as_posix()
        for rule, pattern in SENSITIVE_FILENAME_PATTERNS:
            if pattern.fullmatch(path.name):
                findings.append(
                    {
                        "severity": "warning",
                        "rule": rule,
                        "file": relative,
                        "line": 0,
                        "sample": "<sensitive-filename>",
                    }
                )

        if not is_text_candidate(path):
            skipped.append(
                {"file": relative, "reason": "unsupported-or-binary-file-type"}
            )
            continue
        if path.stat().st_size > MAX_TEXT_FILE_BYTES:
            skipped.append(
                {
                    "file": relative,
                    "reason": f"larger-than-{MAX_TEXT_FILE_BYTES}-bytes",
                }
            )
            continue
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (UnicodeError, OSError):
            skipped.append({"file": relative, "reason": "not-readable-as-utf-8"})
            continue

        for severity, rule, pattern in PATTERNS:
            for match in pattern.finditer(text):
                if rule == "email-address" and match.group(0).lower().endswith(
                    "@example.com"
                ):
                    continue
                line = text.count("\n", 0, match.start()) + 1
                findings.append(
                    {
                        "severity": severity,
                        "rule": rule,
                        "file": relative,
                        "line": line,
                        "sample": redact(rule, match.group(0)),
                    }
                )

    critical_count = sum(
        1 for finding in findings if finding["severity"] == "critical"
    )
    warning_count = sum(
        1 for finding in findings if finding["severity"] == "warning"
    )
    return {
        "passed": critical_count == 0,
        "complete": critical_count == 0 and warning_count == 0 and not skipped,
        "critical_count": critical_count,
        "warning_count": warning_count,
        "findings": findings,
        "skipped": skipped,
        "root": str(root),
    }


def print_human(result: Dict[str, Any]) -> None:
    if not result["passed"]:
        status = "不通过"
    elif result["warning_count"] or result["skipped"]:
        status = "需要人工审核"
    else:
        status = "通过"
    print("敏感信息线索扫描：" + status)
    print(f"目标：{result['root']}")
    print(
        f"严重发现：{result['critical_count']}；"
        f"需要人工审核：{result['warning_count']}"
    )
    for finding in result["findings"]:
        print(
            f"- {finding['severity']} | {finding['rule']} | "
            f"{finding['file']}:{finding['line']} | {finding['sample']}"
        )
    if result["skipped"]:
        print(f"未扫描文件：{len(result['skipped'])}")
        for item in result["skipped"]:
            print(f"- skipped | {item['file']} | {item['reason']}")
    print("说明：该扫描只检查已知结构规则和敏感信息线索，不证明代码安全。")


def main() -> int:
    parser = argparse.ArgumentParser(description="扫描 Skill 中的密钥和隐私线索")
    parser.add_argument("skill_path", type=Path)
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="把警告或未扫描文件也视为失败",
    )
    args = parser.parse_args()

    result = scan_tree(args.skill_path)
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_human(result)

    failed = not result["passed"] or (
        args.strict and (result["warning_count"] > 0 or bool(result["skipped"]))
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
