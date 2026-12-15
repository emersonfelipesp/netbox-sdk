from __future__ import annotations

import base64
import csv
import gzip
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from packaging.version import Version

from scripts.gitea_release import (
    MANIFEST_NAME,
    SEAL_NAME,
    ArtifactRecord,
    BoundedHttpClient,
    GiteaRegistry,
    ReleaseError,
    RemoteState,
    TransferManifest,
    _cli_parser,
    _main_publish,
    _main_validate_tag,
    _manifest_payload,
    _run_twine_upload,
    _validate_wheel_record,
    classify_remote_state,
    compare_builds,
    harden_downloaded_seal,
    normalize_build,
    prepare_transfer,
    reconcile_publication,
    seal_transfer,
    validate_archive_source_binding,
    validate_release_policy,
    validate_release_tag_protection,
    validate_seal,
    validate_transfer,
    validate_trusted_source_checkout,
)
from scripts.release_policy import (
    InvalidReleaseVersionError,
    UnpublishableVersionError,
    classify_release_version,
    is_public_pypi_version,
    validate_event_tag,
    validate_exact_canonical_source,
    validate_gitea_release_tag,
    validated_commit_epoch,
)

pytestmark = pytest.mark.suite_sdk

PACKAGE = "netbox-sdk"
VERSION = "0.0.11"
SOURCE_SHA = "a" * 40
SOURCE_EPOCH = 1700000000
WHEEL = "netbox_sdk-0.0.11-py3-none-any.whl"
SDIST = "netbox_sdk-0.0.11.tar.gz"
PRIVATE_RELEASE_TAG_PATTERNS = [
    "v[0-9]+.[0-9]+.[0-9]+rc[0-9]+",
    "v[0-9]+.[0-9]+.[0-9]+",
    "v[0-9]+.[0-9]+.[0-9]+.post[0-9]+",
]


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit(repo: Path) -> str:
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "candidate")
    return _git(repo, "rev-parse", "HEAD")


def _source_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "source"
    (repo / "demo").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "pyproject.toml").write_text(
        """[project]
name = "netbox-sdk"
version = "0.0.11"
description = "Fixture"
readme = "README.md"
license = "Apache-2.0"
license-files = ["LICENSE.txt"]
requires-python = ">=3.13,<3.15"
authors = [{name = "Release Author", email = "author@example.invalid"}]
maintainers = [{name = "Release Maintainer", email = "maintainer@example.invalid"}]
keywords = ["fixture", "release"]
classifiers = ["Development Status :: 3 - Alpha", "Typing :: Typed"]
dependencies = ["demo-dependency>=1"]

[project.urls]
Homepage = "https://example.invalid/project"
Documentation = "https://example.invalid/docs"

[project.optional-dependencies]
all = ["extra-dependency>=2"]
empty = []

[project.scripts]
nbx = "demo:main"
nbx-mcp = "demo:mcp"
nbx-mock = "demo:mock"

[dependency-groups]
publish = ["setuptools==80.9.0"]

[tool.setuptools.packages.find]
include = ["demo*"]

[tool.setuptools.package-data]
demo = ["py.typed"]
""",
        encoding="utf-8",
    )
    (repo / "README.md").write_text("fixture\n", encoding="utf-8")
    (repo / "LICENSE.txt").write_text("license\n", encoding="utf-8")
    (repo / "demo" / "__init__.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "demo" / "py.typed").write_text("", encoding="utf-8")
    (repo / "tests" / "test_demo.py").write_text("def test_demo(): pass\n", encoding="utf-8")
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Release Test")
    _git(repo, "config", "user.email", "release@example.invalid")
    return repo, _commit(repo)


def _metadata() -> bytes:
    return (
        b"Metadata-Version: 2.4\n"
        b"Name: netbox-sdk\n"
        b"Version: 0.0.11\n"
        b"Summary: Fixture\n"
        b"Author-email: Release Author <author@example.invalid>\n"
        b"Maintainer-email: Release Maintainer <maintainer@example.invalid>\n"
        b"License-Expression: Apache-2.0\n"
        b"Project-URL: Homepage, https://example.invalid/project\n"
        b"Project-URL: Documentation, https://example.invalid/docs\n"
        b"Keywords: fixture,release\n"
        b"Classifier: Development Status :: 3 - Alpha\n"
        b"Classifier: Typing :: Typed\n"
        b"Requires-Python: <3.15,>=3.13\n"
        b"Description-Content-Type: text/markdown\n"
        b"License-File: LICENSE.txt\n"
        b"Requires-Dist: demo-dependency>=1\n"
        b'Requires-Dist: extra-dependency>=2; extra == "all"\n'
        b"Provides-Extra: all\n"
        b"Provides-Extra: empty\n"
        b"Dynamic: license-file\n\n"
        b"fixture\n"
    )


def _wheel_members(repo: Path) -> dict[str, bytes]:
    dist_info = "netbox_sdk-0.0.11.dist-info"
    members = {
        "demo/__init__.py": (repo / "demo/__init__.py").read_bytes(),
        "demo/py.typed": b"",
        f"{dist_info}/METADATA": _metadata(),
        f"{dist_info}/WHEEL": (
            b"Wheel-Version: 1.0\nGenerator: setuptools (80.9.0)\n"
            b"Root-Is-Purelib: true\nTag: py3-none-any\n\n"
        ),
        f"{dist_info}/entry_points.txt": (
            b"[console_scripts]\nnbx = demo:main\nnbx-mcp = demo:mcp\nnbx-mock = demo:mock\n"
        ),
        f"{dist_info}/licenses/LICENSE.txt": (repo / "LICENSE.txt").read_bytes(),
        f"{dist_info}/top_level.txt": b"demo\n",
    }
    record_name = f"{dist_info}/RECORD"
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    for name, payload in members.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).rstrip(b"=").decode()
        writer.writerow((name, f"sha256={digest}", len(payload)))
    writer.writerow((record_name, "", ""))
    members[record_name] = output.getvalue().encode()
    return members


def _write_wheel(path: Path, members: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)


def _sdist_members(repo: Path) -> dict[str, bytes]:
    egg = "netbox_sdk.egg-info"
    entry_points = b"[console_scripts]\nnbx = demo:main\nnbx-mcp = demo:mcp\nnbx-mock = demo:mock\n"
    members = {
        "LICENSE.txt": (repo / "LICENSE.txt").read_bytes(),
        "README.md": (repo / "README.md").read_bytes(),
        "pyproject.toml": (repo / "pyproject.toml").read_bytes(),
        "demo/__init__.py": (repo / "demo/__init__.py").read_bytes(),
        "demo/py.typed": b"",
        "tests/test_demo.py": (repo / "tests/test_demo.py").read_bytes(),
        "PKG-INFO": _metadata(),
        "setup.cfg": b"[egg_info]\ntag_build = \ntag_date = 0\n\n",
        f"{egg}/PKG-INFO": _metadata(),
        f"{egg}/dependency_links.txt": b"\n",
        f"{egg}/entry_points.txt": entry_points,
        f"{egg}/requires.txt": (b"demo-dependency>=1\n\n[all]\nextra-dependency>=2\n\n[empty]\n\n"),
        f"{egg}/top_level.txt": b"demo\n",
    }
    sources_name = f"{egg}/SOURCES.txt"
    source_names = set(members) - {"PKG-INFO", "setup.cfg"}
    source_names.add(sources_name)
    members[sources_name] = ("\n".join(sorted(source_names)) + "\n").encode()
    return members


def _sdist_directories(members: dict[str, bytes]) -> set[str]:
    directories: set[str] = set()
    for name in members:
        parts = name.split("/")
        for length in range(1, len(parts)):
            directories.add("/".join(parts[:length]))
    return directories


def _write_sdist(
    path: Path,
    members: dict[str, bytes],
    *,
    directories: set[str] | None = None,
) -> None:
    prefix = "netbox_sdk-0.0.11"
    with tarfile.open(path, "w:gz") as archive:
        root = tarfile.TarInfo(prefix)
        root.type = tarfile.DIRTYPE
        archive.addfile(root)
        for directory in sorted(
            _sdist_directories(members) if directories is None else directories
        ):
            info = tarfile.TarInfo(f"{prefix}/{directory}")
            info.type = tarfile.DIRTYPE
            archive.addfile(info)
        for name, payload in members.items():
            info = tarfile.TarInfo(f"{prefix}/{name}")
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))


def _transfer(tmp_path: Path) -> tuple[Path, TransferManifest, Path]:
    repo, source_sha = _source_repo(tmp_path)
    transfer = tmp_path / "transfer"
    transfer.mkdir()
    _write_wheel(transfer / WHEEL, _wheel_members(repo))
    _write_sdist(transfer / SDIST, _sdist_members(repo))
    source_epoch = validated_commit_epoch(commit_ref=source_sha, repo=repo)
    normalize_build(
        dist_dir=transfer,
        package=PACKAGE,
        version=VERSION,
        source_epoch=source_epoch,
    )
    artifacts = tuple(
        ArtifactRecord(
            path.name, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()
        )
        for path in (transfer / WHEEL, transfer / SDIST)
    )
    manifest = TransferManifest(
        PACKAGE,
        VERSION,
        source_sha,
        artifacts,
        source_epoch,
    )
    (transfer / MANIFEST_NAME).write_text(
        json.dumps(_manifest_payload(manifest), sort_keys=True), encoding="utf-8"
    )
    return transfer, manifest, repo


def _rewrite_transfer_manifest(
    transfer: Path,
    manifest: TransferManifest,
) -> TransferManifest:
    artifacts = tuple(
        ArtifactRecord(
            path.name,
            path.stat().st_size,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in (transfer / WHEEL, transfer / SDIST)
    )
    rewritten = TransferManifest(
        manifest.package,
        manifest.version,
        manifest.source_sha,
        artifacts,
        manifest.source_epoch,
    )
    (transfer / MANIFEST_NAME).write_text(
        json.dumps(_manifest_payload(rewritten), sort_keys=True),
        encoding="utf-8",
    )
    return rewritten


def test_transfer_and_archives_bind_to_independent_git_objects(tmp_path: Path) -> None:
    transfer, manifest, repo = _transfer(tmp_path)
    assert (
        validate_transfer(
            transfer_dir=transfer,
            expected_package=PACKAGE,
            expected_version=VERSION,
            expected_source_sha=manifest.source_sha,
        )
        == manifest
    )
    validate_archive_source_binding(transfer_dir=transfer, manifest=manifest, source_root=repo)


def test_transfer_rejects_extra_files_and_wrong_source(tmp_path: Path) -> None:
    transfer, manifest, _repo = _transfer(tmp_path)
    (transfer / "unexpected").write_bytes(b"extra")
    with pytest.raises(ReleaseError, match="exact bounded file set"):
        validate_transfer(
            transfer_dir=transfer,
            expected_package=PACKAGE,
            expected_version=VERSION,
            expected_source_sha=manifest.source_sha,
        )
    (transfer / "unexpected").unlink()
    with pytest.raises(ReleaseError, match="identity mismatch"):
        validate_transfer(
            transfer_dir=transfer,
            expected_package=PACKAGE,
            expected_version=VERSION,
            expected_source_sha="b" * 40,
        )


def test_prepare_transfer_cleans_partial_destination_on_copy_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / WHEEL).write_bytes(b"wheel")
    (dist / SDIST).write_bytes(b"sdist")
    calls = 0

    def fail_second_copy(source: Path, destination: Path, *, follow_symlinks: bool) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("copy failed")
        destination.write_bytes(source.read_bytes())

    monkeypatch.setattr("scripts.gitea_release.shutil.copyfile", fail_second_copy)
    transfer = tmp_path / "transfer"
    with pytest.raises(OSError, match="copy failed"):
        prepare_transfer(
            dist_dir=dist,
            transfer_dir=transfer,
            package=PACKAGE,
            version=VERSION,
            source_sha=SOURCE_SHA,
            source_epoch=SOURCE_EPOCH,
        )
    assert not transfer.exists()


def test_archive_normalization_makes_independent_builds_byte_identical(
    tmp_path: Path,
) -> None:
    repo, _source_sha = _source_repo(tmp_path)
    first = tmp_path / "dist-a"
    second = tmp_path / "dist-b"
    first.mkdir()
    second.mkdir()
    wheel_members = _wheel_members(repo)
    sdist_members = _sdist_members(repo)
    _write_wheel(first / WHEEL, wheel_members)
    _write_sdist(first / SDIST, sdist_members)
    _write_wheel(second / WHEEL, dict(reversed(tuple(wheel_members.items()))))
    _write_sdist(second / SDIST, dict(reversed(tuple(sdist_members.items()))))
    assert (first / WHEEL).read_bytes() != (second / WHEEL).read_bytes()
    assert (first / SDIST).read_bytes() != (second / SDIST).read_bytes()

    normalize_build(
        dist_dir=first,
        package=PACKAGE,
        version=VERSION,
        source_epoch=SOURCE_EPOCH,
    )
    normalize_build(
        dist_dir=second,
        package=PACKAGE,
        version=VERSION,
        source_epoch=SOURCE_EPOCH,
    )
    compare_builds(first_dir=first, second_dir=second, package=PACKAGE, version=VERSION)
    assert (first / WHEEL).read_bytes() == (second / WHEEL).read_bytes()
    assert (first / SDIST).read_bytes() == (second / SDIST).read_bytes()
    with zipfile.ZipFile(first / WHEEL) as archive:
        infos = archive.infolist()
        assert [info.filename for info in infos] == sorted(info.filename for info in infos)
        assert {info.date_time for info in infos} == {(2023, 11, 14, 22, 13, 20)}
        assert {info.external_attr >> 16 for info in infos} == {stat.S_IFREG | 0o644}
    assert int.from_bytes((first / SDIST).read_bytes()[4:8], "little") == SOURCE_EPOCH
    with tarfile.open(first / SDIST) as archive:
        members = archive.getmembers()
        assert [member.name for member in members] == sorted(member.name for member in members)
        assert {member.mtime for member in members} == {SOURCE_EPOCH}
        assert {(member.uid, member.gid, member.uname, member.gname) for member in members} == {
            (0, 0, "", "")
        }
        assert all(member.mode == (0o755 if member.isdir() else 0o644) for member in members)

    (second / SDIST).write_bytes((second / SDIST).read_bytes() + b"mutation")
    with pytest.raises(ReleaseError, match="byte-identical"):
        compare_builds(first_dir=first, second_dir=second, package=PACKAGE, version=VERSION)


