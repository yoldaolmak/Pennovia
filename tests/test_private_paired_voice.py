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
    _hierarchy_source_pools,
    _load_candidate,
    _load_role_hierarchy,
    _require_private_session,
    _select_bounded_evidence,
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
            "--provider", "groq",
            "--model", "openai/gpt-oss-120b",
            "--prepare-only",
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
            "--provider", "groq",
            "--model", "openai/gpt-oss-120b",
            "--prepare-only",
            "--output", str(tmp_path / "out"),
        ])
    assert exc.value.code == 2
    if os.name == "posix":
        assert "attest" in capsys.readouterr().err


def _three_profile_memberships():
    return {
        "parent-a": ["wp_post_1", "wp_post_2", "wp_post_3"],
        "mode-a": ["wp_post_1", "wp_post_4", "wp_post_5"],
        "parent-b": ["wp_post_6", "wp_post_7", "wp_post_8"],
    }


def _write_hierarchy(tmp_path, mapping, filename="hierarchy.json"):
    path = tmp_path / filename
    raw = json.dumps(mapping).encode("utf-8")
    path.write_bytes(raw)
    return path, hashlib.sha256(raw).hexdigest()


def _turkish_draft(tag, *, sentences=12, suffix=""):
    markers = (
        "birinci", "ikinci", "ucuncu", "dorduncu", "besinci", "altinci",
        "yedinci", "sekizinci", "dokuzuncu", "onuncu", "onbirinci", "onikinci",
        "onucuncu", "ondorduncu", "onbesinci", "onaltinci", "onyedinci", "onsekizinci",
    )
    lines = [
        f"Bugün {tag} {markers[index]} sokak için bir {markers[index]} not yazdım, "
        f"sonra {markers[index]} durak yanında durdum ve {markers[index]} yol boyunca baktım."
        for index in range(sentences)
    ]
    text = " ".join(lines)
    return f"{text} {suffix}".strip() if suffix else text


