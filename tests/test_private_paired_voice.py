"""Synthetic coverage of private candidate admission and global split rules."""

import hashlib
import json
import os

import pytest

from validation.private_paired_voice import (
    CI_ENV_VARS,
    PROOF_INDEX_SCHEMA,
    RIGHTS,
    SCHEMA,
    SCHEMA_V2,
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
        {"provenance_status": "CURRENT_WP_VERSION_HISTORICAL_ORIGINAL_UNVERIFIED"},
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


def _candidate_v2(
    tmp_path,
    *,
    memberships=None,
    proof_overrides=None,
    proof_index_overrides=None,
    proof_source_overrides=None,
    omit_proof_units=(),
    extra_proof_sources=(),
    duplicate_proof_unit=None,
    source_overrides=None,
    receipt_overrides=None,
    provenance_overrides=None,
    manifest_overrides=None,
    word_counts=None,
):
    memberships = memberships or {
        "profile-a": ["wp_post_1", "wp_post_2", "wp_post_3"],
        "profile-b": ["wp_post_1", "wp_post_4", "wp_post_5"],
    }
    proof_overrides = proof_overrides or {}
    proof_index_overrides = proof_index_overrides or {}
    proof_source_overrides = proof_source_overrides or {}
    source_overrides = source_overrides or {}
    receipt_overrides = receipt_overrides or {}
    provenance_overrides = provenance_overrides or {}
    manifest_overrides = manifest_overrides or {}
    word_counts = word_counts or {}
    unit_meta = {}
    for profile, units in memberships.items():
        directory = tmp_path / profile
        directory.mkdir()
        for unit in units:
            post_id = int(unit.removeprefix("wp_post_"))
            count = word_counts.get(unit, 300)
            text = " ".join(f"synthetic{post_id}word{index}" for index in range(count))
            raw = text.encode()
            (directory / f"{unit}.txt").write_bytes(raw)
            unit_meta[unit] = (post_id, hashlib.sha256(raw).hexdigest(), count)
    bundle_sha256 = "e" * 64
    proof_sources = []
    for unit, (post_id, text_sha256, count) in unit_meta.items():
        if unit in omit_proof_units:
            continue
        proof_item = {
            "source_unit": unit,
            "post_id": post_id,
            "source_version": f"rev-{post_id}",
            "receipt_id": f"synthetic-rcpt-{post_id}",
            "text_sha256": text_sha256,
            "word_count": count,
            "candidate_bundle_sha256": bundle_sha256,
            "snapshot_sha256": hashlib.sha256(f"snapshot-{unit}".encode()).hexdigest(),
            "source_binding_pass": True,
            "proof_id": "synthetic-wp-snapshot-1",
            "rights_status": RIGHTS,
        }
        if unit in proof_source_overrides:
            for key, value in proof_source_overrides[unit].items():
                if value is _OMIT:
                    proof_item.pop(key, None)
                else:
                    proof_item[key] = value
        proof_sources.append(proof_item)
        if duplicate_proof_unit == unit:
            proof_sources.append(dict(proof_item))
    proof_sources.extend(extra_proof_sources)
    proof_index = {
        "schema": PROOF_INDEX_SCHEMA,
        "status": "candidate_only_not_runtime",
        "proof_id": "synthetic-wp-snapshot-1",
        "source_origin": "wordpress_current_snapshot",
        "captured_at": "2026-12-30T12:00:00Z",
        "rights_status": RIGHTS,
        "source_binding_pass": True,
        "source_count": len(proof_sources),
        "candidate_bundle_sha256": bundle_sha256,
        "sources": proof_sources,
    }
    for key, value in proof_index_overrides.items():
        if value is _OMIT:
            proof_index.pop(key, None)
        else:
            proof_index[key] = value
    proof_path = tmp_path / "current-source-proof.json"
    proof_raw = json.dumps(proof_index).encode()
    proof_path.write_bytes(proof_raw)
    proof_digest = hashlib.sha256(proof_raw).hexdigest()
    proof = {
        "proof_id": "synthetic-wp-snapshot-1",
        "proof_sha256": proof_digest,
        "source_origin": "wordpress_current_snapshot",
        "captured_at": "2026-12-30T12:00:00Z",
    }
    for key, value in proof_overrides.items():
        if value is _OMIT:
            proof.pop(key, None)
        else:
            proof[key] = value
    sources = {}
    for unit, (post_id, text_sha256, count) in unit_meta.items():
        receipt_id = f"synthetic-rcpt-{post_id}"
        receipt = {
            "receipt_id": receipt_id,
            "proof_id": proof.get("proof_id", "synthetic-wp-snapshot-1"),
            "proof_sha256": proof.get("proof_sha256", proof_digest),
            "source_unit": unit,
            "post_id": post_id,
            "source_version": f"rev-{post_id}",
            "text_sha256": text_sha256,
        }
        if unit in receipt_overrides:
            for key, value in receipt_overrides[unit].items():
                if value is _OMIT:
                    receipt.pop(key, None)
                else:
                    receipt[key] = value
        provenance = {
            "current_source_status": "CURRENT_WP_VERSION_VERIFIED",
            "historical_original_status": "HISTORICAL_ORIGINAL_UNVERIFIED",
            "proof_id": proof.get("proof_id", "synthetic-wp-snapshot-1"),
            "proof_sha256": proof.get("proof_sha256", proof_digest),
            "receipt_id": receipt.get("receipt_id", receipt_id),
        }
        if unit in provenance_overrides:
            for key, value in provenance_overrides[unit].items():
                if value is _OMIT:
                    provenance.pop(key, None)
                else:
                    provenance[key] = value
        record = {
            "source_unit": unit,
            "post_id": post_id,
            "source_version": f"rev-{post_id}",
            "receipt": receipt,
            "provenance": provenance,
            "rights_status": RIGHTS,
            "word_count": count,
            "text_sha256": text_sha256,
        }
        if unit in source_overrides:
            for key, value in source_overrides[unit].items():
                if value is _OMIT:
                    record.pop(key, None)
                else:
                    record[key] = value
        sources[unit] = record
    payload = {
        "schema": SCHEMA_V2,
        "status": "candidate_only_not_runtime",
        "current_source_proof": proof,
        "memberships": memberships,
        "sources": list(sources.values()),
    }
    for key, value in manifest_overrides.items():
        if value is _OMIT:
            payload.pop(key, None)
        else:
            payload[key] = value
    manifest = tmp_path / "manifest-v2.json"
    raw = json.dumps(payload).encode()
    manifest.write_bytes(raw)
    return manifest, hashlib.sha256(raw).hexdigest(), proof_path, proof_digest


@pytest.mark.parametrize(
    "historical_status",
    [
        "HISTORICAL_ORIGINAL_UNVERIFIED",
        "HISTORICAL_ORIGINAL_UNKNOWN",
        "UNVERIFIED",
        "UNKNOWN",
        "VERIFIED",
    ],
)
def test_v2_two_axis_provenance_accepts_bound_verified_current_and_historical_unknown(
    tmp_path, historical_status
):
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        tmp_path,
        provenance_overrides={"wp_post_1": {"historical_original_status": historical_status}},
    )
    memberships, documents = _load_candidate(
        tmp_path,
        manifest,
        digest,
        proof_path=proof_path,
        expected_proof_digest=proof_digest,
    )
    training, holdouts, _ = _split(memberships, documents)
    assert holdouts == {"profile-a": "wp_post_2", "profile-b": "wp_post_4"}
    assert training == {"profile-a": ["wp_post_1", "wp_post_3"],
                        "profile-b": ["wp_post_1", "wp_post_5"]}