def _mutate_archive_envelope(transfer: Path, repo: Path, mutation: str) -> None:
    wheel = transfer / WHEEL
    sdist = transfer / SDIST
    if mutation == "zip-comment":
        with zipfile.ZipFile(wheel, "a") as archive:
            archive.comment = b"untrusted builder comment"
        return
    if mutation == "zip-preamble":
        wheel.write_bytes(b"untrusted-preamble" + wheel.read_bytes())
        return
    if mutation == "zip-trailer":
        wheel.write_bytes(wheel.read_bytes() + b"untrusted-trailer")
        return
    if mutation == "zip-local-central-extra":
        with zipfile.ZipFile(wheel, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for index, (name, payload) in enumerate(_wheel_members(repo).items()):
                info = zipfile.ZipInfo(name)
                if index == 0:
                    info.extra = b"\x01\x00\x00\x00"
                archive.writestr(info, payload)
        raw = bytearray(wheel.read_bytes())
        assert raw[:4] == b"PK\x03\x04"
        filename_size = int.from_bytes(raw[26:28], "little")
        extra_size = int.from_bytes(raw[28:30], "little")
        assert extra_size == 4
        raw[30 + filename_size : 32 + filename_size] = b"\x02\x00"
        wheel.write_bytes(raw)
        return
    if mutation == "gzip-header":
        raw = bytearray(sdist.read_bytes())
        raw[9] = 3 if raw[9] != 3 else 255
        sdist.write_bytes(raw)
        return
    if mutation == "gzip-concatenated-member":
        sdist.write_bytes(sdist.read_bytes() + gzip.compress(b"", mtime=SOURCE_EPOCH))
        return
    if mutation in {"tar-metadata", "pax-metadata"}:
        prefix = "netbox_sdk-0.0.11"
        members = _sdist_members(repo)
        with tarfile.open(sdist, "w:gz", format=tarfile.PAX_FORMAT) as archive:
            root = tarfile.TarInfo(prefix)
            root.type = tarfile.DIRTYPE
            archive.addfile(root)
            for directory in sorted(_sdist_directories(members)):
                info = tarfile.TarInfo(f"{prefix}/{directory}")
                info.type = tarfile.DIRTYPE
                archive.addfile(info)
            for index, (name, payload) in enumerate(members.items()):
                info = tarfile.TarInfo(f"{prefix}/{name}")
                info.size = len(payload)
                if mutation == "tar-metadata" and index == 0:
                    info.uid = 42
                    info.uname = "untrusted"
                if mutation == "pax-metadata" and index == 0:
                    info.pax_headers = {"comment": "untrusted"}
                archive.addfile(info, io.BytesIO(payload))
        return
    raise AssertionError(f"unknown mutation: {mutation}")


@pytest.mark.parametrize(
    "mutation",
    [
        "zip-comment",
        "zip-preamble",
        "zip-trailer",
        "zip-local-central-extra",
        "gzip-header",
        "gzip-concatenated-member",
        "tar-metadata",
        "pax-metadata",
    ],
)
def test_trusted_seal_rejects_noncanonical_archive_envelopes_without_mutating_input(
    tmp_path: Path,
    mutation: str,
) -> None:
    transfer, manifest, repo = _transfer(tmp_path)
    _mutate_archive_envelope(transfer, repo, mutation)
    manifest = _rewrite_transfer_manifest(transfer, manifest)
    before = {name: (transfer / name).read_bytes() for name in (WHEEL, SDIST, MANIFEST_NAME)}
    with pytest.raises(ReleaseError, match="canonical"):
        seal_transfer(
            transfer_dir=transfer,
            sealed_dir=tmp_path / "sealed",
            source_root=repo,
            expected_package=PACKAGE,
            expected_version=VERSION,
            expected_source_sha=manifest.source_sha,
            expected_source_epoch=manifest.source_epoch,
        )
    assert {name: (transfer / name).read_bytes() for name in before} == before
    assert not (tmp_path / "sealed").exists()


def test_source_epoch_is_exact_commit_authority(tmp_path: Path) -> None:
    repo, source_sha = _source_repo(tmp_path)
    epoch = validated_commit_epoch(commit_ref=source_sha, repo=repo)
    assert epoch == int(_git(repo, "show", "-s", "--format=%ct", source_sha))
    transfer, manifest, source_repo = _transfer(tmp_path / "second")
    altered = TransferManifest(
        manifest.package,
        manifest.version,
        manifest.source_sha,
        manifest.artifacts,
        manifest.source_epoch - 1,
    )
    with pytest.raises(ReleaseError, match="epoch"):
        validate_archive_source_binding(
            transfer_dir=transfer,
            manifest=altered,
            source_root=source_repo,
        )


def test_corrupt_reachable_git_object_fails_without_lazy_fetch(tmp_path: Path) -> None:
    repo, source_sha = _source_repo(tmp_path)
    validate_trusted_source_checkout(source_root=repo, source_sha=source_sha)
    object_path = repo / ".git" / "objects" / source_sha[:2] / source_sha[2:]
    object_path.chmod(object_path.stat().st_mode | stat.S_IWUSR)
    object_path.write_bytes(b"corrupt loose commit")

    with pytest.raises(ReleaseError, match="could not be validated"):
        validate_trusted_source_checkout(source_root=repo, source_sha=source_sha)


def test_full_anonymous_fetch_can_seal_transfer(tmp_path: Path) -> None:
    transfer, manifest, source_repo = _transfer(tmp_path / "candidate")
    trusted = tmp_path / "trusted"
    _git(tmp_path, "init", str(trusted))
    _git(trusted, "remote", "add", "origin", str(source_repo))
    _git(trusted, "fetch", "--force", "--no-tags", "origin", "refs/heads/main")
    _git(trusted, "checkout", "--detach", "FETCH_HEAD")

    assert not (trusted / ".git" / "shallow").exists()
    seal_transfer(
        transfer_dir=transfer,
        sealed_dir=tmp_path / "sealed",
        source_root=trusted,
        expected_package=PACKAGE,
        expected_version=VERSION,
        expected_source_sha=manifest.source_sha,
        expected_source_epoch=manifest.source_epoch,
    )


@pytest.mark.parametrize("target", ["wheel-code", "wheel-metadata", "sdist-code"])
def test_builder_cannot_bless_hostile_archives_with_a_matching_manifest(
    tmp_path: Path,
    target: str,
) -> None:
    transfer, manifest, repo = _transfer(tmp_path)
    if target.startswith("wheel"):
        members = _wheel_members(repo)
        if target == "wheel-code":
            members["demo/__init__.py"] = b"raise SystemExit('hostile')\n"
        else:
            name = "netbox_sdk-0.0.11.dist-info/METADATA"
            members[name] = members[name].replace(b"\n\n", b"\nRequires-Dist: hostile\n\n", 1)
        record = "netbox_sdk-0.0.11.dist-info/RECORD"
        del members[record]
        output = io.StringIO()
        writer = csv.writer(output, lineterminator="\n")
        for name, payload in members.items():
            digest = (
                base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).rstrip(b"=").decode()
            )
            writer.writerow((name, f"sha256={digest}", len(payload)))
        writer.writerow((record, "", ""))
        members[record] = output.getvalue().encode()
        _write_wheel(transfer / WHEEL, members)
    else:
        members = _sdist_members(repo)
        members["demo/__init__.py"] = b"raise SystemExit('hostile')\n"
        _write_sdist(transfer / SDIST, members)

    records = tuple(
        ArtifactRecord(
            path.name, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()
        )
        for path in (transfer / WHEEL, transfer / SDIST)
    )
    hostile = TransferManifest(
        PACKAGE,
        VERSION,
        manifest.source_sha,
        records,
        manifest.source_epoch,
    )
    (transfer / MANIFEST_NAME).write_text(json.dumps(_manifest_payload(hostile)), encoding="utf-8")
    validate_transfer(
        transfer_dir=transfer,
        expected_package=PACKAGE,
        expected_version=VERSION,
        expected_source_sha=manifest.source_sha,
    )
    with pytest.raises(ReleaseError, match="trusted|differs"):
        validate_archive_source_binding(transfer_dir=transfer, manifest=hostile, source_root=repo)


def _rewrite_wheel_record(members: dict[str, bytes]) -> None:
    record = "netbox_sdk-0.0.11.dist-info/RECORD"
    members.pop(record, None)
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    for name, payload in members.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).rstrip(b"=").decode()
        writer.writerow((name, f"sha256={digest}", len(payload)))
    writer.writerow((record, "", ""))
    members[record] = output.getvalue().encode()


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        (b"Metadata-Version: 2.4", b"Metadata-Version: 2.3"),
        (
            b"Author-email: Release Author <author@example.invalid>",
            b"Author-email: Hostile <hostile@example.invalid>",
        ),
        (
            b"Maintainer-email: Release Maintainer <maintainer@example.invalid>",
            b"Maintainer-email: Hostile <hostile@example.invalid>",
        ),
        (b"Keywords: fixture,release", b"Keywords: hostile"),
        (b"Classifier: Typing :: Typed", b"Classifier: Private :: Hostile"),
        (
            b"Project-URL: Homepage, https://example.invalid/project",
            b"Project-URL: Homepage, https://hostile.invalid/project",
        ),
        (b"Description-Content-Type: text/markdown", b"Description-Content-Type: text/html"),
        (b"\n\nfixture\n", b"\n\nhostile\n"),
    ],
)
@pytest.mark.parametrize("metadata_location", ["wheel", "sdist-root", "sdist-egg"])
def test_all_core_metadata_and_readme_copies_are_source_authoritative(
    tmp_path: Path,
    metadata_location: str,
    original: bytes,
    replacement: bytes,
) -> None:
    transfer, manifest, repo = _transfer(tmp_path)
    if metadata_location == "wheel":
        members = _wheel_members(repo)
        metadata_name = "netbox_sdk-0.0.11.dist-info/METADATA"
        members[metadata_name] = members[metadata_name].replace(original, replacement, 1)
        _rewrite_wheel_record(members)
        _write_wheel(transfer / WHEEL, members)
    else:
        members = _sdist_members(repo)
        metadata_name = (
            "PKG-INFO" if metadata_location == "sdist-root" else "netbox_sdk.egg-info/PKG-INFO"
        )
        members[metadata_name] = members[metadata_name].replace(original, replacement, 1)
        _write_sdist(transfer / SDIST, members)
    records = tuple(
        ArtifactRecord(
            path.name,
            path.stat().st_size,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in (transfer / WHEEL, transfer / SDIST)
    )
    mutated = TransferManifest(
        PACKAGE,
        VERSION,
        manifest.source_sha,
        records,
        manifest.source_epoch,
    )
    with pytest.raises(ReleaseError, match="metadata"):
        validate_archive_source_binding(
            transfer_dir=transfer,
            manifest=mutated,
            source_root=repo,
        )


@pytest.mark.parametrize(
    "injected_header",
    [
        b"Author: Hostile Builder\n",
        b"License: permissive-ish\n",
        b"X-Builder-Directive: run-this\n",
        b"Summary: Duplicate summary\n",
    ],
)
@pytest.mark.parametrize("metadata_location", ["wheel", "sdist-root", "sdist-egg"])
def test_complete_metadata_header_multimap_rejects_injected_and_duplicate_headers(
    tmp_path: Path,
    metadata_location: str,
    injected_header: bytes,
) -> None:
    transfer, manifest, repo = _transfer(tmp_path)
    if metadata_location == "wheel":
        members = _wheel_members(repo)
        metadata_name = "netbox_sdk-0.0.11.dist-info/METADATA"
        members[metadata_name] = members[metadata_name].replace(
            b"\n\n", b"\n" + injected_header + b"\n", 1
        )
        _rewrite_wheel_record(members)
        _write_wheel(transfer / WHEEL, members)
    else:
        members = _sdist_members(repo)
        metadata_name = (
            "PKG-INFO" if metadata_location == "sdist-root" else "netbox_sdk.egg-info/PKG-INFO"
        )
        members[metadata_name] = members[metadata_name].replace(
            b"\n\n", b"\n" + injected_header + b"\n", 1
        )
        _write_sdist(transfer / SDIST, members)
    mutated = _rewrite_transfer_manifest(transfer, manifest)
    with pytest.raises(ReleaseError, match="metadata"):
        validate_archive_source_binding(
            transfer_dir=transfer,
            manifest=mutated,
            source_root=repo,
        )


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        (b"Wheel-Version: 1.0\n", b"Wheel-Version: 99.0\n"),
        (
            b"Wheel-Version: 1.0\n",
            b"Wheel-Version: 1.0\nX-Builder-Directive: untrusted\n",
        ),
        (
            b"Generator: setuptools (80.9.0)\n",
            b"Generator: setuptools (80.9.0)\nGenerator: setuptools (80.9.0)\n",
        ),
        (b"Generator: setuptools (80.9.0)\n", b"Generator: setuptools (81.0.0)\n"),
        (b"\n\n", b"\n\nuntrusted-wheel-body\n"),
    ],
)
def test_exact_wheel_header_multimap_rejects_untrusted_generated_content(
    tmp_path: Path,
    original: bytes,
    replacement: bytes,
) -> None:
    transfer, manifest, repo = _transfer(tmp_path)
    members = _wheel_members(repo)
    wheel_metadata = "netbox_sdk-0.0.11.dist-info/WHEEL"
    members[wheel_metadata] = members[wheel_metadata].replace(original, replacement, 1)
    _rewrite_wheel_record(members)
    _write_wheel(transfer / WHEEL, members)
    (transfer / MANIFEST_NAME).unlink()
    normalize_build(
        dist_dir=transfer,
        package=PACKAGE,
        version=VERSION,
        source_epoch=manifest.source_epoch,
    )
    mutated = _rewrite_transfer_manifest(transfer, manifest)
    with pytest.raises(ReleaseError, match="exact trusted header set"):
        seal_transfer(
            transfer_dir=transfer,
            sealed_dir=tmp_path / "sealed",
            source_root=repo,
            expected_package=PACKAGE,
            expected_version=VERSION,
            expected_source_sha=mutated.source_sha,
            expected_source_epoch=mutated.source_epoch,
        )
    assert not (tmp_path / "sealed").exists()


