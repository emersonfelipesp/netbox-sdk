"""Validate release identity, canonical-main ancestry, and PyPI eligibility."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from packaging.version import InvalidVersion, Version

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"
MIN_REPRODUCIBLE_EPOCH = 315532800  # 1980-01-01, the earliest ZIP timestamp.
MAX_REPRODUCIBLE_EPOCH = 4294967295  # Latest unsigned gzip header timestamp.


@dataclass(frozen=True)
class ReleaseContext:
    package_name: str
    version: str
    publish_pypi: bool


RELEASE_KIND_FINAL = "final"
RELEASE_KIND_POST = "post"
RELEASE_KIND_CANDIDATE = "candidate"
PUBLIC_RELEASE_KINDS = frozenset({RELEASE_KIND_FINAL, RELEASE_KIND_POST})
GITEA_RELEASE_VERSION_RE = re.compile(
    r"(?:0|[1-9][0-9]*)\."
    r"(?:0|[1-9][0-9]*)\."
    r"(?:0|[1-9][0-9]*)"
    r"(?:rc(?:0|[1-9][0-9]*)|\.post(?:0|[1-9][0-9]*))?"
)


class InvalidReleaseVersionError(ValueError):
    """The value is not a valid PEP 440 version."""


class UnpublishableVersionError(ValueError):
    """The value is valid PEP 440 but is not a release form this repository publishes."""


@dataclass(frozen=True)
class ReleaseVersion:
    """A version that the release rule accepts, with the procedure it follows."""

    version: Version
    kind: str

    @property
    def is_candidate(self) -> bool:
        return self.kind == RELEASE_KIND_CANDIDATE

    @property
    def is_public(self) -> bool:
        return self.kind in PUBLIC_RELEASE_KINDS

    @property
    def documented_version(self) -> str:
        """Return the final version that the release documentation describes."""
        return self.version.base_version if self.is_candidate else str(self.version)


def classify_release_version(value: str) -> ReleaseVersion:
    """Apply the single rule that decides which versions this repository releases.

    Every release path derives its verdict from this function: the GitHub
    tag-push and release-event authorization, the private-registry candidate
    tag check, PyPI routing, and the release documentation contract.

    - ``final``: no pre-release, post, development, or local segment
      (an epoch is allowed). Published to PyPI by a GitHub Release.
    - ``post``: a post segment with no pre-release, development, or local
      segment. Published to PyPI by a GitHub Release.
    - ``candidate``: an ``rcN`` pre-release with no post, development, or local
      segment. Published by a direct tag push to TestPyPI and the private
      registry only.

    Everything else is unpublishable: alpha and beta pre-releases, development
    and local versions, and release-candidate post versions such as
    ``0.0.13rc1.post1``. A broken candidate is never patched with a post
    segment; it advances to the next unused ``rcN``.

    The value must also be spelled in canonical PEP 440 form. Spellings that
    normalize to an accepted version, such as ``0.0.13c1``, ``0.0.13RC1``,
    ``0.0.13rc01`` or ``0.0.13-rc1``, are unpublishable: the release workflows
    trigger on the literal ``v*rc*`` tag text and compare tags to
    ``v{version}`` byte for byte, so a non-canonical spelling would be
    authorized yet start no publication run.
    """
    try:
        version = Version(value)
    except InvalidVersion as exc:
        raise InvalidReleaseVersionError(f"Invalid PEP 440 project version: {value!r}") from exc
    if str(version) != value:
        raise UnpublishableVersionError(
            f"Release versions must use canonical PEP 440 spelling {str(version)!r}: {value!r}"
        )
    if version.dev is not None or version.local is not None:
        raise UnpublishableVersionError(
            f"Development and local versions are not released: {value!r}"
        )
    if version.pre is None:
        kind = RELEASE_KIND_FINAL if version.post is None else RELEASE_KIND_POST
        return ReleaseVersion(version=version, kind=kind)
    if version.pre[0] != "rc" or version.post is not None:
        raise UnpublishableVersionError(
            f"Only rcN pre-releases without a post segment are released: {value!r}"
        )
    return ReleaseVersion(version=version, kind=RELEASE_KIND_CANDIDATE)


def is_public_pypi_version(value: str) -> bool:
    """Return whether a PEP 440 version may be published to the default index."""
    try:
        return classify_release_version(value).is_public
    except UnpublishableVersionError:
        return False


def _release_kind_or_none(value: str) -> str | None:
    try:
        return classify_release_version(value).kind
    except ValueError:
        return None


def release_context(*, expected_package: str, pyproject: Path = PYPROJECT) -> ReleaseContext:
    """Load and validate the project identity used by release workflows."""
    project = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]
    package_name = str(project["name"])
    version = str(project["version"])
    if package_name != expected_package:
        raise RuntimeError(f"Expected project name {expected_package!r}, got {package_name!r}")
    return ReleaseContext(
        package_name=package_name,
        version=version,
        publish_pypi=is_public_pypi_version(version),
    )


def _git_output(repo: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=repo,
            capture_output=True,
            check=False,
            text=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Release validation requires Git history") from exc
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or "Git command failed"
        raise RuntimeError(f"Release Git validation failed: {detail}")
    return result.stdout.strip()


def validate_canonical_main_ancestry(
    *,
    candidate_ref: str,
    canonical_main_ref: str,
    repo: Path = ROOT,
) -> tuple[str, str]:
    """Require the release candidate commit to already exist on canonical main."""
    candidate = _git_output(repo, "rev-parse", "--verify", f"{candidate_ref}^{{commit}}")
    canonical_main = _git_output(
        repo,
        "rev-parse",
        "--verify",
        f"{canonical_main_ref}^{{commit}}",
    )
    _git_output(repo, "merge-base", "--is-ancestor", candidate, canonical_main)
    return candidate, canonical_main


def validate_immutable_tag(
    *,
    tag_ref: str,
    expected_tag_object: str,
    expected_commit: str,
    repo: Path = ROOT,
) -> tuple[str, str]:
    """Require canonical Gitea to retain the exact published tag object."""
    object_type = _git_output(repo, "cat-file", "-t", tag_ref)
    if object_type != "tag":
        raise RuntimeError(f"Immutable release ref must identify a tag object, got {object_type!r}")
    tag_object = _git_output(repo, "rev-parse", "--verify", tag_ref)
    if tag_object != expected_tag_object:
        raise RuntimeError(
            f"Immutable release tag object mismatch: got {tag_object}, "
            f"expected {expected_tag_object}"
        )
    peeled_commit = _git_output(repo, "rev-parse", "--verify", f"{tag_ref}^{{commit}}")
    if peeled_commit != expected_commit:
        raise RuntimeError(
            f"Immutable release tag commit mismatch: got {peeled_commit}, expected {expected_commit}"
        )
    return tag_object, peeled_commit


def validate_event_tag(*, event_name: str, ref_name: str, version: str) -> None:
    """Authorize RC tag pushes and official final/post release events."""
    if event_name not in {"push", "release"}:
        raise RuntimeError(f"Unsupported release workflow event: {event_name!r}")
    if ref_name != f"v{version}":
        raise RuntimeError(f"Tag/version mismatch: tag={ref_name!r}, version={version!r}")
    kind = _release_kind_or_none(version)
    if event_name == "push":
        if kind != RELEASE_KIND_CANDIDATE:
            raise RuntimeError("Direct tag pushes are authorized only for public RC versions")
        return
    if kind not in PUBLIC_RELEASE_KINDS:
        raise RuntimeError(
            "GitHub Release publication is authorized only for final or post-release versions"
        )


def validate_gitea_release_tag(*, event_name: str, ref_name: str, version: str) -> ReleaseVersion:
    """Authorize an exact candidate, final, or post tag for the private registry."""
    if event_name != "push":
        raise RuntimeError(f"Unsupported Gitea release workflow event: {event_name!r}")
    if ref_name != f"v{version}":
        raise RuntimeError(f"Tag/version mismatch: tag={ref_name!r}, version={version!r}")
    try:
        release = classify_release_version(version)
    except ValueError as exc:
        raise RuntimeError(
            "The private registry accepts only canonical X.Y.ZrcN, X.Y.Z, or X.Y.Z.postN versions"
        ) from exc
    if GITEA_RELEASE_VERSION_RE.fullmatch(version) is None:
        raise RuntimeError(
            "The private registry accepts only canonical X.Y.ZrcN, X.Y.Z, or X.Y.Z.postN versions"
        )
    return release


def validate_exact_canonical_source(
    *,
    candidate_ref: str,
    canonical_main_ref: str,
    repo: Path = ROOT,
) -> str:
    """Require the candidate tag and explicitly fetched canonical main to be identical."""
    candidate, canonical_main = validate_canonical_main_ancestry(
        candidate_ref=candidate_ref,
        canonical_main_ref=canonical_main_ref,
        repo=repo,
    )
    if candidate != canonical_main:
        raise RuntimeError(
            "Release tag commit must equal the explicitly fetched canonical main commit"
        )
    return candidate


def validate_release_source(
    *,
    event_name: str,
    candidate_ref: str,
    canonical_main_ref: str,
    repo: Path = ROOT,
) -> tuple[str, str]:
    """RC pushes may be ancestors of main; final releases must equal main."""
    if event_name == "release":
        commit = validate_exact_canonical_source(
            candidate_ref=candidate_ref,
            canonical_main_ref=canonical_main_ref,
            repo=repo,
        )
        return commit, commit
    return validate_canonical_main_ancestry(
        candidate_ref=candidate_ref,
        canonical_main_ref=canonical_main_ref,
        repo=repo,
    )


def validated_commit_epoch(*, commit_ref: str, repo: Path = ROOT) -> int:
    """Return the exact commit timestamp when it is safe for archive normalization."""
    resolved = _git_output(repo, "rev-parse", "--verify", f"{commit_ref}^{{commit}}")
    raw_epoch = _git_output(repo, "show", "-s", "--format=%ct", resolved)
    if not raw_epoch.isascii() or not raw_epoch.isdecimal():
        raise RuntimeError("Release source commit timestamp is malformed")
    epoch = int(raw_epoch)
    if not MIN_REPRODUCIBLE_EPOCH <= epoch <= MAX_REPRODUCIBLE_EPOCH:
        raise RuntimeError("Release source commit timestamp is outside archive bounds")
    return epoch


def _write_actions_outputs(context: ReleaseContext) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        return
    with Path(output_path).open("a", encoding="utf-8") as stream:
        stream.write(f"package_name={context.package_name}\n")
        stream.write(f"version={context.version}\n")
        stream.write(f"publish_pypi={'true' if context.publish_pypi else 'false'}\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--expected-package", required=True)
    parser.add_argument("--event-name", required=True)
    parser.add_argument("--ref-name", required=True)
    parser.add_argument("--candidate-ref", default="HEAD")
    parser.add_argument("--canonical-main-ref", required=True)
    parser.add_argument("--immutable-tag-ref", required=True)
    parser.add_argument("--immutable-tag-object", required=True)
    parser.add_argument("--immutable-tag-commit", required=True)
    args = parser.parse_args()

    context = release_context(expected_package=args.expected_package)
    validate_event_tag(
        event_name=args.event_name,
        ref_name=args.ref_name,
        version=context.version,
    )
    candidate, canonical_main = validate_release_source(
        event_name=args.event_name,
        candidate_ref=args.candidate_ref,
        canonical_main_ref=args.canonical_main_ref,
    )
    tag_object, tag_commit = validate_immutable_tag(
        tag_ref=args.immutable_tag_ref,
        expected_tag_object=args.immutable_tag_object,
        expected_commit=args.immutable_tag_commit,
    )
    _write_actions_outputs(context)
    print(
        f"release policy passed: candidate={candidate}, canonical_main={canonical_main}, "
        f"immutable_tag={tag_object}, immutable_tag_commit={tag_commit}, "
        f"publish_pypi={context.publish_pypi}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