@pytest.mark.parametrize(
    ("kwargs", "pattern"),
    [
        ({"manifest_overrides": {"current_source_proof": _OMIT}}, "current_source_proof"),
        ({"proof_overrides": {"proof_id": "unverified-snap"}}, "current_source_proof"),
        ({"proof_overrides": {"proof_sha256": "not-a-sha256"}}, "current_source_proof"),
        ({"proof_overrides": {"source_origin": "external_scrape"}}, "current_source_proof"),
        ({"proof_overrides": {"captured_at": "unknown"}}, "captured_at"),
        ({"proof_overrides": {"extra": "unexpected"}}, "current_source_proof"),
        (
            {"source_overrides": {
                "wp_post_1": {"provenance_status": "CURRENT_WP_VERSION_HISTORICAL_ORIGINAL_UNVERIFIED"}
            }},
            "Legacy provenance_status",
        ),
        (
            {"source_overrides": {"wp_post_1": {"source_version": "unverified-rev-1"}}},
            "source_version",
        ),
        (
            {"source_overrides": {"wp_post_1": {"receipt": "bare-string-receipt"}}},
            "structured receipt",
        ),
        (
            {"source_overrides": {"wp_post_1": {"rights_status": "UNKNOWN"}}},
            "rights",
        ),
        (
            {"source_overrides": {"wp_post_1": {"consent_scope": "EXTERNAL"}}},
            "rights",
        ),
        (
            {"manifest_overrides": {"public": True}},
            "public|runtime",
        ),
        (
            {"manifest_overrides": {"runtime_eligible": True}},
            "public|runtime",
        ),
    ],
)
def test_v2_rejects_missing_proof_legacy_field_and_disallowed_scope(tmp_path, kwargs, pattern):
    manifest, digest, proof_path, proof_digest = _candidate_v2(tmp_path, **kwargs)
    with pytest.raises(Hold, match=pattern):
        _load_candidate(
            tmp_path,
            manifest,
            digest,
            proof_path=proof_path,
            expected_proof_digest=proof_digest,
        )


