"""Synthetic coverage of private candidate admission and global split rules."""

import hashlib
import json

import pytest

from validation.private_paired_voice import (
    RIGHTS,
    SCHEMA,
    Hold,
    _load_candidate,
    _require_private_session,
    _split,
    main,
)


def _candidate(tmp_path, *, memberships=None, source_overrides=None, manifest_overrides=None):
    memberships = memberships or {
        "profile-a": ["wp_post_1", "wp_post_2", "wp_post_3"],
        "profile-b": ["wp_post_1", "wp_post_4", "wp_post_5"],
    }
    source_overrides = source_overrides or {}
    manifest_overrides = manifest_overrides or {}
    sources = {}
    for profile, units in memberships.items():
        directory = tmp_path / profile
        directory.mkdir()
        for unit in units:
            post_id = int(unit.removeprefix("wp_post_"))
            text = " ".join(f"synthetic{post_id}word{index}" for index in range(300))
            raw = text.encode()
            (directory / f"{unit}.txt").write_bytes(raw)
            record = {
                "source_unit": unit,
                "post_id": post_id,
                "source_version": f"rev-{post_id}",
                "receipt": f"receipt-{post_id}",
                "provenance_status": "VERIFIED",
                "rights_status": RIGHTS,
                "word_count": 300,
                "text_sha256": hashlib.sha256(raw).hexdigest(),
            }
            if unit in source_overrides:
                for key, value in source_overrides[unit].items():
                    if value is _OMIT:
                        record.pop(key, None)
                    else:
                        record[key] = value
            sources[unit] = record
    payload = {
        "schema": SCHEMA,
        "status": "candidate_only_not_runtime",
        "memberships": memberships,
        "sources": list(sources.values()),
    }
    payload.update(manifest_overrides)
    manifest = tmp_path / "manifest.json"
    raw = json.dumps(payload).encode()
    manifest.write_bytes(raw)
    return manifest, hashlib.sha256(raw).hexdigest()


_OMIT = object()


def test_shared_units_can_train_but_global_holdouts_are_exclusive(tmp_path):
    manifest, digest = _candidate(tmp_path)
    memberships, documents = _load_candidate(tmp_path, manifest, digest)
    training, holdouts, _ = _split(memberships, documents)
    assert holdouts == {"profile-a": "wp_post_2", "profile-b": "wp_post_4"}
    assert training == {"profile-a": ["wp_post_1", "wp_post_3"],
                        "profile-b": ["wp_post_1", "wp_post_5"]}


def test_every_copy_of_shared_unit_must_match_manifest(tmp_path):
    manifest, digest = _candidate(tmp_path)
    (tmp_path / "profile-b" / "wp_post_1.txt").write_text("modified", encoding="utf-8")
    with pytest.raises(Hold, match="source|Source"):
        _load_candidate(tmp_path, manifest, digest)
    with pytest.raises(Hold, match="authenticated"):
        _load_candidate(tmp_path, manifest, "0" * 64)


def test_cross_profile_containment_prevents_holdout(tmp_path):
    manifest, digest = _candidate(tmp_path)
    memberships, documents = _load_candidate(tmp_path, manifest, digest)
    documents["wp_post_2"] = documents["wp_post_4"] + " additional words"
    documents["wp_post_3"] = documents["wp_post_5"] + " different words"
    with pytest.raises(Hold, match="holdout"):
        _split(memberships, documents)


@pytest.mark.parametrize(
    "override",
    [
        {"post_id": _OMIT},
        {"post_id": 999},
        {"post_id": 0},
        {"post_id": True},
        {"source_version": _OMIT},
        {"source_version": ""},
        {"source_version": "unknown"},
        {"receipt": _OMIT},
        {"receipt": ""},
        {"receipt": {}},
        {"receipt": {"status": "unverified"}},
        {"provenance_status": _OMIT},
        {"provenance_status": "UNVERIFIED"},
        {"provenance_status": "not_verified"},
        {"provenance_status": "pending"},
        {"rights_status": "PUBLIC_OK"},
        {"consent_scope": "PUBLIC_REDISTRIBUTION"},
    ],
)
def test_source_record_requires_matching_post_id_lineage_provenance_and_consent(tmp_path, override):
    manifest, digest = _candidate(tmp_path, source_overrides={"wp_post_1": override})
    with pytest.raises(Hold, match="lineage|provenance|rights"):
        _load_candidate(tmp_path, manifest, digest)


def test_structured_receipt_and_top_level_scope_guards(tmp_path):
    good = tmp_path / "good"
    good.mkdir()
    manifest, digest = _candidate(
        good,
        source_overrides={"wp_post_1": {"receipt": {"id": "rcpt-1", "sha256": "a" * 64}}},
    )
    memberships, documents = _load_candidate(good, manifest, digest)
    assert len(memberships) == 2 and len(documents) == 5

    public_dir = tmp_path / "public_flag"
    public_dir.mkdir()
    manifest, digest = _candidate(public_dir, manifest_overrides={"public": True})
    with pytest.raises(Hold, match="public|runtime"):
        _load_candidate(public_dir, manifest, digest)

    bad_scope = tmp_path / "bad_scope"
    bad_scope.mkdir()
    manifest, digest = _candidate(bad_scope, manifest_overrides={"consent_scope": "PUBLIC"})
    with pytest.raises(Hold, match="rights|consent"):
        _load_candidate(bad_scope, manifest, digest)


def test_strict_three_source_minimum_enforced(tmp_path):
    manifest, digest = _candidate(
        tmp_path,
        memberships={
            "profile-a": ["wp_post_1", "wp_post_2"],
            "profile-b": ["wp_post_1", "wp_post_4", "wp_post_5"],
        },
    )
    with pytest.raises(Hold, match="three"):
        _load_candidate(tmp_path, manifest, digest)


def test_private_path_rejects_git_worktree_symlink_and_ci_workspace(tmp_path, monkeypatch):
    repo_tmp = tmp_path / "fake_repo" / "tmp" / "candidate"
    (tmp_path / "fake_repo" / ".git").mkdir(parents=True)
    repo_tmp.mkdir(parents=True)
    manifest, digest = _candidate(repo_tmp)
    with pytest.raises(Hold, match="Git worktrees"):
        _load_candidate(repo_tmp, manifest, digest)

    real_dir = tmp_path / "real_candidate"
    real_dir.mkdir()
    manifest, digest = _candidate(real_dir)
    link_dir = tmp_path / "linked_candidate"
    link_dir.symlink_to(real_dir, target_is_directory=True)
    with pytest.raises(Hold, match="symbolic links"):
        _load_candidate(link_dir, manifest, digest)

    link_manifest = tmp_path / "linked_manifest.json"
    link_manifest.symlink_to(manifest)
    with pytest.raises(Hold, match="symbolic links"):
        _load_candidate(real_dir, link_manifest, digest)

    monkeypatch.setenv("GITHUB_WORKSPACE", str(real_dir))
    with pytest.raises(Hold, match="CI workspaces"):
        _load_candidate(real_dir, manifest, digest)


def test_private_cli_blocks_ci_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("CI", "true")
    with pytest.raises(Hold, match="outside CI"):
        _require_private_session()
    with pytest.raises(SystemExit) as exc:
        main([
            "--candidate", str(tmp_path / "cand"),
            "--manifest", str(tmp_path / "manifest.json"),
            "--manifest-sha256", "0" * 64,
            "--brief", str(tmp_path / "brief.txt"),
            "--model", "qwen2.5:1.5b",
            "--output", str(tmp_path / "out"),
            "--attest",
        ])
    assert exc.value.code == 2