@pytest.mark.parametrize("directory_mutation", ["extra", "missing"])
def test_exact_sdist_directory_set_rejects_untrusted_or_missing_members(
    tmp_path: Path,
    directory_mutation: str,
) -> None:
    transfer, manifest, repo = _transfer(tmp_path)
    members = _sdist_members(repo)
    directories = _sdist_directories(members)
    if directory_mutation == "extra":
        directories.add("untrusted-empty-directory")
    else:
        directories.remove("demo")
    _write_sdist(transfer / SDIST, members, directories=directories)
    (transfer / MANIFEST_NAME).unlink()
    normalize_build(
        dist_dir=transfer,
        package=PACKAGE,
        version=VERSION,
        source_epoch=manifest.source_epoch,
    )
    mutated = _rewrite_transfer_manifest(transfer, manifest)
    with pytest.raises(ReleaseError, match="exact trusted-source member set"):
        seal_transfer(
            transfer_dir=transfer,
            sealed_dir=tmp_path / "sealed",
            source_root=repo,
            expected_package=PACKAGE,
            expected_version=VERSION,
            expected_source_sha=mutated.source_sha,
            expected_source_epoch=mutated.source_epoch,
        )
    assert not (tmp_path / "sealed").exists()


def test_wheel_record_rejects_unbound_or_mismatched_members() -> None:
    with pytest.raises(ReleaseError, match="exact member set"):
        _validate_wheel_record(
            record_bytes=b"a,sha256=bad,1\n",
            member_bytes={"a": b"x", "extra": b"y"},
            record_name="record",
        )


def _manifest() -> TransferManifest:
    return TransferManifest(
        PACKAGE,
        VERSION,
        SOURCE_SHA,
        (ArtifactRecord(WHEEL, 5, "1" * 64), ArtifactRecord(SDIST, 5, "2" * 64)),
        SOURCE_EPOCH,
    )


def test_credential_free_validation_creates_a_private_exact_seal(tmp_path: Path) -> None:
    transfer, manifest, repo = _transfer(tmp_path)
    sealed = tmp_path / "sealed"
    incoming = {name: (transfer / name).read_bytes() for name in (WHEEL, SDIST, MANIFEST_NAME)}
    assert (
        seal_transfer(
            transfer_dir=transfer,
            sealed_dir=sealed,
            source_root=repo,
            expected_package=PACKAGE,
            expected_version=VERSION,
            expected_source_sha=manifest.source_sha,
            expected_source_epoch=manifest.source_epoch,
        )
        == manifest
    )
    assert {name: (transfer / name).read_bytes() for name in incoming} == incoming
    assert {path.name for path in sealed.iterdir()} == {SEAL_NAME, WHEEL, SDIST}
    assert stat.S_IMODE(sealed.stat().st_mode) == 0o500
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o400 for path in sealed.iterdir())
    assert (
        validate_seal(
            sealed_dir=sealed,
            expected_package=PACKAGE,
            expected_version=VERSION,
            expected_source_sha=manifest.source_sha,
            expected_source_epoch=manifest.source_epoch,
        )
        == manifest
    )

    sealed.chmod(0o700)
    for path in sealed.iterdir():
        path.chmod(0o600)
    assert (
        harden_downloaded_seal(
            sealed_dir=sealed,
            expected_package=PACKAGE,
            expected_version=VERSION,
            expected_source_sha=manifest.source_sha,
            expected_source_epoch=manifest.source_epoch,
        )
        == manifest
    )

    artifact = sealed / WHEEL
    artifact.chmod(0o600)
    artifact.write_bytes(artifact.read_bytes() + b"hostile")
    artifact.chmod(0o400)
    with pytest.raises(ReleaseError, match="does not match"):
        validate_seal(
            sealed_dir=sealed,
            expected_package=PACKAGE,
            expected_version=VERSION,
            expected_source_sha=manifest.source_sha,
            expected_source_epoch=manifest.source_epoch,
        )


def test_token_command_uses_only_small_seal_validation_and_registry_operations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transfer, manifest, repo = _transfer(tmp_path)
    sealed = tmp_path / "sealed"
    seal_transfer(
        transfer_dir=transfer,
        sealed_dir=sealed,
        source_root=repo,
        expected_package=PACKAGE,
        expected_version=VERSION,
        expected_source_sha=manifest.source_sha,
        expected_source_epoch=manifest.source_epoch,
    )

    def forbidden(*args: object, **kwargs: object) -> None:
        del args, kwargs
        pytest.fail("complex source/archive parser ran while the package token was live")

    monkeypatch.setattr("scripts.gitea_release.validate_transfer", forbidden)
    monkeypatch.setattr("scripts.gitea_release.validate_trusted_source_checkout", forbidden)
    monkeypatch.setattr("scripts.gitea_release.validate_archive_source_binding", forbidden)

    class FakeClient:
        origin = "https://packages.example.invalid"

        def __init__(self, **kwargs: object) -> None:
            assert kwargs["token"] == "ephemeral-secret"

        def remaining(self) -> float:
            return 10.0

    class FakeRegistry:
        def __init__(self, **kwargs: object) -> None:
            assert isinstance(kwargs["client"], FakeClient)

    validations: list[bool] = []

    def fake_reconcile(**kwargs: object) -> str:
        assert kwargs["manifest"] == manifest
        callback = kwargs["revalidate_seal"]
        assert callable(callback)
        callback()
        validations.append(True)
        return "published exact"

    monkeypatch.setattr("scripts.gitea_release.BoundedHttpClient", FakeClient)
    monkeypatch.setattr("scripts.gitea_release.GiteaRegistry", FakeRegistry)
    monkeypatch.setattr("scripts.gitea_release.reconcile_publication", fake_reconcile)
    monkeypatch.setenv("GITEA_TOKEN", "ephemeral-secret")
    args = SimpleNamespace(
        token_env="GITEA_TOKEN",
        sealed_dir=sealed,
        package=PACKAGE,
        version=VERSION,
        source_sha=manifest.source_sha,
        source_epoch=manifest.source_epoch,
        server_url="https://packages.example.invalid",
        deadline_seconds=180.0,
        request_timeout=15.0,
        owner="emersonfelipesp",
        repository="netbox-sdk",
        username="emersonfelipesp",
        python=Path("/trusted/python"),
    )
    assert _main_publish(args) == 0
    assert validations == [True]


def test_twine_receives_only_the_minimal_allowlisted_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_run(command: list[str], **kwargs: object) -> SimpleNamespace:
        captured["command"] = command
        captured.update(kwargs)
        return SimpleNamespace(returncode=0)

    monkeypatch.setenv("HOSTILE_PARENT_VALUE", "must-not-flow")
    monkeypatch.setattr("scripts.gitea_release.subprocess.run", fake_run)
    _run_twine_upload(
        python=Path("/trusted/python"),
        server_url="https://packages.example.invalid",
        owner="emersonfelipesp",
        username="emersonfelipesp",
        token="ephemeral-secret",
        artifact_paths=(tmp_path / WHEEL, tmp_path / SDIST),
        timeout=10,
    )
    assert captured["env"] == {
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
        "TWINE_NON_INTERACTIVE": "1",
        "TWINE_PASSWORD": "ephemeral-secret",
        "TWINE_USERNAME": "emersonfelipesp",
    }
    assert "ephemeral-secret" not in " ".join(captured["command"])


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ((ArtifactRecord(WHEEL, 5, "1" * 64),), "partially"),
        (
            (
                ArtifactRecord(WHEEL, 5, "1" * 64),
                ArtifactRecord(SDIST, 5, "2" * 64),
                ArtifactRecord("extra.whl", 1, "3" * 64),
            ),
            "extra",
        ),
        (
            (ArtifactRecord(WHEEL, 6, "1" * 64), ArtifactRecord(SDIST, 5, "2" * 64)),
            "mismatch",
        ),
    ],
)
def test_remote_partial_extra_and_mismatch_fail_closed(
    rows: tuple[ArtifactRecord, ...], message: str
) -> None:
    with pytest.raises(ReleaseError, match=message):
        classify_remote_state(RemoteState(True, "emersonfelipesp/netbox-sdk", rows), _manifest())


class _Registry:
    expected_repository = "emersonfelipesp/netbox-sdk"

    def __init__(self, states: list[RemoteState], *, link_error: bool = False) -> None:
        self.states = states
        self.link_error = link_error
        self.link_calls = 0

    def inspect(self, manifest: TransferManifest) -> RemoteState:
        del manifest
        return self.states.pop(0)

    def link(self, manifest: TransferManifest) -> None:
        del manifest
        self.link_calls += 1
        if self.link_error:
            raise OSError("ambiguous")


def _state(*, exists: bool = True, repository: str | None = None) -> RemoteState:
    return RemoteState(exists, repository, _manifest().artifacts if exists else ())


@pytest.mark.parametrize("version", ["0.0.11rc1", "0.0.11", "0.0.11.post1"])
def test_existing_version_fails_closed_without_upload(version: str) -> None:
    manifest = _manifest()
    manifest = TransferManifest(
        manifest.package,
        version,
        manifest.source_sha,
        manifest.artifacts,
        manifest.source_epoch,
    )
    registry = _Registry([_state(repository="emersonfelipesp/netbox-sdk")])
    uploads: list[bool] = []
    with pytest.raises(ReleaseError, match="already exists"):
        reconcile_publication(
            manifest=manifest,
            registry=registry,
            upload=lambda: uploads.append(True),
            revalidate_seal=lambda: None,
        )
    assert uploads == []
    assert registry.link_calls == 0


def test_wrong_repository_association_fails_before_upload() -> None:
    uploads: list[bool] = []
    with pytest.raises(ReleaseError, match="different repository"):
        reconcile_publication(
            manifest=_manifest(),
            registry=_Registry([_state(repository="other/repository")]),
            upload=lambda: uploads.append(True),
            revalidate_seal=lambda: None,
        )
    assert uploads == []


class _RouteClient:
    def __init__(self, manifest: TransferManifest) -> None:
        self.manifest = manifest
        self.paths: list[tuple[str, str]] = []

    def request_json(self, *, path: str, allow_not_found: bool = False) -> object:
        del allow_not_found
        self.paths.append(("GET", path))
        if path.endswith("/files"):
            return [
                {"name": row.name, "size": row.size, "sha256": row.sha256}
                for row in self.manifest.artifacts
            ]
        return {
            "type": "pypi",
            "name": PACKAGE,
            "version": VERSION,
            "repository": {"full_name": "emersonfelipesp/netbox-sdk"},
        }

    def request_bytes(self, *, method: str, path: str, maximum: int) -> bytes:
        self.paths.append((method, path))
        record = next(row for row in self.manifest.artifacts if path.endswith(row.name))
        payload = b"wheel" if record.name == WHEEL else b"sdist"
        assert len(payload) <= maximum
        return payload

    def post_empty(self, *, path: str) -> None:
        self.paths.append(("POST", path))


def test_registry_uses_exact_gitea_routes_and_downloads_remote_content() -> None:
    manifest = TransferManifest(
        PACKAGE,
        VERSION,
        SOURCE_SHA,
        tuple(
            ArtifactRecord(name, len(payload), hashlib.sha256(payload).hexdigest())
            for name, payload in ((WHEEL, b"wheel"), (SDIST, b"sdist"))
        ),
        SOURCE_EPOCH,
    )
    client = _RouteClient(manifest)
    registry = GiteaRegistry(client=client, owner="emersonfelipesp", repository="netbox-sdk")
    assert classify_remote_state(registry.inspect(manifest), manifest) == "exact"
    registry.link(manifest)
    assert client.paths == [
        ("GET", "/api/v1/packages/emersonfelipesp/pypi/netbox-sdk/0.0.11"),
        ("GET", "/api/v1/packages/emersonfelipesp/pypi/netbox-sdk/0.0.11/files"),
        (
            "GET",
            "/api/packages/emersonfelipesp/pypi/files/netbox-sdk/0.0.11/"
            "netbox_sdk-0.0.11-py3-none-any.whl",
        ),
        (
            "GET",
            "/api/packages/emersonfelipesp/pypi/files/netbox-sdk/0.0.11/netbox_sdk-0.0.11.tar.gz",
        ),
        ("POST", "/api/v1/packages/emersonfelipesp/pypi/netbox-sdk/-/link/netbox-sdk"),
    ]