@pytest.mark.parametrize(
    "provenance_override",
    [
        {"current_source_status": _OMIT},
        {"current_source_status": ""},
        {"current_source_status": "UNKNOWN"},
        {"current_source_status": "UNVERIFIED"},
        {"current_source_status": "not_verified"},
        {"current_source_status": "CURRENT_WP_VERSION_HISTORICAL_ORIGINAL_UNVERIFIED"},
        {"historical_original_status": _OMIT},
        {"historical_original_status": ""},
        {"historical_original_status": "DISPUTED"},
        {"historical_original_status": "EXTERNAL"},
        {"historical_original_status": "REJECTED"},
        {"historical_original_status": "INVALID"},
        {"historical_original_status": "PENDING"},
        {"proof_id": "other-snapshot"},
        {"proof_sha256": "c" * 64},
        {"receipt_id": "synthetic-rcpt-999"},
        {"unexpected": "value"},
    ],
)
def test_v2_rejects_invalid_or_unbound_two_axis_provenance(tmp_path, provenance_override):
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        tmp_path, provenance_overrides={"wp_post_1": provenance_override}
    )
    with pytest.raises(Hold, match="provenance"):
        _load_candidate(
            tmp_path,
            manifest,
            digest,
            proof_path=proof_path,
            expected_proof_digest=proof_digest,
        )


@pytest.mark.parametrize(
    "receipt_override",
    [
        {"receipt_id": "unverified-rcpt"},
        {"proof_id": "other-snapshot"},
        {"proof_sha256": "c" * 64},
        {"source_unit": "wp_post_2"},
        {"post_id": 2},
        {"post_id": True},
        {"source_version": "rev-999"},
        {"text_sha256": "d" * 64},
        {"captured_at": "pending"},
        {"unexpected": "value"},
    ],
)
def test_v2_rejects_invalid_or_unbound_receipt(tmp_path, receipt_override):
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        tmp_path, receipt_overrides={"wp_post_1": receipt_override}
    )
    with pytest.raises(Hold, match="receipt"):
        _load_candidate(
            tmp_path,
            manifest,
            digest,
            proof_path=proof_path,
            expected_proof_digest=proof_digest,
        )


def test_v2_rejects_tampered_source_bytes_even_with_bound_manifest(tmp_path):
    manifest, digest, proof_path, proof_digest = _candidate_v2(tmp_path)
    (tmp_path / "profile-a" / "wp_post_1.txt").write_text("tampered", encoding="utf-8")
    with pytest.raises(Hold, match="SHA-256"):
        _load_candidate(
            tmp_path,
            manifest,
            digest,
            proof_path=proof_path,
            expected_proof_digest=proof_digest,
        )