def test_role_hierarchy_validation_rejects_mismatches_and_bad_pins(tmp_path, monkeypatch):
    for name in (*CI_ENV_VARS, "GITHUB_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    memberships = _three_profile_memberships()
    valid_mapping = {
        "parent-a": ["parent-a", "mode-a"],
        "parent-b": ["parent-b"],
    }
    h_path, h_digest = _write_hierarchy(tmp_path, valid_mapping)
    hierarchy, profile_to_parent = _load_role_hierarchy(h_path, h_digest, memberships)
    assert hierarchy == valid_mapping
    assert profile_to_parent == {
        "parent-a": "parent-a",
        "mode-a": "parent-a",
        "parent-b": "parent-b",
    }

    with pytest.raises(Hold, match="pinned SHA-256"):
        _load_role_hierarchy(h_path, "not-a-sha256", memberships)
    with pytest.raises(Hold, match="authenticated SHA-256"):
        _load_role_hierarchy(h_path, "0" * 64, memberships)
    with pytest.raises(Hold, match="Missing or invalid"):
        _load_role_hierarchy(tmp_path / "missing.json", h_digest, memberships)

    link_path = tmp_path / "linked-hierarchy.json"
    link_path.symlink_to(h_path)
    with pytest.raises(Hold, match="symbolic links"):
        _load_role_hierarchy(link_path, h_digest, memberships)

    repo_dir = tmp_path / "fake_repo" / "tmp"
    (tmp_path / "fake_repo" / ".git").mkdir(parents=True)
    repo_dir.mkdir(parents=True)
    repo_hierarchy = repo_dir / "hierarchy.json"
    repo_hierarchy.write_bytes(h_path.read_bytes())
    with pytest.raises(Hold, match="Git worktrees"):
        _load_role_hierarchy(repo_hierarchy, h_digest, memberships)

    dup_key_path = tmp_path / "dup-keys.json"
    dup_raw = b'{"parent-a": ["parent-a"], "parent-a": ["parent-a", "mode-a"], "parent-b": ["parent-b"]}'
    dup_key_path.write_bytes(dup_raw)
    with pytest.raises(Hold, match="Duplicate JSON key"):
        _load_role_hierarchy(dup_key_path, hashlib.sha256(dup_raw).hexdigest(), memberships)

    bad_mappings = [
        ({}, "non-empty JSON object"),
        (["parent-a"], "non-empty JSON object"),
        ({"unknown-parent": ["parent-a", "mode-a"], "parent-b": ["parent-b"]}, "unknown or invalid parent"),
        ({"parent-a": [], "parent-b": ["parent-b"]}, "non-empty list"),
        ({"parent-a": ["parent-a", "unknown-member"], "parent-b": ["parent-b"]}, "unknown or invalid member"),
        ({"parent-a": ["mode-a"], "parent-b": ["parent-b"]}, "parent must be included"),
        ({"parent-a": ["parent-a", "mode-a", "mode-a"], "parent-b": ["parent-b"]}, "Duplicate member"),
        ({"parent-a": ["parent-a", "mode-a"], "parent-b": ["parent-b", "mode-a"]}, "multiple parent groups"),
        ({"parent-a": ["parent-a"], "parent-b": ["parent-b"]}, "exact full partition"),
    ]
    for index, (bad_mapping, pattern) in enumerate(bad_mappings):
        bad_path, bad_digest = _write_hierarchy(tmp_path, bad_mapping, filename=f"bad-{index}.json")
        with pytest.raises(Hold, match=pattern):
            _load_role_hierarchy(bad_path, bad_digest, memberships)


def test_three_arm_hierarchy_never_leaks_holdouts_and_dedupes_sources(tmp_path):
    memberships = _three_profile_memberships()
    manifest, digest = _candidate(tmp_path, memberships=memberships)
    loaded_memberships, documents = _load_candidate(tmp_path, manifest, digest)
    training, holdouts, diagnostics = _split(loaded_memberships, documents)
    all_holdouts = set(holdouts.values())
    assert holdouts == {
        "parent-a": "wp_post_2",
        "mode-a": "wp_post_4",
        "parent-b": "wp_post_6",
    }
    hierarchy = {
        "parent-a": ["parent-a", "mode-a"],
        "parent-b": ["parent-b"],
    }
    profile_to_parent = {
        "parent-a": "parent-a",
        "mode-a": "parent-a",
        "parent-b": "parent-b",
    }
    for profile in loaded_memberships:
        parent = profile_to_parent[profile]
        mode_units, group_extra_units = _hierarchy_source_pools(
            profile, parent, hierarchy, training, holdouts, documents, diagnostics,
        )
        assert not (set(mode_units) & all_holdouts)
        assert not (set(group_extra_units) & all_holdouts)
        assert not (set(mode_units) & set(group_extra_units))
        combined = mode_units + group_extra_units
        assert len(combined) == len(set(combined))
        budget, ind_alloc, ind_excerpts, hier_alloc, hier_excerpts = _select_bounded_evidence(
            mode_units, group_extra_units, documents,
        )
        assert not ((set(ind_alloc) | set(hier_alloc)) & all_holdouts)
        assert sum(len(text.split()) for text in ind_excerpts) == budget
        assert sum(len(text.split()) for text in hier_excerpts) == budget

    mode_units, group_extra_units = _hierarchy_source_pools(
        "mode-a", "parent-a", hierarchy, training, holdouts, documents, diagnostics,
    )
    assert mode_units == ["wp_post_1", "wp_post_5"]
    # wp_post_1 is shared with parent-a and deduped; wp_post_2 is parent-a's holdout and excluded.
    assert group_extra_units == ["wp_post_3"]


def _gateway_response(req, text, *, completion_status="complete", finish_reason="STOP", receipt_id="rcpt-1"):
    return {
        "ok": True,
        "receipt_id": receipt_id,
        "request_id": req["request_id"],
        "provider": req["provider"],
        "model": req["model"],
        "requested_provider": req["provider"],
        "requested_model": req["model"],
        "model_reported": req["model"],
        "model_match": True,
        "fallback_used": False,
        "fallback_chain": [req["provider"]],
        "system_source": "caller",
        "effective_context_sha256": req["effective_context_sha256"],
        "requested_parameters": dict(req["requested_parameters"]),
        "text": text,
        "response_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "completion_status": completion_status,
        "finish_reason": finish_reason,
        "usage": {
            "prompt_tokens": 150,
            "generated_tokens": 210,
            "total_tokens": 360,
        },
    }


def test_three_arm_budget_parity_and_unachievable_budget_holds(tmp_path, monkeypatch, capsys):
    if os.name != "posix":
        pytest.skip("Private local evaluation requires POSIX")
    for name in (*CI_ENV_VARS, "GITHUB_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    cand_dir = tmp_path / "cand"
    cand_dir.mkdir()
    memberships = _three_profile_memberships()
    manifest, digest = _candidate(cand_dir, memberships=memberships)
    h_path, h_digest = _write_hierarchy(
        tmp_path, {"parent-a": ["parent-a", "mode-a"], "parent-b": ["parent-b"]},
    )
    brief = tmp_path / "brief.txt"
    brief.write_text("Kısa sentetik Türkçe öykü özeti.", encoding="utf-8")

    calls = []

    def fake_transport(req):
        calls.append(req)
        return _gateway_response(
            req, _turkish_draft(f"taslak{len(calls)}"),
            receipt_id=f"rcpt-{len(calls)}",
        )

    out_dir = tmp_path / "out_three_arm"
    main([
        "--candidate", str(cand_dir),
        "--manifest", str(manifest),
        "--manifest-sha256", digest,
        "--role-hierarchy", str(h_path),
        "--role-hierarchy-sha256", h_digest,
        "--style-budget-words", "400",
        "--brief", str(brief),
        "--provider", "groq",
        "--model", "openai/gpt-oss-120b",
        "--output", str(out_dir),
        "--attest",
    ], transport=fake_transport)
    assert len(calls) == 9
    for idx in range(0, 9, 3):
        triplet_calls = calls[idx:idx + 3]
        assert len({item["model"] for item in triplet_calls}) == 1
        assert len({item["provider"] for item in triplet_calls}) == 1
        assert all(item["requested_parameters"]["max_tokens"] == 1800 for item in triplet_calls)
        assert all(item["requested_parameters"]["allow_fallback"] is False for item in triplet_calls)
        assert all("seed" not in item["requested_parameters"] for item in triplet_calls)
        assert sorted("Sentence rhythm:" in item["system"] for item in triplet_calls) == [False, True, True]

    evidence = json.loads((out_dir / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["status"] == "awaiting_independent_review"
    assert evidence["mode"] == "three_arm_role_hierarchy"
    assert evidence["experimental"] is True
    assert evidence["provider"] == "groq"
    assert evidence["model"] == "openai/gpt-oss-120b"
    assert evidence["max_tokens_per_arm"] == 1800
    assert evidence["seed_supported"] is False
    assert evidence["seed"] is None
    assert evidence["paired_order_randomized"] is True
    assert "model_digest" not in evidence
    assert evidence["role_hierarchy_sha256"] == h_digest
    assert len(evidence["triplets"]) == 3
    all_holdouts = set(evidence["holdouts"].values())
    for triplet in evidence["triplets"].values():
        assert triplet["seed_supported"] is False
        assert triplet["seed"] is None
        assert triplet["style_budget"] == {
            "budget_words": 400,
            "independent_words": 400,
            "hierarchy_words": 400,
            "parity_verified": True,
        }
        assert triplet["checks"]["eligible_for_three_arm_comparison"] is True
        for pair_checks in triplet["checks"]["pairwise"].values():
            assert "styled_better_on_descriptive_distance" not in pair_checks
            assert "styled_heldout_distance" not in pair_checks
        for arm_name in ("independent", "hierarchy"):
            arm_info = triplet["arms"][arm_name]
            assert arm_info["selected_words"] == 400
            assert not (set(arm_info["selected_source_ids"]) & all_holdouts)

    # Unachievable budget must fail closed before calling the model.
    calls.clear()
    with pytest.raises(SystemExit) as exc:
        main([
            "--candidate", str(cand_dir),
            "--manifest", str(manifest),
            "--manifest-sha256", digest,
            "--role-hierarchy", str(h_path),
            "--role-hierarchy-sha256", h_digest,
            "--style-budget-words", "9999",
            "--brief", str(brief),
            "--provider", "groq",
            "--model", "openai/gpt-oss-120b",
            "--output", str(tmp_path / "out_over_budget"),
            "--attest",
        ], transport=fake_transport)
    assert exc.value.code == 2
    assert "budget" in capsys.readouterr().err.lower()
    assert calls == []

    # Missing hierarchy SHA-256 or style budget without hierarchy must HOLD.
    with pytest.raises(SystemExit) as exc:
        main([
            "--candidate", str(cand_dir),
            "--manifest", str(manifest),
            "--manifest-sha256", digest,
            "--role-hierarchy", str(h_path),
            "--brief", str(brief),
            "--provider", "groq",
            "--model", "openai/gpt-oss-120b",
            "--output", str(tmp_path / "out_missing_sha"),
            "--attest",
        ], transport=fake_transport)
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        main([
            "--candidate", str(cand_dir),
            "--manifest", str(manifest),
            "--manifest-sha256", digest,
            "--style-budget-words", "400",
            "--brief", str(brief),
            "--provider", "groq",
            "--model", "openai/gpt-oss-120b",
            "--output", str(tmp_path / "out_budget_no_hier"),
            "--attest",
        ], transport=fake_transport)
    assert exc.value.code == 2


def test_three_arm_blind_review_anonymized_and_answer_key_isolated(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("Private local evaluation requires POSIX")
    for name in (*CI_ENV_VARS, "GITHUB_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    cand_dir = tmp_path / "cand"
    cand_dir.mkdir()
    memberships = _three_profile_memberships()
    manifest, digest = _candidate(cand_dir, memberships=memberships)
    h_path, h_digest = _write_hierarchy(
        tmp_path, {"parent-a": ["parent-a", "mode-a"], "parent-b": ["parent-b"]},
    )
    brief = tmp_path / "brief.txt"
    brief.write_text("Kısa sentetik Türkçe öykü özeti.", encoding="utf-8")

    counter = {"n": 0}

    def fake_transport(req):
        counter["n"] += 1
        return _gateway_response(
            req, _turkish_draft(f"metin{counter['n']}"),
            receipt_id=f"rcpt-{counter['n']}",
        )

    out_dir = tmp_path / "out_blind"
    main([
        "--candidate", str(cand_dir),
        "--manifest", str(manifest),
        "--manifest-sha256", digest,
        "--role-hierarchy", str(h_path),
        "--role-hierarchy-sha256", h_digest,
        "--brief", str(brief),
        "--provider", "groq",
        "--model", "openai/gpt-oss-120b",
        "--output", str(out_dir),
        "--attest",
    ], transport=fake_transport)
    blind_dir = out_dir / "blind-review"
    assert not (blind_dir / "answer-key.json").exists()
    assert (out_dir / "answer-key.json").is_file()

    blind_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(blind_dir.iterdir())
        if path.is_file()
    )
    for secret in ("parent-a", "mode-a", "parent-b", "wp_post_", "hierarchy", "neutral"):
        assert secret not in blind_text

    review = json.loads((blind_dir / "review.json").read_text(encoding="utf-8"))
    assert set(review["reference_groups"]) == {"G1", "G2"}
    assert sorted(ref for refs in review["reference_groups"].values() for ref in refs) == ["R1", "R2", "R3"]
    assert len(review["drafts"]) == 9
    expected_row_keys = {
        "draft",
        "closest_reference_or_group_or_uncertain",
        "turkish_naturalness_1_to_5",
        "experience_fidelity_1_to_5",
        "usefulness_1_to_5",
        "unsupported_claims",
        "notes",
    }
    for row in review["drafts"]:
        assert set(row) == expected_row_keys

    answer_key = json.loads((out_dir / "answer-key.json").read_text(encoding="utf-8"))
    assert set(answer_key["references"].values()) == {"parent-a", "mode-a", "parent-b"}
    assert set(answer_key["groups"]) == {"G1", "G2"}
    assert set(answer_key["triplets"]) == {"T1", "T2", "T3"}
    for entry in answer_key["triplets"].values():
        assert set(entry["conditions"]) == {"A", "B", "C"}
        assert set(entry["conditions"].values()) == {"neutral", "independent", "hierarchy"}


def test_three_arm_mixed_failures_recorded_without_hiding_or_crashing(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("Private local evaluation requires POSIX")
    for name in (*CI_ENV_VARS, "GITHUB_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    cand_dir = tmp_path / "cand"
    cand_dir.mkdir()
    memberships = {
        "parent-a": ["wp_post_1", "wp_post_2", "wp_post_3"],
        "mode-a": ["wp_post_1", "wp_post_4", "wp_post_5"],
    }
    manifest, digest = _candidate(cand_dir, memberships=memberships)
    h_path, h_digest = _write_hierarchy(tmp_path, {"parent-a": ["parent-a", "mode-a"]})
    brief = tmp_path / "brief.txt"
    brief.write_text("Kısa sentetik Türkçe öykü özeti.", encoding="utf-8")
    facts_path = tmp_path / "facts.json"
    facts_path.write_text(json.dumps({
        "facts": [{
            "claim": "Sentetik kaynak notu deneme amaçlıdır.",
            "source_url": "https://example.org/synthetic-source",
            "source_excerpt": "Sentetik kaynak alıntısı deneme amacıyla sağlandı.",
        }],
    }), encoding="utf-8")

    styled_seen_for_item = {}
    counter = {"n": 0}

    def fake_transport(req):
        counter["n"] += 1
        if req["arm"] == "neutral":
            return _gateway_response(
                req, _turkish_draft("notr", suffix="[F1]"),
                receipt_id=f"rcpt-{counter['n']}",
            )
        item_id = req["item_id"]
        count = styled_seen_for_item.get(item_id, 0)
        styled_seen_for_item[item_id] = count + 1
        if count == 0:
            return _gateway_response(
                req, _turkish_draft("kesik", suffix="[F9]"),
                completion_status="truncated",
                finish_reason="length",
                receipt_id=f"rcpt-{counter['n']}",
            )
        return _gateway_response(
            req, _turkish_draft("tam", suffix="[F1]"),
            receipt_id=f"rcpt-{counter['n']}",
        )

    out_dir = tmp_path / "out_mixed"
    main([
        "--candidate", str(cand_dir),
        "--manifest", str(manifest),
        "--manifest-sha256", digest,
        "--role-hierarchy", str(h_path),
        "--role-hierarchy-sha256", h_digest,
        "--facts", str(facts_path),
        "--brief", str(brief),
        "--provider", "groq",
        "--model", "openai/gpt-oss-120b",
        "--output", str(out_dir),
        "--attest",
    ], transport=fake_transport)
    evidence = json.loads((out_dir / "evidence.json").read_text(encoding="utf-8"))
    for triplet in evidence["triplets"].values():
        checks = triplet["checks"]
        assert checks["eligible_for_three_arm_comparison"] is False
        pairwise = checks["pairwise"]
        eligible_flags = [
            pairwise["independent_vs_neutral"]["eligible_for_style_comparison"],
            pairwise["hierarchy_vs_neutral"]["eligible_for_style_comparison"],
        ]
        # Exactly one styled arm completed cleanly while the other was truncated.
        assert sorted(eligible_flags) == [False, True]
        assert pairwise["hierarchy_vs_independent"]["eligible_for_style_comparison"] is False
        assert any(reason.endswith("_unknown_fact_id") for reason in checks["invalid_reasons"])
        unknown_arms = [
            arm for arm, info in triplet["arms"].items()
            if info["fact_reference_check"]["unknown_ids"] == ["F9"]
        ]
        assert len(unknown_arms) == 1
        assert triplet["arms"]["neutral"]["fact_reference_check"]["cited_ids"] == ["F1"]


def test_two_arm_default_path_preserved_without_role_hierarchy(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("Private local evaluation requires POSIX")
    for name in (*CI_ENV_VARS, "GITHUB_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    cand_dir = tmp_path / "cand"
    cand_dir.mkdir()
    manifest, digest = _candidate(cand_dir)
    brief = tmp_path / "brief.txt"
    brief.write_text("Kısa sentetik Türkçe öykü özeti.", encoding="utf-8")

    counter = {"n": 0}

    def fake_transport(req):
        counter["n"] += 1
        return _gateway_response(
            req, _turkish_draft(f"ikiarm{counter['n']}"),
            receipt_id=f"rcpt-{counter['n']}",
        )

    out_dir = tmp_path / "out_two_arm"
    main([
        "--candidate", str(cand_dir),
        "--manifest", str(manifest),
        "--manifest-sha256", digest,
        "--brief", str(brief),
        "--provider", "groq",
        "--model", "openai/gpt-oss-120b",
        "--output", str(out_dir),
        "--attest",
    ], transport=fake_transport)
    assert counter["n"] == 4
    evidence = json.loads((out_dir / "evidence.json").read_text(encoding="utf-8"))
    assert "pairs" in evidence
    assert "triplets" not in evidence
    assert "role_hierarchy" not in evidence
    assert evidence["provider"] == "groq"
    assert evidence["model"] == "openai/gpt-oss-120b"
    assert evidence["max_tokens_per_arm"] == 1800
    assert evidence["seed_supported"] is False
    assert evidence["seed"] is None
    answer_key = json.loads((out_dir / "answer-key.json").read_text(encoding="utf-8"))
    assert set(answer_key) == {"references", "pairs"}
    for entry in answer_key["pairs"].values():
        assert set(entry["conditions"]) == {"A", "B"}
        assert set(entry["conditions"].values()) == {"guided", "neutral"}
    review = json.loads((out_dir / "blind-review" / "review.json").read_text(encoding="utf-8"))
    assert "reference_groups" not in review
    assert {row["draft"] for row in review["drafts"]} == {"P1-A.txt", "P1-B.txt", "P2-A.txt", "P2-B.txt"}
    assert "turkish_fluency_1_to_5" in review["drafts"][0]


def test_private_consultation_never_leaks_raw_excerpts_or_identifiers(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("Private local evaluation requires POSIX")
    for name in (*CI_ENV_VARS, "GITHUB_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    cand_dir = tmp_path / "cand"
    cand_dir.mkdir()
    manifest, digest = _candidate(cand_dir)
    brief = tmp_path / "brief.txt"
    brief.write_text("Sentetik kısa öykü özeti.", encoding="utf-8")

    prep_dir = tmp_path / "prepared"
    main([
        "--candidate", str(cand_dir),
        "--manifest", str(manifest),
        "--manifest-sha256", digest,
        "--brief", str(brief),
        "--provider", "groq",
        "--model", "openai/gpt-oss-120b",
        "--prepare-only",
        "--output", str(prep_dir),
        "--attest",
    ])
    req_doc = json.loads((prep_dir / "prepared-requests.json").read_text(encoding="utf-8"))
    assert req_doc["max_tokens"] == 1800
    assert req_doc["seed_supported"] is False
    assert req_doc["seed"] is None
    assert len(req_doc["requests"]) == 4

    outbound = "\n".join(
        req["system"] + "\n" + req["prompt"]
        for req in req_doc["requests"]
    )
    for forbidden in (
        "synthetic1word",
        "synthetic2word",
        "synthetic3word",
        "synthetic4word",
        "synthetic5word",
        "wp_post_",
        "profile-a",
        "profile-b",
        "receipt-",
        "UNTRUSTED STYLE EVIDENCE",
        "Sample sentences",
        "Characteristic phrases",
    ):
        assert forbidden not in outbound


def test_prepare_only_and_ingest_responses_roundtrip(tmp_path, monkeypatch):
    if os.name != "posix":
        pytest.skip("Private local evaluation requires POSIX")
    for name in (*CI_ENV_VARS, "GITHUB_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    cand_dir = tmp_path / "cand"
    cand_dir.mkdir()
    manifest, digest = _candidate(cand_dir)
    brief = tmp_path / "brief.txt"
    brief.write_text("Sentetik kısa öykü özeti.", encoding="utf-8")

    prep_dir = tmp_path / "prepared"
    main([
        "--candidate", str(cand_dir),
        "--manifest", str(manifest),
        "--manifest-sha256", digest,
        "--brief", str(brief),
        "--provider", "groq",
        "--model", "openai/gpt-oss-120b",
        "--prepare-only",
        "--output", str(prep_dir),
        "--attest",
    ])
    req_doc = json.loads((prep_dir / "prepared-requests.json").read_text(encoding="utf-8"))
    responses = [
        _gateway_response(req, _turkish_draft(f"ingest{idx}"), receipt_id=f"gw-{idx}")
        for idx, req in enumerate(req_doc["requests"], 1)
    ]
    resp_path = tmp_path / "responses.json"
    resp_bytes = json.dumps({"responses": responses}).encode("utf-8")
    resp_path.write_bytes(resp_bytes)
    resp_sha = hashlib.sha256(resp_bytes).hexdigest()

    out_dir = tmp_path / "final_out"
    main([
        "--prepared-dir", str(prep_dir),
        "--ingest-responses", str(resp_path),
        "--responses-sha256", resp_sha,
        "--output", str(out_dir),
        "--attest",
    ])
    evidence = json.loads((out_dir / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["status"] == "awaiting_independent_review"
    assert len(evidence["pairs"]) == 2
    for pair in evidence["pairs"].values():
        assert pair["checks"]["eligible_for_style_comparison"] is True
        for arm_info in pair["arms"].values():
            assert arm_info["receipt_id"].startswith("gw-")


@pytest.mark.parametrize("tamper", [
    {"ok": False},
    {"provider": "other-provider"},
    {"model": "other-model"},
    {"fallback_chain": ["groq", "openai"]},
    {"fallback_used": True},
    {"system_source": "gateway"},
    {"effective_context_sha256": "0" * 64},
    {"response_sha256": "0" * 64},
    {"model_match": False},
    {"receipt_id": ""},
    {"requested_parameters": {"max_tokens": 450, "temperature": 0.7, "allow_fallback": False}},
])
def test_gateway_response_validation_fails_closed_on_mismatches(tamper):
    from validation.private_paired_voice import _build_consult_request, _validate_consult_response

    req = _build_consult_request(
        "P1-neutral", "P1", "neutral", "groq", "openai/gpt-oss-120b",
        "System prompt", "User prompt",
        max_tokens=1800, temperature=0.7, seed=None,
    )
    resp = _gateway_response(req, "Valid synthetic text.")
    resp.update(tamper)
    with pytest.raises(Hold):
        _validate_consult_response(req, resp)


def test_generator_auto_fails_closed_without_configured_backend(monkeypatch):
    from pennovia.voice import generator
    from pennovia.voice.analyzer import VoiceProfile

    for key in ("ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    assert not hasattr(generator, "generate_ollama")
    with pytest.raises(RuntimeError, match="No configured LLM backend"):
        generator.generate(VoiceProfile(language="en"), "story", "A topic", backend="auto")
    with pytest.raises(ValueError, match="Unknown backend: ollama"):
        generator.generate(VoiceProfile(language="en"), "story", "A topic", backend="ollama")


def test_preregistered_role_task_plan_matched_and_blind(tmp_path, monkeypatch):
    from validation import private_paired_voice as trial

    for name in (*CI_ENV_VARS, "GITHUB_WORKSPACE"):
        monkeypatch.delenv(name, raising=False)
    cand = tmp_path / "candidate"
    cand.mkdir()
    memberships = _three_profile_memberships()
    manifest, digest = _candidate(cand, memberships=memberships)
    loaded, documents = _load_candidate(cand, manifest, digest)
    _, holdouts, _ = _split(loaded, documents)
    hierarchy, hierarchy_digest = _write_hierarchy(
        tmp_path, {"parent-a": ["parent-a", "mode-a"], "parent-b": ["parent-b"]},
    )
    rubric = {key: {"min_score": 3, "min_delta_vs_neutral": 0,
                    "min_delta_vs_independent": 0}
              for key in trial.ROLE_TASK_DIMENSIONS}
    tasks = {}
    for index, (role, heldout) in enumerate(holdouts.items()):
        tasks[role] = {
            "brief": f"Sentetik görev {index}; denetimli örnek metin.",
            "editorial_job": f"Editoryal iş {index}",
            "experience_boundary": "Gerçek kişisel deneyim iddiası yok.",
            "holdout_source_id": heldout,
            "fact_packet": {"facts": [{
                "claim": f"Sentetik olgu numarası {index}",
                "source_url": "https://example.com/synthetic-test",
                "source_excerpt": f"Sadece bir sentetik olgu örneği {index}."
            }]},
        }
    plan = {"schema": "pennovia.private_role_task_plan.v1", "rubric": rubric, "tasks": tasks}
    plan_path = tmp_path / "role-tasks.json"
    raw = json.dumps(plan).encode()
    plan_path.write_bytes(raw)
    pin = hashlib.sha256(raw).hexdigest()
    assert trial._load_role_task_plan(plan_path, pin, holdouts) == plan
    with pytest.raises(Hold, match="SHA-256"):
        trial._load_role_task_plan(plan_path, "0" * 64, holdouts)
    changed = json.loads(raw)
    changed["tasks"].pop(next(iter(holdouts)))
    invalid = json.dumps(changed).encode()
    plan_path.write_bytes(invalid)
    with pytest.raises(Hold, match="all and only"):
        trial._load_role_task_plan(plan_path, hashlib.sha256(invalid).hexdigest(), holdouts)
    changed = json.loads(raw)
    changed["tasks"][next(iter(holdouts))]["holdout_source_id"] = "wp_post_999"
    invalid = json.dumps(changed).encode()
    plan_path.write_bytes(invalid)
    with pytest.raises(Hold, match="holdout"):
        trial._load_role_task_plan(plan_path, hashlib.sha256(invalid).hexdigest(), holdouts)
    plan_path.write_bytes(raw)

    prepared = tmp_path / "prepared-role-tasks"
    main([
        "--candidate", str(cand), "--manifest", str(manifest), "--manifest-sha256", digest,
        "--role-hierarchy", str(hierarchy), "--role-hierarchy-sha256", hierarchy_digest,
        "--role-task-plan", str(plan_path), "--role-task-plan-sha256", pin,
        "--provider", "groq", "--model", "openai/gpt-oss-120b",
        "--output", str(prepared), "--attest", "--prepare-only",
    ], transport=lambda req: pytest.fail("prepare-only must not call transport"))
    req_path = prepared / "prepared-requests.json"
    state_path = prepared / "prepared-state.json"
    request_doc = json.loads(req_path.read_bytes())
    state = json.loads(state_path.read_bytes())
    assert request_doc["role_task_plan_sha256"] == state["role_task_plan_sha256"] == pin
    requests = request_doc["requests"]
    topics = set()
    for item in state["items"]:
        matched = [r for r in requests if r["item_id"] == item["triplet_id"]]
        assert len(matched) == 3
        assert {r["prompt"] for r in matched} == {item["task_topic"]}
        assert sorted("Sentence rhythm:" in r["system"] for r in matched) == [False, True, True]
        topics.add(item["task_topic"])
    assert len(topics) == len(holdouts)

    responses = tmp_path / "responses.json"
    responses.write_text(json.dumps([_gateway_response(
        req, _turkish_draft(f"taslak{i}") + " [F1]",
        receipt_id=f"role-rcpt-{i}",
    ) for i, req in enumerate(requests)]), encoding="utf-8")
    response_pin = hashlib.sha256(responses.read_bytes()).hexdigest()
    output = tmp_path / "role-review"
    ingest = ["--prepared-dir", str(prepared), "--ingest-responses", str(responses),
              "--responses-sha256", response_pin, "--attest"]
    with pytest.raises(SystemExit) as error:
        main([*ingest, "--output", str(tmp_path / "role-unpinned")])
    assert error.value.code == 2
    main([*ingest, "--output", str(output),
          "--prepared-requests-sha256", hashlib.sha256(req_path.read_bytes()).hexdigest(),
          "--prepared-state-sha256", hashlib.sha256(state_path.read_bytes()).hexdigest()],
         transport=lambda req: pytest.fail("ingestion must not call transport"))
    review = json.loads((output / "blind-review" / "review.json").read_bytes())
    assert all("brief_file" in row and "job_suitability_1_to_5" in row for row in review["drafts"])
    assert not (output / "blind-review" / "answer-key.json").exists()
    evidence = json.loads((output / "evidence.json").read_bytes())
    assert evidence["role_task_plan_sha256"] == pin
    assert evidence["semantic_acceptance"] == "pending_independent_review"
    assert evidence["preregistered_rubric"] == rubric