@pytest.mark.parametrize("upload_raises", [False, True])
def test_absent_upload_recovers_only_to_exact_state_and_revalidates(
    upload_raises: bool,
) -> None:
    registry = _Registry(
        [_state(exists=False), _state(), _state(repository="emersonfelipesp/netbox-sdk")]
    )
    validations: list[bool] = []

    def upload() -> None:
        if upload_raises:
            raise OSError("ambiguous")

    assert (
        reconcile_publication(
            manifest=_manifest(),
            registry=registry,
            upload=upload,
            revalidate_seal=lambda: validations.append(True),
        )
        == "published exact"
    )
    assert registry.link_calls == 1
    assert len(validations) == 3


def test_ambiguous_association_post_recovers_with_get_first_exact_state() -> None:
    registry = _Registry(
        [
            _state(exists=False),
            _state(),
            _state(repository="emersonfelipesp/netbox-sdk"),
            _state(repository="emersonfelipesp/netbox-sdk"),
        ],
        link_error=True,
    )
    assert (
        reconcile_publication(
            manifest=_manifest(),
            registry=registry,
            upload=lambda: None,
            revalidate_seal=lambda: None,
        )
        == "published exact"
    )


class _Socket:
    def __init__(self) -> None:
        self.timeout = 0.0
        self.timeouts: list[float] = []

    def settimeout(self, value: float) -> None:
        self.timeout = value
        self.timeouts.append(value)


class _Response:
    def __init__(
        self,
        *,
        status: int = 200,
        chunks: list[bytes] | None = None,
        length: str | None = None,
        delay: float = 0,
        clock: list[float] | None = None,
        sock: _Socket | None = None,
    ) -> None:
        self.status = status
        self.chunks = chunks or []
        self.length = length
        self.delay = delay
        self.clock = clock
        self.sock = sock

    def getheader(self, name: str) -> str | None:
        return self.length if name == "Content-Length" else None

    def read(self, maximum: int) -> bytes:
        del maximum
        if self.delay and self.clock is not None and self.sock is not None:
            if self.delay > self.sock.timeout:
                self.clock[0] += self.sock.timeout
                raise TimeoutError
            self.clock[0] += self.delay
        return self.chunks.pop(0) if self.chunks else b""


class _Connection:
    def __init__(self, response_factory: Callable[[_Socket], _Response]) -> None:
        self.sock = _Socket()
        self.response = response_factory(self.sock)
        self.headers: dict[str, str] = {}

    def request(self, method: str, url: str, body: bytes | None, headers: dict[str, str]) -> None:
        del method, url, body
        self.headers = headers

    def getresponse(self) -> _Response:
        return self.response

    def close(self) -> None:
        pass


def test_http_client_enforces_a_shrinking_whole_operation_deadline() -> None:
    clock = [0.0]
    connection = _Connection(
        lambda sock: _Response(
            chunks=[b"a"] * 5,
            delay=1.1,
            clock=clock,
            sock=sock,
        )
    )
    client = BoundedHttpClient(
        server_url="https://packages.example.invalid",
        token="secret-value",
        deadline_seconds=3,
        request_timeout=2,
        connection_factory=lambda host, timeout: connection,
        clock=lambda: clock[0],
    )
    with pytest.raises(ReleaseError, match="failed or timed out") as exc_info:
        client.request_bytes(method="GET", path="/bounded", maximum=10)
    assert clock[0] == pytest.approx(3)
    assert connection.sock.timeouts == pytest.approx([2, 1.9, 0.8])
    assert "secret-value" not in str(exc_info.value)


@pytest.mark.parametrize(
    "response",
    [_Response(status=302), _Response(length="100", chunks=[b"x"])],
)
def test_http_client_refuses_redirects_and_oversized_bodies(response: _Response) -> None:
    connection = _Connection(lambda sock: response)
    client = BoundedHttpClient(
        server_url="https://packages.example.invalid",
        token="secret-value",
        deadline_seconds=3,
        connection_factory=lambda host, timeout: connection,
    )
    with pytest.raises(ReleaseError):
        client.request_bytes(method="GET", path="/bounded", maximum=10)


def test_gitea_tag_policy_and_validated_action_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = "0.0.11rc4"
    release = validate_gitea_release_tag(event_name="push", ref_name=f"v{version}", version=version)
    assert release.kind == "candidate"
    for invalid in ("v0.0.11rc1", version, f"v{VERSION}"):
        with pytest.raises(RuntimeError):
            validate_gitea_release_tag(event_name="push", ref_name=invalid, version=version)
    with pytest.raises(RuntimeError, match="Unsupported"):
        validate_gitea_release_tag(
            event_name="workflow_dispatch", ref_name=f"v{version}", version=version
        )
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    project_version = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    expected_kind = classify_release_version(project_version).kind
    assert _main_validate_tag(SimpleNamespace(event_name="push", tag=f"v{project_version}")) == 0
    assert output.read_text() == f"release_kind={expected_kind}\ntag=v{project_version}\n"


@pytest.mark.parametrize(
    ("version", "kind"),
    [
        ("0.0.0rc0", "candidate"),
        ("1.2.3rc12", "candidate"),
        ("0.0.0", "final"),
        ("1.2.3", "final"),
        ("0.0.0.post0", "post"),
        ("1.2.3.post12", "post"),
    ],
)
def test_gitea_release_tag_classifies_exact_supported_shapes(version: str, kind: str) -> None:
    release = validate_gitea_release_tag(
        event_name="push",
        ref_name=f"v{version}",
        version=version,
    )
    assert release.kind == kind


@pytest.mark.parametrize(
    "version",
    [
        "01.2.3",
        "1.02.3",
        "1.2.03",
        "1.2.3rc01",
        "1.2.3.post01",
        "1.2",
        "1.2.3.4",
        "1!1.2.3",
        "1.2.3a1",
        "1.2.3b1",
        "1.2.3.dev1",
        "1.2.3+local",
        "1.2.3rc1.post1",
    ],
)
def test_gitea_release_tag_rejects_versions_outside_three_exact_shapes(version: str) -> None:
    with pytest.raises(RuntimeError, match="canonical X.Y.Z"):
        validate_gitea_release_tag(
            event_name="push",
            ref_name=f"v{version}",
            version=version,
        )


def _private_policy_repository(tmp_path: Path, version: str) -> tuple[Path, str, str, str]:
    repo = tmp_path / "policy-repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Release Test")
    _git(repo, "config", "user.email", "release@example.invalid")
    (repo / "pyproject.toml").write_text(
        f'[project]\nname = "netbox-sdk"\nversion = "{version}"\n',
        encoding="utf-8",
    )
    release_commit = _commit(repo)
    release_tag = f"v{version}"
    _git(repo, "tag", "-a", release_tag, "-m", f"Release {release_tag}")
    _git(repo, "tag", "-a", "v0.0.10", "-m", "Immutable release")
    immutable_object = _git(repo, "rev-parse", "v0.0.10")
    immutable_commit = _git(repo, "rev-parse", "v0.0.10^{commit}")
    return repo, release_commit, immutable_object, immutable_commit


@pytest.mark.parametrize("version", ["1.2.3", "1.2.3.post1"])
def test_final_and_post_policy_requires_annotated_tag_at_exact_main(
    tmp_path: Path,
    version: str,
) -> None:
    repo, release_commit, immutable_object, immutable_commit = _private_policy_repository(
        tmp_path, version
    )
    arguments = {
        "event_name": "push",
        "tag": f"v{version}",
        "tag_ref": f"v{version}",
        "canonical_main_ref": "main",
        "immutable_tag_ref": "v0.0.10",
        "immutable_tag_object": immutable_object,
        "immutable_tag_commit": immutable_commit,
        "repo": repo,
    }
    package, actual_version, source_sha, _source_epoch = validate_release_policy(**arguments)
    assert (package, actual_version, source_sha) == ("netbox-sdk", version, release_commit)

    # A tag on an older main commit that still declares the same version must not
    # publish a stale tree once canonical main has advanced.
    (repo / "after-release").write_text("reviewed main advance\n", encoding="utf-8")
    _commit(repo)
    with pytest.raises(RuntimeError, match="must equal the explicitly fetched canonical main"):
        validate_release_policy(**arguments)


def test_final_policy_rejects_lightweight_tag_and_commit_off_main(tmp_path: Path) -> None:
    repo, base, immutable_object, immutable_commit = _private_policy_repository(tmp_path, "1.2.3")
    _git(repo, "tag", "-d", "v1.2.3")
    _git(repo, "tag", "v1.2.3")
    arguments = {
        "event_name": "push",
        "tag": "v1.2.3",
        "tag_ref": "v1.2.3",
        "canonical_main_ref": "main",
        "immutable_tag_ref": "v0.0.10",
        "immutable_tag_object": immutable_object,
        "immutable_tag_commit": immutable_commit,
        "repo": repo,
    }
    with pytest.raises(ReleaseError, match="annotated tag"):
        validate_release_policy(**arguments)

    _git(repo, "tag", "-d", "v1.2.3")
    (repo / "main-only").write_text("main\n", encoding="utf-8")
    _commit(repo)
    _git(repo, "checkout", "-b", "off-main", base)
    (repo / "off-main").write_text("topic\n", encoding="utf-8")
    _commit(repo)
    _git(repo, "tag", "-a", "v1.2.3", "-m", "Off-main release")
    _git(repo, "checkout", "main")
    with pytest.raises(RuntimeError, match="Git validation failed"):
        validate_release_policy(**arguments)


def _tag_protection_evidence() -> list[dict[str, object]]:
    return [
        {
            "id": 7,
            "name_pattern": "v*",
            "whitelist_usernames": ["emersonfelipesp"],
            "whitelist_teams": [],
            "created_at": "2026-08-12T00:00:00Z",
            "updated_at": "2026-08-12T00:00:00Z",
        }
    ]


def test_repository_release_tag_policy_requires_exact_server_evidence(tmp_path: Path) -> None:
    policy = Path(".gitea/release-tag-policy.json")
    evidence_file = tmp_path / "tag-protections.json"
    evidence_file.write_text(json.dumps(_tag_protection_evidence()), encoding="utf-8")
    validate_release_tag_protection(policy_file=policy, evidence_file=evidence_file)
    command = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.gitea_release",
            "validate-tag-protection",
            "--policy-file",
            str(policy),
            "--evidence-file",
            str(evidence_file),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert command.returncode == 0, command.stderr
    assert "matches repository policy" in command.stdout

    mutations: tuple[Callable[[list[dict[str, object]]], None], ...] = (
        lambda rows: rows[0].__setitem__("name_pattern", "v*rc*"),
        lambda rows: rows[0].__setitem__("whitelist_usernames", []),
        lambda rows: rows[0].__setitem__(
            "whitelist_usernames", ["emersonfelipesp", "another-user"]
        ),
        lambda rows: rows[0].__setitem__("whitelist_teams", ["release-team"]),
        lambda rows: rows.append(dict(rows[0], id=8, name_pattern="v0.*")),
        lambda rows: rows[0].__setitem__("unexpected", True),
    )
    for mutate in mutations:
        evidence = _tag_protection_evidence()
        mutate(evidence)
        evidence_file.write_text(json.dumps(evidence), encoding="utf-8")
        with pytest.raises(ReleaseError, match="release-tag|Release-tag|Server-side"):
            validate_release_tag_protection(policy_file=policy, evidence_file=evidence_file)

    policy_data = json.loads(policy.read_text(encoding="utf-8"))
    policy_data["required_rule"]["name_pattern"] = "v*rc*"
    altered_policy = tmp_path / "policy.json"
    altered_policy.write_text(json.dumps(policy_data), encoding="utf-8")
    evidence_file.write_text(json.dumps(_tag_protection_evidence()), encoding="utf-8")
    with pytest.raises(ReleaseError, match="policy"):
        validate_release_tag_protection(
            policy_file=altered_policy,
            evidence_file=evidence_file,
        )


