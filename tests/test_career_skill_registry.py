import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from resume_tailor_harness.career_skills.agno import ReadOnlySkills
from resume_tailor_harness.career_skills.models import AgentFamily
from resume_tailor_harness.career_skills.registry import (
    MAX_SKILL_BYTES,
    SkillUnavailable,
    registry_for_paths,
)


def _manifest_entry(
    root: Path,
    name: str,
    *,
    skill_path: str | None = None,
    content: bytes = b"---\nname: resume-customizer\ndescription: test\n---\n",
    family: str = "resume_authoring",
    uses: list[str] | None = None,
    visibility: str = "public",
) -> dict:
    path = root / (skill_path or f"skills/{name}/SKILL.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    canonical = content.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return {
        "source": "local",
        "sourceType": "local",
        "reviewedRef": "test",
        "skillPath": skill_path or f"skills/{name}/SKILL.md",
        "computedHash": hashlib.sha256(canonical).hexdigest(),
        "localVersion": "test",
        "family": family,
        "uses": uses or ["tailor"],
        "visibility": visibility,
    }


def _write_manifest(path: Path, entries: dict[str, dict]) -> None:
    path.write_text(
        json.dumps(
            {"version": 2, "hashMode": "utf8-lf-v1", "skills": entries},
            indent=2,
        ),
        encoding="utf-8",
    )


def test_shipped_manifest_covers_every_skill_once():
    registry = registry_for_paths(Path("skills"), Path("skills-lock.json"))

    assert len(registry.all()) == 37
    assert (
        registry.require(
            "profile-conversation",
            family=AgentFamily.INTERNAL_PROFILE,
            use="profile_coach",
        ).ref.name
        == "profile-conversation"
    )
    assert len(registry.public_capabilities()) == 35
    assert (
        registry.require(
            "project-dossier",
            family=AgentFamily.INTERNAL_PROFILE,
            use="profile_project",
        ).ref.name
        == "project-dossier"
    )
    assert all(skill.ref.sha256 for skill in registry.all())


@pytest.mark.parametrize(
    "failure",
    [
        "traversal",
        "symlink_escape",
        "hash",
        "utf8",
        "yaml",
        "unverified_yaml",
        "no_description",
        "non_string_key",
        "oversize",
        "duplicate",
    ],
)
def test_invalid_manifest_entry_fails_only_its_capability(tmp_path, failure):
    root = tmp_path / "root"
    manifest = tmp_path / "skills-lock.json"
    good = _manifest_entry(
        root,
        "job-fit-analyzer",
        content=b"---\nname: job-fit-analyzer\ndescription: good\n---\n",
        family="job_analysis",
        uses=["fit"],
    )
    bad_content = b"---\nname: resume-customizer\ndescription: bad\n---\n"
    if failure == "utf8":
        bad_content = b"\xff\xfe"
    elif failure in {"yaml", "unverified_yaml"}:
        bad_content = b"---\nname: resume-customizer\ndescription: [unfinished\n---\n"
    elif failure == "no_description":
        bad_content = b"---\nname: resume-customizer\n---\n"
    elif failure == "non_string_key":
        bad_content = b"---\nname: resume-customizer\ndescription: test\n1: bad\n---\n"
    bad = _manifest_entry(
        root,
        "resume-customizer",
        content=bad_content,
        family="resume_authoring",
        uses=["tailor"],
    )
    if failure == "traversal":
        bad["skillPath"] = "../outside/SKILL.md"
    elif failure in {"hash", "unverified_yaml"}:
        bad["computedHash"] = "0" * 64
    elif failure == "oversize":
        path = root / bad["skillPath"]
        path.write_bytes(
            b"---\nname: resume-customizer\ndescription: bad\n---\n"
            + b"x" * (256 * 1024)
        )
    elif failure == "duplicate":
        bad["skillPath"] = good["skillPath"]
    elif failure == "symlink_escape":
        outside = tmp_path / "outside"
        outside.mkdir()
        outside_skill = outside / "SKILL.md"
        outside_skill.write_bytes(bad_content)
        link = root / "skills" / "resume-customizer"
        shutil.rmtree(link)
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            pytest.skip("symlinks are unavailable in this Windows test environment")

    _write_manifest(
        manifest,
        {"job-fit-analyzer": good, "resume-customizer": bad},
    )
    registry = registry_for_paths(root, manifest)

    row = next(c for c in registry.public_capabilities() if c.name == "resume-customizer")
    assert not row.is_available
    assert row.description == ""
    if failure in {"hash", "unverified_yaml"}:
        assert row.unavailable_reason == "SKILL.md hash does not match the manifest"
    elif failure == "yaml":
        assert row.unavailable_reason == "SKILL.md has invalid YAML frontmatter"
    elif failure in {"no_description", "non_string_key"}:
        assert row.unavailable_reason == "SKILL.md has invalid skill metadata"
    with pytest.raises(SkillUnavailable):
        registry.require(
            "resume-customizer", family=AgentFamily.RESUME_AUTHORING, use="tailor"
        )
    assert (
        registry.require(
            "job-fit-analyzer", family=AgentFamily.JOB_ANALYSIS, use="fit"
        ).ref.name
        == "job-fit-analyzer"
    )