def test_v2_rejects_absent_proof_or_wrong_proof_digest(tmp_path):
    manifest, digest, proof_path, proof_digest = _candidate_v2(tmp_path)
    with pytest.raises(Hold, match="local current-source proof file"):
        _load_candidate(tmp_path, manifest, digest)
    with pytest.raises(Hold, match="pinned current-source proof SHA-256"):
        _load_candidate(tmp_path, manifest, digest, proof_path=proof_path)
    with pytest.raises(Hold, match="pinned current-source proof SHA-256"):
        _load_candidate(
            tmp_path, manifest, digest,
            proof_path=proof_path, expected_proof_digest="not-a-sha256",
        )
    with pytest.raises(Hold, match="Missing or invalid private current-source proof file"):
        _load_candidate(
            tmp_path, manifest, digest,
            proof_path=tmp_path / "absent-proof.json", expected_proof_digest=proof_digest,
        )
    with pytest.raises(Hold, match="authenticated SHA-256"):
        _load_candidate(
            tmp_path, manifest, digest,
            proof_path=proof_path, expected_proof_digest="0" * 64,
        )
    proof_path.write_text('{"tampered": true}', encoding="utf-8")
    with pytest.raises(Hold, match="authenticated SHA-256"):
        _load_candidate(
            tmp_path, manifest, digest,
            proof_path=proof_path, expected_proof_digest=proof_digest,
        )


def test_v2_rejects_self_consistent_fake_manifest_referencing_different_proof(tmp_path):
    invented_dir = tmp_path / "invented"
    invented_dir.mkdir()
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        invented_dir, proof_overrides={"proof_sha256": "a" * 64}
    )
    with pytest.raises(Hold, match="does not match the authenticated proof file"):
        _load_candidate(
            invented_dir,
            manifest,
            digest,
            proof_path=proof_path,
            expected_proof_digest=proof_digest,
        )

    dir_a = tmp_path / "proof_a"
    dir_b = tmp_path / "proof_b"
    dir_a.mkdir()
    dir_b.mkdir()
    _, _, proof_a, proof_a_digest = _candidate_v2(
        dir_a, proof_index_overrides={"captured_at": "2026-12-30T10:00:00Z"}
    )
    manifest_b, digest_b, _, _ = _candidate_v2(
        dir_b, proof_index_overrides={"captured_at": "2026-12-30T11:00:00Z"}
    )
    with pytest.raises(Hold, match="does not match the authenticated proof file"):
        _load_candidate(
            dir_b,
            manifest_b,
            digest_b,
            proof_path=proof_a,
            expected_proof_digest=proof_a_digest,
        )


def test_v2_proof_file_enforces_private_path_and_unique_json_keys(tmp_path, monkeypatch):
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    manifest, digest, proof_path, proof_digest = _candidate_v2(real_dir)

    link_proof = tmp_path / "linked-proof.json"
    link_proof.symlink_to(proof_path)
    with pytest.raises(Hold, match="symbolic links"):
        _load_candidate(
            real_dir, manifest, digest,
            proof_path=link_proof, expected_proof_digest=proof_digest,
        )

    repo_dir = tmp_path / "repo" / "tmp"
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    repo_dir.mkdir(parents=True)
    repo_proof = repo_dir / "proof.json"
    repo_proof.write_bytes(proof_path.read_bytes())
    with pytest.raises(Hold, match="Git worktrees"):
        _load_candidate(
            real_dir, manifest, digest,
            proof_path=repo_proof, expected_proof_digest=proof_digest,
        )

    dup_dir = tmp_path / "dup"
    dup_dir.mkdir()
    dup_proof = dup_dir / "dup-proof.json"
    dup_raw = b'{"source_binding_pass": false, "source_binding_pass": true}'
    dup_proof.write_bytes(dup_raw)
    dup_digest = hashlib.sha256(dup_raw).hexdigest()
    dup_manifest, dup_manifest_digest, _, _ = _candidate_v2(
        dup_dir, proof_overrides={"proof_sha256": dup_digest}
    )
    with pytest.raises(Hold, match="Duplicate JSON key"):
        _load_candidate(
            dup_dir, dup_manifest, dup_manifest_digest,
            proof_path=dup_proof, expected_proof_digest=dup_digest,
        )

    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path / "ci_ws"))
    ci_proof = tmp_path / "ci_ws" / "proof.json"
    ci_proof.parent.mkdir()
    ci_proof.write_bytes(proof_path.read_bytes())
    with pytest.raises(Hold, match="CI workspaces"):
        _load_candidate(
            real_dir, manifest, digest,
            proof_path=ci_proof, expected_proof_digest=proof_digest,
        )


