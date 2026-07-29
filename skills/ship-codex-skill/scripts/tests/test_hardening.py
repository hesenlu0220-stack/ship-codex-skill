from __future__ import annotations

import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path, PurePosixPath
from unittest import mock


SCRIPT_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import package_repository as package_module
import verify_temp_install as verify_module
from _skill_utils import manifest
from validate_skill import run_validation


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)


def make_skill(
    parent: Path,
    name: str = "demo-skill",
    optional_frontmatter: str = "",
) -> Path:
    root = parent / name
    root.mkdir(parents=True)
    frontmatter = (
        "---\n"
        f"name: {name}\n"
        "description: A deterministic fixture for release hardening tests.\n"
        f"{optional_frontmatter}"
        "---\n\n"
        "# Fixture\n"
    )
    write_text(root / "SKILL.md", frontmatter)
    return root


def make_archive(
    path: Path,
    entries: list[tuple[zipfile.ZipInfo | str, bytes | str]],
) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, content in entries:
            bundle.writestr(name, content)


def select_entries(
    archive: Path,
    repo_path: str = "skills/demo-skill",
) -> tuple[list[tuple[zipfile.ZipInfo, PurePosixPath]], int]:
    with zipfile.ZipFile(archive) as bundle:
        return verify_module.select_skill_entries(
            bundle,
            PurePosixPath(repo_path),
        )


class FrontmatterTests(unittest.TestCase):
    def test_optional_agent_skills_fields_are_accepted(self) -> None:
        optional = (
            "license: MIT\n"
            "compatibility: Requires Python 3.10 or newer\n"
            "metadata:\n"
            "  author: fixture\n"
            "  version: \"1\"\n"
            "allowed-tools: Read Grep\n"
        )
        with tempfile.TemporaryDirectory() as temp:
            skill = make_skill(Path(temp), optional_frontmatter=optional)
            result = run_validation(skill)
        self.assertTrue(result["valid"], result["errors"])
        self.assertEqual(
            result["details"]["optional_frontmatter_fields"],
            ["allowed-tools", "compatibility", "license", "metadata"],
        )

    def test_folded_description_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            skill = Path(temp) / "demo-skill"
            skill.mkdir()
            write_text(
                skill / "SKILL.md",
                "---\n"
                "name: demo-skill\n"
                "description: >\n"
                "  A folded description used by a valid Agent Skill.\n"
                "license: MIT\n"
                "---\n\n"
                "# Fixture\n",
            )
            result = run_validation(skill)
        self.assertTrue(result["valid"], result["errors"])

    def test_unknown_frontmatter_field_has_clear_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            skill = make_skill(
                Path(temp),
                optional_frontmatter="unsupported-field: value\n",
            )
            result = run_validation(skill)
        self.assertFalse(result["valid"])
        self.assertTrue(
            any("当前校验器不支持" in item for item in result["errors"])
        )