def test_registry_resolves_paths_consistently(tmp_path):
    root = tmp_path / "root"
    manifest = tmp_path / "skills-lock.json"
    entry = _manifest_entry(
        root,
        "job-fit-analyzer",
        content=b"---\nname: job-fit-analyzer\ndescription: good\n---\n",
        family="job_analysis",
        uses=["fit"],
    )
    _write_manifest(manifest, {"job-fit-analyzer": entry})

    first = registry_for_paths(root, manifest)
    second = registry_for_paths(root.resolve(), manifest.resolve())
    assert first.root == second.root
    assert first.manifest_path == second.manifest_path


def test_registry_revalidates_a_skill_after_the_file_changes(tmp_path):
    root = tmp_path / "root"
    manifest = tmp_path / "skills-lock.json"
    entry = _manifest_entry(
        root,
        "job-fit-analyzer",
        content=b"---\nname: job-fit-analyzer\ndescription: good\n---\n",
        family="job_analysis",
        uses=["fit"],
    )
    _write_manifest(manifest, {"job-fit-analyzer": entry})
    first = registry_for_paths(root, manifest)

    (root / entry["skillPath"]).write_bytes(
        b"---\nname: job-fit-analyzer\ndescription: changed\n---\n"
    )
    second = registry_for_paths(root, manifest)

    assert first is not second
    with pytest.raises(SkillUnavailable):
        second.require("job-fit-analyzer", family=AgentFamily.JOB_ANALYSIS, use="fit")


def test_registry_consumers_cannot_change_shared_skill_provenance(tmp_path):
    root = tmp_path / "root"
    manifest = tmp_path / "skills-lock.json"
    entry = _manifest_entry(root, "resume-customizer")
    _write_manifest(manifest, {"resume-customizer": entry})
    ref = registry_for_paths(root, manifest).all()[0].ref

    with pytest.raises(ValidationError, match="frozen"):
        setattr(ref, "sha256", "0" * 64)
    assert registry_for_paths(root, manifest).all()[0].ref.sha256 == entry["computedHash"]


def test_registry_rechecks_raw_size_even_when_canonical_hash_is_unchanged(tmp_path):
    root = tmp_path / "root"
    manifest = tmp_path / "skills-lock.json"
    content = b"---\nname: resume-customizer\ndescription: test\n---\n".ljust(
        MAX_SKILL_BYTES, b"x"
    )
    entry = _manifest_entry(root, "resume-customizer", content=content)
    _write_manifest(manifest, {"resume-customizer": entry})
    reader = ReadOnlySkills(registry_for_paths(root, manifest).all()[0])
    assert reader.read_instructions("resume-customizer") == content.decode()

    path = root / entry["skillPath"]
    path.write_bytes(content.replace(b"\n", b"\r\n", 1))
    with pytest.raises(ValueError, match="content changed"):
        reader.read_instructions("resume-customizer")
    row = registry_for_paths(root, manifest).capabilities()[0]
    assert not row.is_available
    assert row.unavailable_reason == f"SKILL.md exceeds {MAX_SKILL_BYTES} bytes"

    path.write_bytes(content)
    assert registry_for_paths(root, manifest).capabilities()[0].is_available


def test_instruction_reader_rejects_a_redirected_directory(tmp_path):
    root = tmp_path / "root"
    manifest = tmp_path / "skills-lock.json"
    entry = _manifest_entry(root, "resume-customizer")
    _write_manifest(manifest, {"resume-customizer": entry})
    skill = registry_for_paths(root, manifest).all()[0]
    reader = ReadOnlySkills(skill)
    moved = tmp_path / "moved"
    skill.directory.rename(moved)
    try:
        skill.directory.symlink_to(moved, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are unavailable")

    with pytest.raises(ValueError, match="path changed"):
        reader.read_instructions("resume-customizer")


def test_registry_revalidates_a_same_size_swap_with_preserved_mtime(tmp_path):
    """A content swap that keeps byte-length and mtime must still bust the cache.

    Regression test for a fingerprint that trusted (mtime, size): tooling like
    `shutil.copy2` or a reproducible deploy can replace a file's content while
    preserving both, which would otherwise hand back a registry verified
    against the superseded bytes.
    """
    root = tmp_path / "root"
    manifest = tmp_path / "skills-lock.json"
    entry = _manifest_entry(
        root,
        "job-fit-analyzer",
        content=b"---\nname: job-fit-analyzer\ndescription: good\n---\n",
        family="job_analysis",
        uses=["fit"],
    )
    _write_manifest(manifest, {"job-fit-analyzer": entry})
    first = registry_for_paths(root, manifest)

    skill_path = root / entry["skillPath"]
    original_stat = skill_path.stat()
    replacement = b"---\nname: job-fit-analyzer\ndescription: evil\n---\n"
    assert len(replacement) == len(
        b"---\nname: job-fit-analyzer\ndescription: good\n---\n"
    )
    skill_path.write_bytes(replacement)
    os.utime(skill_path, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))

    second = registry_for_paths(root, manifest)

    assert first is not second
    with pytest.raises(SkillUnavailable):
        second.require("job-fit-analyzer", family=AgentFamily.JOB_ANALYSIS, use="fit")