@pytest.mark.parametrize(
    ("kwargs", "pattern"),
    [
        ({"proof_index_overrides": {"schema": "wrong.proof.schema.v1"}}, "schema"),
        ({"proof_index_overrides": {"source_binding_pass": False}}, "source binding"),
        ({"proof_index_overrides": {"source_binding_pass": 1}}, "source binding"),
        ({"proof_index_overrides": {"source_binding_pass": "true"}}, "source binding"),
        ({"proof_index_overrides": {"source_count": 99}}, "source_count"),
        ({"proof_index_overrides": {"source_count": True}}, "source_count"),
        ({"proof_index_overrides": {"source_origin": "other_origin"}}, "origin"),
        ({"proof_index_overrides": {"proof_id": "other-snapshot-id"}}, "proof_id"),
        ({"proof_index_overrides": {"rights_status": "PUBLIC_OK"}}, "rights|consent"),
        ({"proof_index_overrides": {"consent_scope": "PUBLIC"}}, "rights|consent"),
        ({"proof_index_overrides": {"public": True}}, "public|runtime"),
        ({"proof_index_overrides": {"runtime_eligible": True}}, "public|runtime"),
        ({"proof_index_overrides": {"status": "runtime_ready"}}, "status"),
        ({"proof_index_overrides": {"candidate_bundle_sha256": "not-a-sha256"}}, "candidate_bundle_sha256"),
        ({"proof_source_overrides": {"wp_post_1": {"source_binding_pass": False}}}, "source binding"),
        ({"proof_source_overrides": {"wp_post_1": {"source_binding_pass": 1}}}, "source binding"),
        ({"proof_source_overrides": {"wp_post_1": {"candidate_bundle_sha256": "f" * 64}}}, "digest"),
        ({"proof_source_overrides": {"wp_post_1": {"snapshot_sha256": "not-a-sha256"}}}, "digest"),
        ({"proof_source_overrides": {"wp_post_1": {"rights_status": "PUBLIC_OK"}}}, "rights"),
    ],
)
def test_v2_rejects_invalid_proof_index_schema_binding_origin_and_scope(tmp_path, kwargs, pattern):
    manifest, digest, proof_path, proof_digest = _candidate_v2(tmp_path, **kwargs)
    with pytest.raises(Hold, match=pattern):
        _load_candidate(
            tmp_path,
            manifest,
            digest,
            proof_path=proof_path,
            expected_proof_digest=proof_digest,
        )


def test_v2_rejects_manifest_proof_mismatches_in_version_receipt_text_and_word_count(tmp_path):
    ver_dir = tmp_path / "version"
    ver_dir.mkdir()
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        ver_dir,
        source_overrides={"wp_post_1": {"source_version": "rev-999"}},
        receipt_overrides={"wp_post_1": {"source_version": "rev-999"}},
    )
    with pytest.raises(Hold, match="authenticated current-source proof index"):
        _load_candidate(
            ver_dir, manifest, digest,
            proof_path=proof_path, expected_proof_digest=proof_digest,
        )

    rcpt_dir = tmp_path / "receipt"
    rcpt_dir.mkdir()
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        rcpt_dir,
        receipt_overrides={"wp_post_1": {"receipt_id": "synthetic-rcpt-999"}},
    )
    with pytest.raises(Hold, match="authenticated current-source proof index"):
        _load_candidate(
            rcpt_dir, manifest, digest,
            proof_path=proof_path, expected_proof_digest=proof_digest,
        )

    text_dir = tmp_path / "text"
    text_dir.mkdir()
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        text_dir,
        proof_source_overrides={"wp_post_1": {"text_sha256": "c" * 64}},
    )
    with pytest.raises(Hold, match="authenticated current-source proof index"):
        _load_candidate(
            text_dir, manifest, digest,
            proof_path=proof_path, expected_proof_digest=proof_digest,
        )

    wc_dir = tmp_path / "word_count"
    wc_dir.mkdir()
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        wc_dir,
        word_counts={"wp_post_1": 305},
        proof_source_overrides={"wp_post_1": {"word_count": 300}},
    )
    with pytest.raises(Hold, match="authenticated current-source proof index"):
        _load_candidate(
            wc_dir, manifest, digest,
            proof_path=proof_path, expected_proof_digest=proof_digest,
        )