class PackageTests(unittest.TestCase):
    def test_positive_package_outputs_manifest_and_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            skill = make_skill(root)
            output = root / "release"
            result = package_module.package_repository(
                skill,
                output,
                "fixture-holder",
                2026,
            )
            self.assertTrue(output.is_dir())
            self.assertTrue(result["hashes_match"])
            self.assertEqual(result["manifest"], [
                {
                    "path": "SKILL.md",
                    "sha256": manifest(skill)["SKILL.md"],
                }
            ])
            self.assertEqual(
                manifest(skill),
                manifest(output / "skills" / "demo-skill"),
            )

    def test_package_refuses_protected_skills_root(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            skill = make_skill(root)
            output = root / ".agents" / "skills" / "release"
            with self.assertRaisesRegex(ValueError, "受保护"):
                package_module.package_repository(
                    skill,
                    output,
                    "fixture-holder",
                    2026,
                )
            self.assertFalse(output.exists())

    def test_package_refuses_output_inside_source(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            skill = make_skill(Path(temp))
            output = skill / "release"
            with self.assertRaisesRegex(ValueError, "目标 Skill 内部"):
                package_module.package_repository(
                    skill,
                    output,
                    "fixture-holder",
                    2026,
                )
            self.assertFalse(output.exists())

    def test_warning_blocks_without_leaving_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            skill = make_skill(root)
            write_text(skill / "README.md", "# misplaced\n")
            output = root / "release"
            with self.assertRaises(package_module.ReviewRequiredError):
                package_module.package_repository(
                    skill,
                    output,
                    "fixture-holder",
                    2026,
                )
            self.assertFalse(output.exists())

    def test_template_failure_leaves_no_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            skill = make_skill(root)
            write_text(
                skill / "assets" / "README.release.template.md",
                "# {{UNKNOWN_FIELD}}\n",
            )
            output = root / "release"
            with self.assertRaisesRegex(ValueError, "未替换字段"):
                package_module.package_repository(
                    skill,
                    output,
                    "fixture-holder",
                    2026,
                )
            self.assertFalse(output.exists())

    def test_copy_mismatch_leaves_no_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            skill = make_skill(root)
            output = root / "release"
            original_copy = package_module.copy_skill_tree

            def corrupt_copy(source: Path, destination: Path) -> None:
                original_copy(source, destination)
                write_text(destination / "changed.txt", "changed\n")

            with mock.patch.object(
                package_module,
                "copy_skill_tree",
                side_effect=corrupt_copy,
            ):
                with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                    package_module.package_repository(
                        skill,
                        output,
                        "fixture-holder",
                        2026,
                    )
            self.assertFalse(output.exists())

    def test_invalid_holder_leaves_no_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            skill = make_skill(root)
            output = root / "release"
            with self.assertRaisesRegex(ValueError, "署名"):
                package_module.package_repository(
                    skill,
                    output,
                    " \n ",
                    2026,
                )
            self.assertFalse(output.exists())


class VerifyPathTests(unittest.TestCase):
    def test_dest_inside_source_is_rejected_before_network(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            source = make_skill(Path(temp))
            dest = source / "isolated"
            with mock.patch.object(
                verify_module,
                "download_archive",
                side_effect=AssertionError("network must not run"),
            ) as download:
                with self.assertRaisesRegex(ValueError, "--source 内部"):
                    verify_module.verify_install(
                        "owner/repository",
                        "skills/demo-skill",
                        "main",
                        dest,
                        source,
                    )
            download.assert_not_called()
            self.assertFalse((dest / "demo-skill").exists())

    def test_protected_dest_is_rejected_before_network(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / ".codex" / "skills"
            with mock.patch.object(
                verify_module,
                "download_archive",
                side_effect=AssertionError("network must not run"),
            ) as download:
                with self.assertRaisesRegex(ValueError, "受保护"):
                    verify_module.verify_install(
                        "owner/repository",
                        "skills/demo-skill",
                        "main",
                        dest,
                        None,
                    )
            download.assert_not_called()

    def test_positive_offline_verify_outputs_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dest = root / "isolated"

            def fake_download(repo: str, ref: str, archive: Path) -> str:
                del repo, ref
                make_archive(
                    archive,
                    [(
                        "repository-main/skills/demo-skill/SKILL.md",
                        "---\n"
                        "name: demo-skill\n"
                        "description: A deterministic downloaded fixture.\n"
                        "---\n\n"
                        "# Fixture\n",
                    )],
                )
                return "offline-fixture"

            with mock.patch.object(
                verify_module,
                "download_archive",
                side_effect=fake_download,
            ):
                result = verify_module.verify_install(
                    "owner/repository",
                    "skills/demo-skill",
                    "main",
                    dest,
                    None,
                )
            self.assertTrue((dest / "demo-skill" / "SKILL.md").is_file())
            self.assertEqual(result["file_count"], 1)
            self.assertEqual(result["manifest"][0]["path"], "SKILL.md")
            self.assertEqual(len(result["manifest"][0]["sha256"]), 64)


class ArchiveTests(unittest.TestCase):
    def run_bad_archive(
        self,
        entries: list[tuple[zipfile.ZipInfo | str, bytes | str]],
        message: str,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "fixture.zip"
            make_archive(archive, entries)
            with self.assertRaisesRegex(ValueError, message):
                select_entries(archive)

    def test_positive_archive(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "fixture.zip"
            make_archive(
                archive,
                [(
                    "repository-main/skills/demo-skill/SKILL.md",
                    "fixture",
                )],
            )
            selected, total = select_entries(archive)
        self.assertEqual(len(selected), 1)
        self.assertEqual(total, 7)

    def test_path_traversal(self) -> None:
        self.run_bad_archive(
            [("../repository-main/skills/demo-skill/SKILL.md", "fixture")],
            "路径穿越",
        )

    def test_backslash_member(self) -> None:
        member = zipfile.ZipInfo("placeholder")
        member.filename = (
            "repository-main\\skills\\demo-skill\\SKILL.md"
        )
        member.orig_filename = member.filename
        self.run_bad_archive(
            [(member, "fixture")],
            "成员名称",
        )

    def test_windows_reserved_name(self) -> None:
        self.run_bad_archive(
            [("repository-main/skills/demo-skill/CON.txt", "fixture")],
            "保留名称",
        )

    def test_ntfs_data_stream_name(self) -> None:
        self.run_bad_archive(
            [("repository-main/skills/demo-skill/file.txt:stream", "fixture")],
            "不安全名称",
        )

    def test_case_collision(self) -> None:
        self.run_bad_archive(
            [
                ("repository-main/skills/demo-skill/Alpha.txt", "one"),
                ("repository-main/skills/demo-skill/alpha.txt", "two"),
            ],
            "冲突",
        )

    def test_file_directory_collision(self) -> None:
        self.run_bad_archive(
            [
                ("repository-main/skills/demo-skill/item", "one"),
                ("repository-main/skills/demo-skill/item/child", "two"),
            ],
            "冲突",
        )

    def test_symlink(self) -> None:
        link = zipfile.ZipInfo(
            "repository-main/skills/demo-skill/link"
        )
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.run_bad_archive([(link, "target")], "符号链接")

    def test_special_file(self) -> None:
        special = zipfile.ZipInfo(
            "repository-main/skills/demo-skill/fifo"
        )
        special.create_system = 3
        special.external_attr = (stat.S_IFIFO | 0o600) << 16
        self.run_bad_archive([(special, "")], "特殊文件")

    def test_single_file_limit(self) -> None:
        with mock.patch.object(verify_module, "MAX_SINGLE_FILE_BYTES", 4):
            self.run_bad_archive(
                [(
                    "repository-main/skills/demo-skill/SKILL.md",
                    "12345",
                )],
                "单个文件",
            )

    def test_total_size_limit(self) -> None:
        with mock.patch.object(verify_module, "MAX_EXTRACTED_BYTES", 5):
            self.run_bad_archive(
                [
                    ("repository-main/skills/demo-skill/a", "123"),
                    ("repository-main/skills/demo-skill/b", "456"),
                ],
                "总大小",
            )

    def test_file_count_limit(self) -> None:
        with mock.patch.object(verify_module, "MAX_EXTRACTED_FILES", 1):
            self.run_bad_archive(
                [
                    ("repository-main/skills/demo-skill/a", "one"),
                    ("repository-main/skills/demo-skill/b", "two"),
                ],
                "文件数量",
            )

    def test_compression_ratio_limit(self) -> None:
        large = b"A" * (1024 * 1024 + 1)
        with mock.patch.object(verify_module, "MAX_COMPRESSION_RATIO", 2):
            self.run_bad_archive(
                [(
                    "repository-main/skills/demo-skill/large.bin",
                    large,
                )],
                "压缩比",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