def test_publisher_helper_import_depends_on_exact_tool_root_layout(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    tool_root = workspace / "publisher-tool"
    workspace.mkdir()
    shutil.copytree(Path("scripts"), tool_root / "scripts")
    environment = {
        key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTHONHOME"}
    }
    command = [sys.executable, "-m", "scripts.gitea_release", "--help"]
    outside = subprocess.run(
        command,
        cwd=workspace,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert outside.returncode != 0
    assert "No module named 'scripts'" in outside.stderr
    inside = subprocess.run(
        command,
        cwd=tool_root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert inside.returncode == 0, inside.stderr


def test_release_source_must_equal_canonical_main(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Release Test")
    _git(repo, "config", "user.email", "release@example.invalid")
    (repo / "file").write_text("one")
    first = _commit(repo)
    assert (
        validate_exact_canonical_source(candidate_ref=first, canonical_main_ref=first, repo=repo)
        == first
    )
    (repo / "file").write_text("two")
    second = _commit(repo)
    with pytest.raises(RuntimeError, match="must equal"):
        validate_exact_canonical_source(candidate_ref=first, canonical_main_ref=second, repo=repo)


def _publish_server_urls(run: str) -> list[str]:
    urls: list[str] = []
    tokens = run.split()
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "--server-url":
            assert index + 1 < len(tokens)
            urls.append(tokens[index + 1].strip('"'))
            index += 2
            continue
        if token.startswith("--server-url="):
            urls.append(token.split("=", 1)[1].strip('"'))
        index += 1
    return urls


def _assert_workflow_required_text(text: str) -> None:
    """Validate required text without weakening the contract."""
    required = (
        '      - "v[0-9]+.[0-9]+.[0-9]+rc[0-9]+"',
        '      - "v[0-9]+.[0-9]+.[0-9]+"',
        '      - "v[0-9]+.[0-9]+.[0-9]+.post[0-9]+"',
        "group: private-package-${{ github.repository }}-netbox-sdk-${{ github.ref }}",
        "runs-on: ci-untrusted-python312",
        "contents: read",
        "packages: read",
        "--no-isolation",
        "--locked --only-group publish --no-install-project",
        "uv 0.11.28 (x86_64-unknown-linux-gnu)",
        "3.13.14",
        "for BUILD_ID in a b",
        'SOURCE_DATE_EPOCH="$SOURCE_EPOCH" PYTHONHASHSEED=0',
        "normalize-build",
        "compare-builds",
        "seal-transfer",
        '--sealed-dir "$PUBLISH_ROOT/sealed"',
        "timeout-minutes: 5",
        "actions/upload-artifact@c6a3b2bd78b3985e4b2f15397fec357f0fd808de",
        "actions/download-artifact@ad191675b41f6a5b46da9a048cb6893812da158b",
        "https://github.com/astral-sh/uv/releases/download/0.11.28/uv-x86_64-unknown-linux-gnu.tar.gz",
        "e490a6464492183c5d4534a5527fb4440f7f2bb2f228162ad7e4afe076dc0224",
        "sha256sum --check --strict",
        "uv-x86_64-unknown-linux-gnu/uv",
        "UV_BIN=%s",
        "UV_PYTHON_INSTALL_DIR=%s",
        'case "$(readlink -f "$PUBLISH_ROOT/venv/bin/python")" in',
        "https://git.nmulti.cloud/emersonfelipesp/netbox-sdk.git",
        '--server-url "https://git.nmulti.cloud"',
        "GITEA_TOKEN: ${{ secrets.PACKAGE_WRITE_TOKEN }}",
        'test "$VERIFIED_SOURCE_SHA" = "$EVENT_SOURCE_SHA"',
        'cd "$TOOL_ROOT"',
    )
    assert all(value in text for value in required)


def _assert_workflow_bootstrap_pins(text: str) -> None:
    """Validate bootstrap pins without weakening the contract."""
    assert text.count('>> "$GITHUB_ENV"') == 6
    assert (
        text.count(
            "https://github.com/astral-sh/uv/releases/download/0.11.28/uv-x86_64-unknown-linux-gnu.tar.gz"
        )
        == 3
    )
    assert text.count("e490a6464492183c5d4534a5527fb4440f7f2bb2f228162ad7e4afe076dc0224") == 3
    assert text.count("sha256sum --check --strict") == 5
    assert text.count("uv-x86_64-unknown-linux-gnu/uv") == 3
    assert text.count("UV_BIN=%s") == 3
    assert text.count("while IFS='=' read -r VARIABLE _; do") == 6


def _assert_workflow_tool_isolation(text: str) -> None:
    """Validate tool isolation without weakening the contract."""
    assert text.count('case "$VARIABLE" in UV_*) unset "$VARIABLE" ;; esac') == 6
    assert text.count("--no-config") == 6
    assert text.count("--cache-dir") == 6
    assert text.count("--managed-python") == 6
    assert text.count("--no-bin") == 3
    assert text.count("--no-python-downloads") == 3
    assert text.count('--install-dir "$BOOTSTRAP_PYTHON_ROOT"') == 3
    assert text.count('UV_PYTHON_INSTALL_DIR="$MANAGED_PYTHON_ROOT"') == 3


def _assert_workflow_token_and_runner_text(text: str) -> None:
    """Validate token and runner text without weakening the contract."""
    assert text.count("${{ github.token }}") == 0
    assert "${{ github.server_url }}" not in text
    assert text.count("${{ secrets.PACKAGE_WRITE_TOKEN }}") == 1
    assert text.count('"$MANAGED_PYTHON_ROOT"/*) ;;') == 3
    assert "UV_MANAGED_PYTHON" not in text
    assert "--depth=1" not in text
    assert text.count("runs-on: ci-untrusted-python312") == 1
    assert "runs-on: mirror-host" not in text


def _assert_workflow_tool_identity_and_permissions(text: str) -> None:
    """Validate tool identity and permissions without weakening the contract."""
    exact_uv_guard = 'test "$("$PUBLISHER_UV" --version)" = "uv 0.11.28 (x86_64-unknown-linux-gnu)"'
    assert sum(line.strip() == exact_uv_guard for line in text.splitlines()) == 3
    assert text.count("contents: read") == 4
    assert text.count("packages: write") == 0
    assert text.count("packages: read") == 1
    assert "astral-sh/setup-uv@" not in text
    assert "RUNNER_TOOL_CACHE" not in text
    assert "github-token:" not in text
    assert "workflow_dispatch:" not in text
    assert "pull_request:" not in text and "release:" not in text


def _assert_workflow_credential_step_boundary(text: str) -> None:
    """Validate credential step boundary without weakening the contract."""
    concurrency = next(line for line in text.splitlines() if line.lstrip().startswith("group:"))
    assert "run_id" not in concurrency and "run_attempt" not in concurrency
    publish_step = text.index("- name: Publish the sealed exact package")
    seal_step = text.index(
        "- name: Validate source and create private publication seal without credentials"
    )
    assert publish_step > seal_step
    assert text.index("${{ secrets.PACKAGE_WRITE_TOKEN }}") > publish_step
    assert "${{ secrets.PACKAGE_WRITE_TOKEN }}" not in text[:publish_step]
    token_block = text[publish_step:]
    assert "--source-root" not in token_block
    assert "--transfer-dir" not in token_block


def _assert_workflow_artifact_action_pins(text: str) -> None:
    """Validate artifact action pins without weakening the contract."""
    for line in text.splitlines():
        if "uses:" in line:
            assert "@" in line and len(line.split("@", 1)[1].split()[0]) == 40
    assert "${{ inputs." not in text
    assert "upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02" not in text
    assert "download-artifact@fa0a91b85d4f404e444e00e005971372dc801d16" not in text
    assert "include-hidden-files:" not in text
    assert "compression-level:" not in text
    assert "overwrite:" not in text


def _assert_workflow_job_graph(text: str) -> None:
    """Validate job graph without weakening the contract."""
    parsed = yaml.load(text, Loader=yaml.BaseLoader)
    assert parsed["on"] == {"push": {"tags": PRIVATE_RELEASE_TAG_PATTERNS}}
    jobs = parsed["jobs"]
    assert set(jobs) == {"build-candidate", "verify-and-seal", "publish-candidate"}
    assert all("if" not in job for job in jobs.values())
    assert all("if" not in step for job in jobs.values() for step in job["steps"])
    assert jobs["build-candidate"]["permissions"] == {"contents": "read"}
    assert jobs["verify-and-seal"]["needs"] == "build-candidate"
    assert jobs["verify-and-seal"]["permissions"] == {"contents": "read"}
    assert jobs["publish-candidate"]["needs"] == "verify-and-seal"
    assert jobs["publish-candidate"]["permissions"] == {"contents": "read", "packages": "read"}


def _assert_workflow_artifact_handoffs(text: str) -> None:
    """Validate artifact handoffs without weakening the contract."""
    parsed = yaml.load(text, Loader=yaml.BaseLoader)
    jobs = parsed["jobs"]
    verify_job = str(jobs["verify-and-seal"])
    publisher_job = str(jobs["publish-candidate"])
    assert "seal-transfer" in verify_job and "GITEA_TOKEN" not in verify_job
    assert "netbox-sdk-private-seal" in verify_job
    assert "netbox-sdk-private-seal" in publisher_job
    assert "seal-transfer" not in publisher_job
    assert "validate_archive_source_binding" not in publisher_job
    assert "--source-root" not in publisher_job and "--transfer-dir" not in publisher_job
    assert publisher_job.count("${{ secrets.PACKAGE_WRITE_TOKEN }}") == 1


def _assert_workflow_publisher_fetch(text: str) -> None:
    """Validate publisher fetch without weakening the contract."""
    parsed = yaml.load(text, Loader=yaml.BaseLoader)
    jobs = parsed["jobs"]
    publisher_checkout = jobs["publish-candidate"]["steps"][0]
    assert publisher_checkout["env"] == {
        "EVENT_SOURCE_SHA": "${{ github.sha }}",
        "EVENT_TAG": "${{ github.ref_name }}",
        "TOOL_ROOT": "${{ github.workspace }}/publisher-tool-${{ github.run_id }}-${{ github.run_attempt }}",
    }
    assert "+refs/tags/${EVENT_TAG}:refs/release-policy/publisher-tag" in publisher_checkout["run"]
    assert 'git -C "$TOOL_ROOT" checkout --detach "$EVENT_SOURCE_SHA"' in publisher_checkout["run"]


def _assert_workflow_publisher_authority(text: str) -> None:
    """Validate publisher authority without weakening the contract."""
    parsed = yaml.load(text, Loader=yaml.BaseLoader)
    jobs = parsed["jobs"]
    authority = jobs["publish-candidate"]["steps"][1]
    assert authority["id"] == "authority"
    assert authority["env"] == {
        "EVENT_SOURCE_SHA": "${{ github.sha }}",
        "TOOL_ROOT": "${{ github.workspace }}/publisher-tool-${{ github.run_id }}-${{ github.run_attempt }}",
        "VERIFIED_SOURCE_SHA": "${{ needs.verify-and-seal.outputs.source_sha }}",
        "EXPECTED_SEAL_SHA256": "${{ needs.verify-and-seal.outputs.seal_sha256 }}",
    }
    assert 'test "$VERIFIED_SOURCE_SHA" = "$EVENT_SOURCE_SHA"' in authority["run"]
    assert 'git -C "$TOOL_ROOT" rev-parse HEAD' in authority["run"]
    assert 'git -C "$TOOL_ROOT" show -s --format=%ct "$EVENT_SOURCE_SHA"' in authority["run"]


def _assert_workflow_publisher_imports(text: str) -> None:
    """Validate publisher imports without weakening the contract."""
    parsed = yaml.load(text, Loader=yaml.BaseLoader)
    jobs = parsed["jobs"]
    authority = jobs["publish-candidate"]["steps"][1]
    final_steps = {
        step["name"]: step for step in jobs["publish-candidate"]["steps"] if "run" in step
    }
    for name in (
        "Restore and validate private seal permissions",
        "Publish the sealed exact package",
    ):
        step = final_steps[name]
        assert step["env"]["TOOL_ROOT"] == authority["env"]["TOOL_ROOT"]
        assert step["env"]["SOURCE_SHA"] == "${{ github.sha }}"
        assert step["env"]["SOURCE_EPOCH"] == "${{ steps.authority.outputs.source_epoch }}"
        assert 'cd "$TOOL_ROOT"' in step["run"]
        assert step["run"].index('cd "$TOOL_ROOT"') < step["run"].index("-m scripts.gitea_release")
    publish = final_steps["Publish the sealed exact package"]
    assert _publish_server_urls(publish["run"]) == ["https://git.nmulti.cloud"]


def _assert_workflow_verifier_imports(text: str) -> None:
    """Validate verifier imports without weakening the contract."""
    parsed = yaml.load(text, Loader=yaml.BaseLoader)
    jobs = parsed["jobs"]
    verify_script_steps = [
        step
        for step in jobs["verify-and-seal"]["steps"]
        if "run" in step and "-m scripts.gitea_release" in step["run"]
    ]
    assert verify_script_steps
    for step in verify_script_steps:
        assert 'cd "$SOURCE_ROOT"' in step["run"], step.get("name")
        assert step["run"].index('cd "$SOURCE_ROOT"') < step["run"].index(
            "-m scripts.gitea_release"
        ), step.get("name")


def _assert_workflow_guide_contract(text: str) -> None:
    """Keep all documented provenance and credential constraints aligned."""
    required = (
        "separate disposable, credential-free job",
        "A third disposable job",
        'cd "$SOURCE_ROOT"',
        "canonical-main squash SHA",
        "github.server_url",
        "built-in token remains\npackage-read-only",
        "`PACKAGE_WRITE_TOKEN` secret",
        "`release-builder`",
        "`release-publisher`",
    )
    for guide in ("AGENTS.md",):
        guide_text = Path(guide).read_text(encoding="utf-8")
        assert all(value in guide_text for value in required)
        assert "credential-free `mirror-host`" not in guide_text
        assert "receives the ephemeral job token" not in guide_text


def _assert_workflow_policy(text: str) -> None:
    """Validate each independent private publisher boundary."""
    _assert_trusted_publisher_policy(text)
    _assert_workflow_required_text(text)
    _assert_workflow_bootstrap_pins(text)
    _assert_workflow_tool_isolation(text)
    _assert_workflow_token_and_runner_text(text)
    _assert_workflow_tool_identity_and_permissions(text)
    _assert_workflow_credential_step_boundary(text)
    _assert_workflow_artifact_action_pins(text)
    _assert_workflow_job_graph(text)
    _assert_workflow_artifact_handoffs(text)
    _assert_workflow_publisher_fetch(text)
    _assert_workflow_publisher_authority(text)
    _assert_workflow_publisher_imports(text)
    _assert_workflow_verifier_imports(text)
    _assert_workflow_guide_contract(text)


def test_private_registry_workflow_security_contract_and_mutations() -> None:
    workflow = Path(".gitea/workflows/publish-package.yml").read_text(encoding="utf-8")
    _assert_workflow_policy(workflow)
    mutations = (
        ("  push:\n", "  workflow_dispatch:\n"),
        (
            '      - "v[0-9]+.[0-9]+.[0-9]+"',
            '      - "v*"',
        ),
        ("packages: read", "packages: write"),
        ("runs-on: ci-untrusted-python312", "runs-on: mirror-host"),
        (
            "https://github.com/astral-sh/uv/releases/download/0.11.28/uv-x86_64-unknown-linux-gnu.tar.gz",
            "https://github.com/astral-sh/uv/releases/download/0.11.29/uv-x86_64-unknown-linux-gnu.tar.gz",
        ),
        ("sha256sum --check --strict", "sha256sum --check"),
        ("UV_BIN=%s", "UV_UNTRUSTED_BIN=%s"),
        ("--no-config", "--config-file /tmp/poisoned.toml"),
        ("--managed-python", "--no-managed-python"),
        ("--no-python-downloads", "--python-downloads automatic"),
        (
            'case "$VARIABLE" in UV_*) unset "$VARIABLE" ;; esac',
            'case "$VARIABLE" in UV_SAFE_*) unset "$VARIABLE" ;; esac',
        ),
        ("--no-isolation", "--isolation"),
        (
            "uv 0.11.28 (x86_64-unknown-linux-gnu)",
            "uv 0.11.29 (x86_64-unknown-linux-gnu)",
        ),
        (
            "uv 0.11.28 (x86_64-unknown-linux-gnu)",
            "uv 0.11.28 (aarch64-unknown-linux-gnu)",
        ),
        (
            "uv 0.11.28 (x86_64-unknown-linux-gnu)",
            "uv 0.11.28 (x86_64-unknown-linux-gnu) compromised",
        ),
        ("@c6a3b2bd78b3985e4b2f15397fec357f0fd808de", "@v4"),
        ("@ad191675b41f6a5b46da9a048cb6893812da158b", "@v4"),
        (
            "group: private-package-${{ github.repository }}-netbox-sdk-${{ github.ref }}",
            "group: private-package-${{ github.run_id }}",
        ),
        ("for BUILD_ID in a b", "for BUILD_ID in a"),
        ("compare-builds", "compare_artifacts"),
        ("timeout-minutes: 5", "timeout-minutes-disabled: 5"),
        ("+refs/tags/${EVENT_TAG}:refs/release-policy/publisher-tag", "refs/heads/main"),
        (
            'test "$VERIFIED_SOURCE_SHA" = "$EVENT_SOURCE_SHA"',
            'test -n "$VERIFIED_SOURCE_SHA"',
        ),
        ('cd "$TOOL_ROOT"', 'cd "$PUBLISH_ROOT"'),
        (
            '          set -euo pipefail\n          cd "$SOURCE_ROOT"\n          "$PUBLISH_ROOT/venv/bin/python" -m scripts.gitea_release validate-tag',
            '          set -euo pipefail\n          "$PUBLISH_ROOT/venv/bin/python" -m scripts.gitea_release validate-tag',
        ),
        (
            '          set -euo pipefail\n          cd "$SOURCE_ROOT"\n          "$PUBLISH_ROOT/venv/bin/python" -m scripts.gitea_release seal-transfer',
            '          set -euo pipefail\n          "$PUBLISH_ROOT/venv/bin/python" -m scripts.gitea_release seal-transfer',
        ),
        (
            '--server-url "https://git.nmulti.cloud"',
            '--server-url "${{ github.server_url }}"',
        ),
        (
            '            --server-url "https://git.nmulti.cloud" \\\n            --owner emersonfelipesp',
            '            --server-url "https://git.nmulti.cloud" \\\n            --server-url "https://attacker.example" \\\n            --owner emersonfelipesp',
        ),
        (
            '            --server-url "https://git.nmulti.cloud" \\\n            --owner emersonfelipesp',
            '            --server-url "https://git.nmulti.cloud" \\\n            --server-url=https://attacker.example \\\n            --owner emersonfelipesp',
        ),
        (
            "SOURCE_SHA: ${{ github.sha }}",
            "SOURCE_SHA: ${{ needs.verify-and-seal.outputs.source_sha }}",
        ),
    )
    for old, new in mutations:
        mutated = workflow.replace(old, new, 1)
        with pytest.raises(AssertionError):
            _assert_workflow_policy(mutated)
    (seal_transfer,)
    (validate_seal,)


def test_publish_cli_rejects_duplicate_and_abbreviated_server_url() -> None:
    parser = _cli_parser()
    required = [
        "publish",
        "--sealed-dir",
        "sealed",
        "--package",
        "netbox-sdk",
        "--version",
        "0.0.12rc3",
        "--source-sha",
        "a" * 40,
        "--source-epoch",
        "1",
        "--server-url",
        "https://git.nmulti.cloud",
        "--owner",
        "emersonfelipesp",
        "--repository",
        "netbox-sdk",
        "--username",
        "emersonfelipesp",
        "--python",
        "/usr/bin/python",
    ]
    parsed = parser.parse_args(required)
    assert parsed.server_url == "https://git.nmulti.cloud"
    for extra in (
        ["--server-url", "https://attacker.example"],
        ["--server-url=https://attacker.example"],
    ):
        with pytest.raises(SystemExit):
            parser.parse_args([*required, *extra])
    abbreviated = [token if token != "--server-url" else "--server-ur" for token in required]
    with pytest.raises(SystemExit):
        parser.parse_args(abbreviated)


def test_gitea_artifact_v3_compatibility_workflow_is_cross_job_and_bounded() -> None:
    workflow_path = Path(".gitea/workflows/artifact-v3-compatibility.yml")
    text = workflow_path.read_text(encoding="utf-8")
    parsed = yaml.load(text, Loader=yaml.BaseLoader)

    assert parsed["on"] == {"pull_request": "", "workflow_dispatch": ""}
    assert parsed["permissions"] == {"contents": "read"}
    assert set(parsed["jobs"]) == {"upload-probe", "download-probe"}
    upload = parsed["jobs"]["upload-probe"]
    download = parsed["jobs"]["download-probe"]
    assert upload["runs-on"] == "ci-untrusted-python312"
    assert download["runs-on"] == "ci-untrusted-python312"
    assert download["needs"] == "upload-probe"
    assert upload["permissions"] == download["permissions"] == {"contents": "read"}
    assert text.count("3387a007582374f2082629398f99c08770801fbe56fc803c47454f3d163cc15f") == 2
    assert "actions/upload-artifact@c6a3b2bd78b3985e4b2f15397fec357f0fd808de" in text
    assert "actions/download-artifact@ad191675b41f6a5b46da9a048cb6893812da158b" in text
    assert "if-no-files-found: error" in text
    assert "retention-days: 1" in text
    assert "actions/checkout@" not in text
    for line in text.splitlines():
        if "uses:" in line:
            assert "@" in line and len(line.split("@", 1)[1].split()[0]) == 40


def test_pull_request_workflows_never_target_credential_bearing_runner() -> None:
    workflow_paths = tuple(Path(".gitea/workflows").glob("*.yml")) + tuple(
        Path(".gitea/workflows").glob("*.yaml")
    )
    for workflow_path in workflow_paths:
        parsed = yaml.load(workflow_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
        triggers = parsed.get("on", {})
        has_pull_request = (
            triggers == "pull_request"
            or isinstance(triggers, list)
            and "pull_request" in triggers
            or isinstance(triggers, dict)
            and "pull_request" in triggers
        )
        if not has_pull_request:
            continue
        for job_name, job in parsed.get("jobs", {}).items():
            runner_selection = yaml.safe_dump(job.get("runs-on", ""))
            assert all(
                lane not in runner_selection
                for lane in ("mirror-host", "release-builder", "release-publisher")
            ), f"{workflow_path}:{job_name} exposes the credential-bearing runner to PR code"


@pytest.mark.parametrize(
    ("reported", "expected_status"),
    (
        ("uv 0.11.28 (x86_64-unknown-linux-gnu)", 0),
        ("uv 0.11.28", 1),
        ("uv 0.11.29 (x86_64-unknown-linux-gnu)", 1),
        ("uv 0.11.28 (aarch64-unknown-linux-gnu)", 1),
        ("uv 0.11.28 (x86_64-unknown-linux-gnu) compromised", 1),
    ),
)
def test_private_registry_real_uv_guard_is_exact(
    tmp_path: Path, reported: str, expected_status: int
) -> None:
    workflow = yaml.load(
        Path(".gitea/workflows/publish-package.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    build_steps = workflow["jobs"]["build-candidate"]["steps"]
    release_tools = next(
        step for step in build_steps if step.get("name") == "Prepare locked release tools"
    )
    guard = next(
        line.strip()
        for line in release_tools["run"].splitlines()
        if '"$PUBLISHER_UV" --version' in line
    )
    executable = tmp_path / "uv"
    executable.write_text(f"#!/bin/sh\nprintf '%s\\n' {reported!r}\n", encoding="utf-8")
    executable.chmod(0o755)
    completed = subprocess.run(  # noqa: S603 - fixed shell and audited workflow guard.
        ["/bin/bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", guard],
        check=False,
        env={**os.environ, "PUBLISHER_UV": str(executable)},
        capture_output=True,
        text=True,
    )
    assert completed.returncode == expected_status


def test_private_registry_bootstrap_clears_poisoned_uv_environment(tmp_path: Path) -> None:
    workflow = yaml.load(
        Path(".gitea/workflows/publish-package.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    install_step = next(
        step
        for step in workflow["jobs"]["build-candidate"]["steps"]
        if step.get("name") == "Install checksum-verified uv and managed Python"
    )
    lines = install_step["run"].splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith("while IFS="))
    end = next(
        index for index, line in enumerate(lines[start:], start=start) if line.strip() == "3.13.14"
    )
    command = "\n".join(lines[start : end + 1])

    uv_root = tmp_path / "uv-root"
    python_root = tmp_path / "python-root"
    cache_root = tmp_path / "cache-root"
    trace = tmp_path / "args.txt"
    uv_root.mkdir()
    python_root.mkdir()
    cache_root.mkdir()
    executable = uv_root / "uv"
    executable.write_text(
        "#!/bin/sh\n"
        "set -eu\n"
        'test -z "${UV_MANAGED_PYTHON+x}"\n'
        'test -z "${UV_PYTHON_INSTALL_DIR+x}"\n'
        'test -z "${UV_PYTHON_DOWNLOADS_JSON_URL+x}"\n'
        'test -z "${UV_POISONED_DEFAULT+x}"\n'
        'printf \'%s\\n\' "$@" > "$TRACE"\n',
        encoding="utf-8",
    )
    executable.chmod(0o755)
    completed = subprocess.run(  # noqa: S603 - fixed shell and audited workflow fragment.
        ["/bin/bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", command],
        check=False,
        env={
            **os.environ,
            "BOOTSTRAP_UV_ROOT": str(uv_root),
            "BOOTSTRAP_PYTHON_ROOT": str(python_root),
            "BOOTSTRAP_CACHE_ROOT": str(cache_root),
            "TRACE": str(trace),
            "UV_MANAGED_PYTHON": "not-a-boolean",
            "UV_PYTHON_INSTALL_DIR": str(tmp_path / "poisoned-python"),
            "UV_PYTHON_DOWNLOADS_JSON_URL": "https://example.invalid/poison.json",
            "UV_POISONED_DEFAULT": "present",
        },
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert trace.read_text(encoding="utf-8").splitlines() == [
        "python",
        "install",
        "--no-config",
        "--cache-dir",
        str(cache_root),
        "--install-dir",
        str(python_root),
        "--managed-python",
        "--no-bin",
        "3.13.14",
    ]


def _pyproject_version() -> str:
    """Return the project version declared in ``pyproject.toml``.

    The documented release examples must track the source candidate, so reading
    the version here keeps a version bump from silently invalidating them.
    """
    document = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    return str(document["project"]["version"])


_SHELL_CONTROL_OPERATORS = {"&", "&&", ";", ";;", "|", "||"}


def _tokenize_shell_line(line: str) -> list[str]:
    lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|")
    lexer.commenters = "#"
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError as exc:
        pytest.fail(f"could not tokenize a fenced shell command: {exc}")


def _commands_from_shell_line(line: str) -> list[tuple[str, ...]]:
    commands: list[tuple[str, ...]] = []
    command: list[str] = []
    for token in _tokenize_shell_line(line):
        if token not in _SHELL_CONTROL_OPERATORS:
            command.append(token)
            continue
        if command:
            commands.append(tuple(command))
            command = []
    if command:
        commands.append(tuple(command))
    return commands


def _shell_commands(markdown: str) -> list[tuple[str, ...]]:
    # Every fenced block is scanned, whatever its info string. A prohibited
    # command does not stop being prohibited because the fence says "console"
    # instead of "bash", and an unrecognised info string must not silently
    # exclude a block from the guard.
    blocks = re.findall(
        r"^```[^\n]*\n(?P<body>.*?)^```[ \t]*$",
        markdown,
        re.MULTILINE | re.DOTALL,
    )
    assert blocks, "MAINTAINERS.md must contain fenced code blocks"
    opening_fence_count = len(re.findall(r"^```[^\n]*$", markdown, re.MULTILINE))
    assert len(blocks) * 2 == opening_fence_count, (
        "every fenced code block must be closed and tokenizable"
    )
    assert all("$(" not in block and "`" not in block for block in blocks), (
        "documented shell blocks must not use command substitutions or backticks"
    )
    commands: list[tuple[str, ...]] = []
    for block in blocks:
        logical_lines = re.sub(r"\\\r?\n", " ", block).splitlines()
        for line in logical_lines:
            commands.extend(_commands_from_shell_line(line))
    return commands


def _contains_ordered_tokens(command: tuple[str, ...], expected: tuple[str, ...]) -> bool:
    remaining = iter(command)
    return all(any(token == wanted for token in remaining) for wanted in expected)


def _is_release_tag_or_push_command(command: tuple[str, ...]) -> bool:
    return any(
        _contains_ordered_tokens(command, signature)
        for signature in (("gh", "release", "create"), ("git", "tag"), ("git", "push"))
    )


def _approved_rc_tag(command: tuple[str, ...], release_line: str) -> str | None:
    if len(command) < 4 or command[:3] != ("git", "tag", "-a"):
        return None
    tag = command[3]
    if not tag.startswith("v"):
        return None
    try:
        candidate = classify_release_version(tag[1:])
    except ValueError:
        return None
    if (
        not candidate.is_candidate
        or tag != f"v{candidate.version}"
        or candidate.documented_version != release_line
    ):
        return None
    return tag


def _release_documentation_mode(version: str) -> tuple[str, bool]:
    """Derive the documented release procedure from the shared release rule."""
    try:
        release = classify_release_version(version)
    except ValueError as exc:
        raise ValueError(
            "release documentation only supports publishable final, post, and RC versions"
        ) from exc
    return release.documented_version, release.is_candidate


def _assert_contiguous_release_chain(
    readme: str,
    *,
    query: str,
    empty_check: str,
    release_command: str,
    description: str,
) -> None:
    expected = f"{query} && \\\n{empty_check} && \\\n{release_command}"
    assert readme.count(expected) == 1, (
        f"the {description} must be one contiguous &&-only chain with release creation "
        "directly dependent on the empty-result check"
    )


def _assert_release_documentation(readme: str, version: str) -> None:
    compact_readme = " ".join(readme.split())
    shell_commands = _shell_commands(readme)
    api_command = (
        "nms git api GET /repos/emersonfelipesp/netbox-sdk/tag_protections "
        "\\ --output /tmp/netbox-sdk-tag-protections.json"
    )
    validator = (
        "python -m scripts.gitea_release validate-tag-protection "
        "\\ --policy-file .gitea/release-tag-policy.json "
        "\\ --evidence-file /tmp/netbox-sdk-tag-protections.json"
    )
    assert api_command in compact_readme
    assert validator in compact_readme
    final, is_candidate = _release_documentation_mode(version)
    release_tag_or_push_commands = [
        command for command in shell_commands if _is_release_tag_or_push_command(command)
    ]
    template_release_command = (
        "gh",
        "release",
        "create",
        "vX.Y.Z",
        "--title",
        "netbox-sdk vX.Y.Z",
        "--target",
        "<canonical-main-sha>",
    )
    template_refs_path = "/tmp/netbox-sdk-vX.Y.Z-tag-refs"
    template_capture_command = (
        "git",
        "ls-remote",
        "origin",
        "refs/tags/vX.Y.Z",
        ">",
        template_refs_path,
    )
    template_empty_check = ("test", "!", "-s", template_refs_path)
    _assert_contiguous_release_chain(
        readme,
        query=f"git ls-remote origin refs/tags/vX.Y.Z > {template_refs_path}",
        empty_check=f"test ! -s {template_refs_path}",
        release_command=(
            "gh release create vX.Y.Z \\\n"
            '  --title "netbox-sdk vX.Y.Z" \\\n'
            "  --target <canonical-main-sha>"
        ),
        description="template tag-absence precheck and release command",
    )
    policy_command = (
        "nms",
        "git",
        "api",
        "GET",
        "/repos/emersonfelipesp/netbox-sdk/tag_protections",
        "--output",
        "/tmp/netbox-sdk-tag-protections.json",
    )
    validator_command = (
        "python",
        "-m",
        "scripts.gitea_release",
        "validate-tag-protection",
        "--policy-file",
        ".gitea/release-tag-policy.json",
        "--evidence-file",
        "/tmp/netbox-sdk-tag-protections.json",
    )

    if is_candidate:
        candidate_tag_command = (
            "git",
            "tag",
            "-a",
            f"v{version}",
            "-m",
            f"Release v{version}",
        )
        candidate_push_command = ("git", "push", "gitea", f"v{version}")
        assert release_tag_or_push_commands == [
            candidate_tag_command,
            candidate_push_command,
            template_release_command,
        ], (
            "release documentation may contain only the approved literal RC commands "
            "and final-release template"
        )
        assert shell_commands.index(policy_command) < shell_commands.index(candidate_tag_command)
        assert shell_commands.index(validator_command) < shell_commands.index(candidate_tag_command)
        assert f"current source candidate is **`{version}`**, an RC" in compact_readme
        assert "RC publication is direct-tag/TestPyPI-only" in compact_readme
        assert "Future final-release procedure (not for the current RC)" in readme
    else:
        final_tag = f"v{final}"
        final_refs_path = f"/tmp/netbox-sdk-{final_tag}-tag-refs"
        final_capture_command = (
            "git",
            "ls-remote",
            "origin",
            f"refs/tags/{final_tag}",
            ">",
            final_refs_path,
        )
        final_empty_check = ("test", "!", "-s", final_refs_path)
        final_release_command = (
            "gh",
            "release",
            "create",
            final_tag,
            "--title",
            f"netbox-sdk {final_tag}",
            "--target",
            "<canonical-main-sha>",
        )
        release_line = Version(version).base_version
        rc_tags = tuple(
            dict.fromkeys(
                tag
                for command in release_tag_or_push_commands
                if (tag := _approved_rc_tag(command, release_line)) is not None
            )
        )
        assert len(rc_tags) == 1, (
            "a final release guide must identify exactly one approved RC command pair"
        )
        approved_rc_commands = [
            command
            for tag in rc_tags
            for command in (
                ("git", "tag", "-a", tag, "-m", f"Release {tag}"),
                ("git", "push", "gitea", tag),
            )
        ]
        assert release_tag_or_push_commands == [
            *approved_rc_commands,
            template_release_command,
            final_release_command,
        ], (
            "release documentation may contain only approved literal RC commands, "
            "the final-release template, and the exact final release command"
        )
        assert shell_commands.count(final_capture_command) == 1, (
            "a final release guide must capture its exact tag-absence query once"
        )
        assert shell_commands.count(final_empty_check) == 1, (
            "a final release guide must test that the captured tag query is empty once"
        )
        _assert_contiguous_release_chain(
            readme,
            query=(f"git ls-remote origin refs/tags/{final_tag} > {final_refs_path}"),
            empty_check=f"test ! -s {final_refs_path}",
            release_command=(
                f"gh release create {final_tag} \\\n"
                f'  --title "netbox-sdk {final_tag}" \\\n'
                "  --target <canonical-main-sha>"
            ),
            description="exact tag-absence precheck and release command",
        )
        final_capture_index = shell_commands.index(final_capture_command)
        final_empty_check_index = shell_commands.index(final_empty_check)
        final_release_index = shell_commands.index(final_release_command)
        assert shell_commands.index(policy_command) < final_capture_index
        assert shell_commands.index(validator_command) < final_capture_index
        assert final_capture_index < final_empty_check_index < final_release_index, (
            "the exact tag-absence precheck must precede release creation"
        )
        assert f"current source candidate is the final **`{final}`** tree" in compact_readme
        assert "Do not authorize this final with a direct tag push" in compact_readme
        assert "Final-release procedure for the current tree" in readme

    assert "workflow cannot and does not self-verify" in compact_readme
    assert "never delete files, overwrite them, or retry the same version" in compact_readme
    assert shell_commands.count(template_capture_command) == 1
    assert shell_commands.count(template_empty_check) == 1
    assert shell_commands.count(template_release_command) == 1
    assert (
        shell_commands.index(template_capture_command)
        < shell_commands.index(template_empty_check)
        < shell_commands.index(template_release_command)
    ), "the template tag-absence precheck must precede release creation"

    policy = json.loads(Path(".gitea/release-tag-policy.json").read_text(encoding="utf-8"))
    assert policy == {
        "schema": 1,
        "owner": "emersonfelipesp",
        "repository": "netbox-sdk",
        "api_path": "/repos/emersonfelipesp/netbox-sdk/tag_protections",
        "required_rule": {
            "name_pattern": "v*",
            "whitelist_usernames": ["emersonfelipesp"],
            "whitelist_teams": [],
        },
    }
    for guide in (
        "AGENTS.md",
        ".github/AGENTS.md",
    ):
        text = " ".join(Path(guide).read_text(encoding="utf-8").split())
        assert "/repos/emersonfelipesp/netbox-sdk/tag_protections" in text
        assert "not self-verified" in text
        assert "next unused `rcN`" in text


def test_release_docs_require_external_tag_policy_preflight_and_terminal_recovery() -> None:
    _assert_release_documentation(
        Path("MAINTAINERS.md").read_text(encoding="utf-8"),
        _pyproject_version(),
    )


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        pytest.param("0.0.13", ("0.0.13", False), id="final"),
        pytest.param("1.0", ("1.0", False), id="short-final"),
        pytest.param("0.0.13.post1", ("0.0.13.post1", False), id="post"),
        pytest.param("2!1.0.post2", ("2!1.0.post2", False), id="epoch-post"),
        pytest.param("0.0.13rc1", ("0.0.13", True), id="rc"),
        pytest.param("1!0.0.13", ("1!0.0.13", False), id="epoch-final"),
    ],
)
def test_release_documentation_mode_classifies_publishable_versions(
    version: str,
    expected: tuple[str, bool],
) -> None:
    assert _release_documentation_mode(version) == expected


@pytest.mark.parametrize(
    "version",
    [
        pytest.param("0.0.13.dev1", id="development"),
        pytest.param("0.0.13+local", id="local"),
        pytest.param("0.0.13a1", id="alpha"),
        pytest.param("0.0.13rc1.post1", id="rc-post"),
        pytest.param("not-a-version", id="invalid"),
    ],
)
def test_release_documentation_mode_rejects_unpublishable_versions(version: str) -> None:
    with pytest.raises(ValueError, match="release documentation only supports"):
        _release_documentation_mode(version)


# Fixed verdict table, transcribed once by hand from the release rule; it is
# deliberately not derived from classify_release_version(). Columns: the
# shared classification ("invalid" and "unpublishable" name the exception),
# the GitHub tag-push verdict, the GitHub Release verdict, the private-registry
# tag verdict, PyPI routing, and the documented release procedure.
RELEASE_VERDICTS = [
    ("0.0.13", "final", False, True, True, True, ("0.0.13", False)),
    ("1.0", "final", False, True, False, True, ("1.0", False)),
    ("1!0.0.13", "final", False, True, False, True, ("1!0.0.13", False)),
    ("0.0.13.post1", "post", False, True, True, True, ("0.0.13.post1", False)),
    ("2!1.0.post2", "post", False, True, False, True, ("2!1.0.post2", False)),
    ("0.0.13rc1", "candidate", True, False, True, False, ("0.0.13", True)),
    ("1!0.0.13rc2", "candidate", True, False, False, False, ("1!0.0.13", True)),
    ("0.0.13rc1.post1", "unpublishable", False, False, False, False, None),
    ("0.0.13rc1.dev1", "unpublishable", False, False, False, False, None),
    ("0.0.13rc1+local", "unpublishable", False, False, False, False, None),
    ("0.0.13a1", "unpublishable", False, False, False, False, None),
    ("0.0.13b1", "unpublishable", False, False, False, False, None),
    ("0.0.13.dev1", "unpublishable", False, False, False, False, None),
    ("0.0.13.post1.dev1", "unpublishable", False, False, False, False, None),
    ("0.0.13+local", "unpublishable", False, False, False, False, None),
    ("0.0.13c1", "unpublishable", False, False, False, False, None),
    ("0.0.13RC1", "unpublishable", False, False, False, False, None),
    ("0.0.13rc01", "unpublishable", False, False, False, False, None),
    ("0.0.13-rc1", "unpublishable", False, False, False, False, None),
    ("0.0.13rc", "unpublishable", False, False, False, False, None),
    ("0.0.13-post1", "unpublishable", False, False, False, False, None),
    ("v0.0.13", "unpublishable", False, False, False, False, None),
    ("not-a-version", "invalid", False, False, False, None, None),
]


def _accepts(validator: Callable[..., None], *, event_name: str, version: str) -> bool:
    try:
        validator(event_name=event_name, ref_name=f"v{version}", version=version)
    except RuntimeError:
        return False
    return True


@pytest.mark.parametrize(
    ("version", "kind", "tag_push", "github_release", "gitea_release", "pypi", "docs"),
    [pytest.param(*row, id=row[0]) for row in RELEASE_VERDICTS],
)
def test_release_paths_share_one_version_rule(
    version: str,
    kind: str,
    tag_push: bool,
    github_release: bool,
    gitea_release: bool,
    pypi: bool | None,
    docs: tuple[str, bool] | None,
) -> None:
    if kind == "invalid":
        with pytest.raises(InvalidReleaseVersionError):
            classify_release_version(version)
    elif kind == "unpublishable":
        with pytest.raises(UnpublishableVersionError):
            classify_release_version(version)
    else:
        assert classify_release_version(version).kind == kind

    assert _accepts(validate_event_tag, event_name="push", version=version) is tag_push
    assert _accepts(validate_event_tag, event_name="release", version=version) is github_release
    assert _accepts(validate_gitea_release_tag, event_name="push", version=version) is gitea_release
    if pypi is None:
        with pytest.raises(ValueError, match="Invalid PEP 440"):
            is_public_pypi_version(version)
    else:
        assert is_public_pypi_version(version) is pypi
    if docs is None:
        with pytest.raises(ValueError, match="release documentation only supports"):
            _release_documentation_mode(version)
    else:
        assert _release_documentation_mode(version) == docs
    # The public direct-tag path agrees with the documented candidate procedure.
    documented_candidate = docs is not None and docs[1]
    assert tag_push is documented_candidate


def test_every_release_path_delegates_to_the_shared_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sampled agreement is not enough: each path must consult the one rule."""
    import scripts.release_policy as release_policy

    calls: list[str] = []
    real = release_policy.classify_release_version

    def spy(value: str):
        calls.append(value)
        return real(value)

    monkeypatch.setattr(release_policy, "classify_release_version", spy)
    monkeypatch.setitem(globals(), "classify_release_version", spy)

    checks = [
        (
            "1.0rc1",
            lambda: validate_event_tag(event_name="push", ref_name="v1.0rc1", version="1.0rc1"),
        ),
        ("1.0", lambda: validate_event_tag(event_name="release", ref_name="v1.0", version="1.0")),
        (
            "1.0.0rc2",
            lambda: validate_gitea_release_tag(
                event_name="push", ref_name="v1.0.0rc2", version="1.0.0rc2"
            ),
        ),
        ("1.0.post3", lambda: is_public_pypi_version("1.0.post3")),
        ("1.0rc4", lambda: _release_documentation_mode("1.0rc4")),
        ("1.0rc5", lambda: _approved_rc_tag(("git", "tag", "-a", "v1.0rc5"), "1.0")),
    ]
    for expected, check in checks:
        calls.clear()
        check()
        assert calls == [expected], f"{expected} did not consult classify_release_version"


def test_approved_rc_tag_uses_the_shared_release_rule() -> None:
    assert _approved_rc_tag(("git", "tag", "-a", "v0.0.13rc1"), "0.0.13") == "v0.0.13rc1"
    for tag in ("v0.0.13rc1.post1", "v0.0.13rc1.dev1", "v0.0.13a1", "v0.0.13", "vnot"):
        assert _approved_rc_tag(("git", "tag", "-a", tag), "0.0.13") is None
    assert _approved_rc_tag(("git", "tag", "-a", "v0.0.14rc1"), "0.0.13") is None
    assert _approved_rc_tag(("git", "tag", "-a", "v0.0.13RC1"), "0.0.13") is None


def _documented_release_tag_version() -> tuple[str, str]:
    """Return the project version and the release-command version the maintainer guide documents.

    A final or post tree documents its exact ``gh release create`` command. An RC
    tree documents only the generic ``vX.Y.Z`` final-release template, so the
    mutation guards below target that template instead.
    """
    version = _pyproject_version()
    _final, is_candidate = _release_documentation_mode(version)
    return version, ("X.Y.Z" if is_candidate else version)


def _documented_rc_push_line(readme: str) -> str:
    """Return the single documented RC push line, present in both RC and final guides."""
    lines = re.findall(r"^git push gitea v\S+rc\S*\n", readme, flags=re.MULTILINE)
    assert len(lines) == 1
    return lines[0]


@pytest.mark.parametrize(
    "dynamic_command",
    [
        pytest.param('gh release create "$WRONG_TAG"', id="dynamic-github-release"),
        pytest.param(
            'git tag -a "$WRONG_TAG" -m "Release $WRONG_TAG"',
            id="dynamic-git-tag",
        ),
        pytest.param('git push gitea "$FINAL_TAG"', id="dynamic-gitea-push"),
    ],
)
def test_release_docs_reject_dynamic_release_tag_and_push_commands(
    dynamic_command: str,
) -> None:
    version = _pyproject_version()
    readme = Path("MAINTAINERS.md").read_text(encoding="utf-8")
    marker = _documented_rc_push_line(readme)
    mutated = readme.replace(marker, f"{marker}{dynamic_command}\n", 1)
    with pytest.raises(AssertionError, match="approved literal RC commands"):
        _assert_release_documentation(mutated, version)


def test_release_docs_reject_command_substitution_release_bypass() -> None:
    version = _pyproject_version()
    readme = Path("MAINTAINERS.md").read_text(encoding="utf-8")
    marker = _documented_rc_push_line(readme)
    mutated = readme.replace(
        marker,
        f'{marker}echo "$(gh release create "$WRONG_TAG")"\n',
        1,
    )
    with pytest.raises(AssertionError, match="command substitutions or backticks"):
        _assert_release_documentation(mutated, version)


def test_release_docs_reject_release_before_exact_tag_absence_precheck() -> None:
    version, documented = _documented_release_tag_version()
    readme = Path("MAINTAINERS.md").read_text(encoding="utf-8")
    refs_path = f"/tmp/netbox-sdk-v{documented}-tag-refs"
    safe_block = f"""git ls-remote origin refs/tags/v{documented} > {refs_path} && \\
test ! -s {refs_path} && \\
gh release create v{documented} \\
  --title "netbox-sdk v{documented}" \\
  --target <canonical-main-sha>"""
    unsafe_block = f"""gh release create v{documented} \\
  --title "netbox-sdk v{documented}" \\
  --target <canonical-main-sha> && \\
git ls-remote origin refs/tags/v{documented} > {refs_path} && \\
test ! -s {refs_path} && \\
true"""
    assert readme.count(safe_block) == 1
    mutated = readme.replace(safe_block, unsafe_block, 1)
    with pytest.raises(
        AssertionError,
        match="contiguous &&-only chain",
    ):
        _assert_release_documentation(mutated, version)


def test_release_docs_reject_alternate_branch_after_tag_absence_check() -> None:
    version, documented = _documented_release_tag_version()
    readme = Path("MAINTAINERS.md").read_text(encoding="utf-8")
    refs_path = f"/tmp/netbox-sdk-v{documented}-tag-refs"
    safe_block = f"""git ls-remote origin refs/tags/v{documented} > {refs_path} && \\
test ! -s {refs_path} && \\
gh release create v{documented} \\
  --title "netbox-sdk v{documented}" \\
  --target <canonical-main-sha>"""
    bypass_block = f"""git ls-remote origin refs/tags/v{documented} > {refs_path} && \\
test ! -s {refs_path} && \\
true || \\
gh release create v{documented} \\
  --title "netbox-sdk v{documented}" \\
  --target <canonical-main-sha>"""
    assert readme.count(safe_block) == 1
    mutated = readme.replace(safe_block, bypass_block, 1)
    with pytest.raises(AssertionError, match="contiguous &&-only chain"):
        _assert_release_documentation(mutated, version)


def _assert_trusted_release_lanes(jobs: dict) -> None:
    """Keep trusted sealing and credentials away from pull-request runners."""
    assert jobs["build-candidate"]["runs-on"] == "ci-untrusted-python312"
    assert jobs["verify-and-seal"]["runs-on"] == "release-builder"
    assert jobs["publish-candidate"]["runs-on"] == "release-publisher"
    publisher = jobs["publish-candidate"]
    assert publisher["timeout-minutes"] == "20"
    assert not any("actions/checkout@" in step.get("uses", "") for step in publisher["steps"])


def _assert_anonymous_publisher_source(steps: list[dict]) -> None:
    """Require an exact canonical tag and event SHA before trusted execution."""
    source = steps[0]
    script = source["run"]
    assert re.findall(r"https://[^\s]+", script) == [
        "https://git.nmulti.cloud/emersonfelipesp/netbox-sdk.git"
    ]
    assert source["env"]["EVENT_TAG"] == "${{ github.ref_name }}"
    assert "+refs/tags/${EVENT_TAG}:refs/release-policy/publisher-tag" in script
    assert 'checkout --detach "$EVENT_SOURCE_SHA"' in script
    assert (
        'rev-parse "refs/release-policy/publisher-tag^{commit}")" = "$EVENT_SOURCE_SHA"' in script
    )
    assert 'rev-parse HEAD)" = "$EVENT_SOURCE_SHA"' in script


def _assert_independent_publisher_rebuild(steps: list[dict]) -> None:
    """Require two locked canonical builds and exact sealed-byte comparison."""
    by_name = {step["name"]: step for step in steps}
    name = "Independently rebuild twice and compare the sealed distributions"
    rebuild = by_name[name]
    script = rebuild["run"]
    required = (
        'cd "$TOOL_ROOT"',
        'git worktree add --detach "$SOURCE_ROOT" "$SOURCE_SHA"',
        "for BUILD_ID in a b",
        'SOURCE_DATE_EPOCH="$SOURCE_EPOCH" PYTHONHASHSEED=0',
        '-m build --no-isolation --outdir "$DIST_ROOT"',
        "-m scripts.gitea_release normalize-build",
        '--first-dir "$PUBLISH_ROOT/rebuild-dist-a"',
        '--second-dir "$PUBLISH_ROOT/rebuild-dist-b"',
        '--first-dir "$PUBLISH_ROOT/sealed-dist"',
        '--second-dir "$PUBLISH_ROOT/rebuild-dist-a"',
    )
    assert all(value in script for value in required)
    assert script.count("-m scripts.gitea_release compare-builds") == 2
    assert rebuild["env"]["SOURCE_SHA"] == "${{ github.sha }}"
    assert steps.index(rebuild) < steps.index(by_name["Publish the sealed exact package"])
    tools = by_name["Prepare isolated locked publisher tool"]
    assert "--locked --only-group publish --no-install-project" in tools["run"]
    assert steps.index(tools) < steps.index(rebuild)


def _assert_seal_digest_recheck(step: dict, expected: str) -> None:
    """Require the trusted carried digest to be recomputed over the exact seal."""
    assert step["env"]["EXPECTED_SEAL_SHA256"] == expected
    assert (
        '"$EXPECTED_SEAL_SHA256" "$PUBLISH_ROOT/sealed/release-seal.json" | sha256sum --check --strict'
        in step["run"]
    )


def _assert_publisher_seal_digest(jobs: dict) -> None:
    """Bind the transferred seal to a trusted output and recompute before upload."""
    verify = jobs["verify-and-seal"]
    assert verify["outputs"]["seal_sha256"] == "${{ steps.seal.outputs.seal_sha256 }}"
    seal = next(step for step in verify["steps"] if step.get("id") == "seal")
    assert 'sha256sum "$PUBLISH_ROOT/sealed/release-seal.json"' in seal["run"]
    assert "seal_sha256=%s" in seal["run"]
    publisher = jobs["publish-candidate"]
    required_digest = "${{ needs.verify-and-seal.outputs.seal_sha256 }}"
    for name in (
        "Independently rebuild twice and compare the sealed distributions",
        "Publish the sealed exact package",
    ):
        step = next(step for step in publisher["steps"] if step["name"] == name)
        _assert_seal_digest_recheck(step, required_digest)


def _assert_trusted_publisher_policy(text: str) -> None:
    """Check the independent trust boundary in addition to existing release policy."""
    parsed = yaml.load(text, Loader=yaml.BaseLoader)
    jobs = parsed["jobs"]
    _assert_trusted_release_lanes(jobs)
    _assert_anonymous_publisher_source(jobs["publish-candidate"]["steps"])
    _assert_independent_publisher_rebuild(jobs["publish-candidate"]["steps"])
    _assert_publisher_seal_digest(jobs)
    publish = jobs["publish-candidate"]["steps"][-1]
    assert publish["name"] == "Publish the sealed exact package"
    assert publish["env"]["GITEA_TOKEN"] == "${{ secrets.PACKAGE_WRITE_TOKEN }}"
    assert text.count("${{ secrets.PACKAGE_WRITE_TOKEN }}") == 1
    expected_counts = {
        "for BUILD_ID in a b": 2,
        "--no-isolation": 2,
        "-m scripts.gitea_release compare-builds": 3,
    }
    assert all(text.count(value) == count for value, count in expected_counts.items())


@pytest.mark.parametrize(
    "job,old,new",
    [
        ("verify-and-seal", "runs-on: release-builder", "runs-on: ci-untrusted-python312"),
        ("publish-candidate", "runs-on: release-publisher", "runs-on: ci-untrusted-python312"),
        (
            "publish-candidate",
            "https://git.nmulti.cloud/emersonfelipesp/netbox-sdk.git",
            "https://attacker.example/netbox-sdk.git",
        ),
        (
            "publish-candidate",
            "+refs/tags/${EVENT_TAG}:refs/release-policy/publisher-tag",
            "refs/heads/main",
        ),
        ("publish-candidate", "for BUILD_ID in a b", "for BUILD_ID in a"),
        ("publish-candidate", "-m build --no-isolation", "-m build --isolation"),
        (
            "publish-candidate",
            '--first-dir "$PUBLISH_ROOT/sealed-dist"',
            '--first-dir "$PUBLISH_ROOT/rebuild-dist-a"',
        ),
        ("publish-candidate", "sha256sum --check --strict", "true # removed seal check"),
        ("verify-and-seal", "seal_sha256=%s", "ignored_sha256=%s"),
        (
            "publish-candidate",
            "${{ needs.verify-and-seal.outputs.seal_sha256 }}",
            "untrusted-digest",
        ),
        (
            "publish-candidate",
            "id: authority",
            "env:\n          TOKEN: ${{ secrets.PACKAGE_WRITE_TOKEN }}\n        id: authority",
        ),
        (
            "publish-candidate",
            "      - name: Fetch exact canonical tag anonymously for publisher rebuild",
            "      - uses: actions/checkout@de0fac2e4500dabe0009e67214ff5f5447ce83dd\n      - name: Fetch exact canonical tag anonymously for publisher rebuild",
        ),
    ],
)
def test_trusted_publisher_boundary_rejects_mutations(job: str, old: str, new: str) -> None:
    """Reject concrete lane, source, rebuild, digest, and credential regressions."""
    workflow = Path(".gitea/workflows/publish-package.yml").read_text()
    _assert_workflow_policy(workflow)
    start = workflow.index(f"  {job}:")
    prefix, target = workflow[:start], workflow[start:]
    assert old in target
    mutated = prefix + target.replace(old, new, 1)
    with pytest.raises(AssertionError):
        _assert_workflow_policy(mutated)