def test_v2_rejects_missing_extra_and_duplicate_proof_sources(tmp_path):
    missing_dir = tmp_path / "missing"
    missing_dir.mkdir()
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        missing_dir, omit_proof_units=("wp_post_1",)
    )
    with pytest.raises(Hold, match="missing from current-source proof index"):
        _load_candidate(
            missing_dir, manifest, digest,
            proof_path=proof_path, expected_proof_digest=proof_digest,
        )

    extra_dir = tmp_path / "extra"
    extra_dir.mkdir()
    extra_source = {
        "source_unit": "wp_post_99",
        "post_id": 99,
        "source_version": "rev-99",
        "receipt_id": "synthetic-rcpt-99",
        "text_sha256": "d" * 64,
        "word_count": 300,
        "candidate_bundle_sha256": "e" * 64,
        "snapshot_sha256": "f" * 64,
        "source_binding_pass": True,
        "proof_id": "synthetic-wp-snapshot-1",
        "rights_status": RIGHTS,
    }
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        extra_dir, extra_proof_sources=(extra_source,)
    )
    with pytest.raises(Hold, match="extra unreferenced source records"):
        _load_candidate(
            extra_dir, manifest, digest,
            proof_path=proof_path, expected_proof_digest=proof_digest,
        )

    dup_unit_dir = tmp_path / "dup_unit"
    dup_unit_dir.mkdir()
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        dup_unit_dir, duplicate_proof_unit="wp_post_1"
    )
    with pytest.raises(Hold, match="Duplicate source_unit"):
        _load_candidate(
            dup_unit_dir, manifest, digest,
            proof_path=proof_path, expected_proof_digest=proof_digest,
        )

    dup_rcpt_dir = tmp_path / "dup_rcpt"
    dup_rcpt_dir.mkdir()
    manifest, digest, proof_path, proof_digest = _candidate_v2(
        dup_rcpt_dir,
        proof_source_overrides={"wp_post_2": {"receipt_id": "synthetic-rcpt-1"}},
    )
    with pytest.raises(Hold, match="Duplicate receipt_id"):
        _load_candidate(
            dup_rcpt_dir, manifest, digest,
            proof_path=proof_path, expected_proof_digest=proof_digest,
        )


def test_v1_rejects_v2_proof_arguments(tmp_path):
    manifest, digest = _candidate(tmp_path)
    with pytest.raises(Hold, match="only supported for v2"):
        _load_candidate(tmp_path, manifest, digest, proof_path=tmp_path / "proof.json")
    with pytest.raises(Hold, match="only supported for v2"):
        _load_candidate(tmp_path, manifest, digest, expected_proof_digest="a" * 64)


def test_v2_cli_accepts_proof_flags_and_retains_attest_requirement(tmp_path, monkeypatch, capsys):
    for name in (*CI_ENV_VARS, "GITHUB_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    cand_dir = tmp_path / "cand"
    cand_dir.mkdir()
    manifest, digest, proof_path, proof_digest = _candidate_v2(cand_dir)
    brief = tmp_path / "brief.txt"
    brief.write_text("Synthetic brief.", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main([
            "--candidate", str(cand_dir),
            "--manifest", str(manifest),
            "--manifest-sha256", digest,
            "--current-source-proof", str(proof_path),
            "--current-source-proof-sha256", proof_digest,
            "--brief", str(brief),
            "--model", "qwen2.5:1.5b",
            "--output", str(tmp_path / "out"),
        ])
    assert exc.value.code == 2
    if os.name == "posix":
        assert "attest" in capsys.readouterr().err
