"""Synthetic coverage of private candidate admission and global split rules."""

import hashlib
import json

import pytest

from validation.private_paired_voice import RIGHTS, SCHEMA, Hold, _load_candidate, _split


def _candidate(tmp_path):
    memberships = {
        "profile-a": ["wp_post_1", "wp_post_2", "wp_post_3"],
        "profile-b": ["wp_post_1", "wp_post_4", "wp_post_5"],
    }
    sources = {}
    for profile, units in memberships.items():
        directory = tmp_path / profile
        directory.mkdir()
        for unit in units:
            text = " ".join(f"synthetic{unit[-1]}word{index}" for index in range(300))
            raw = text.encode()
            (directory / f"{unit}.txt").write_bytes(raw)
            sources[unit] = {"source_unit": unit, "rights_status": RIGHTS,
                             "word_count": 300, "text_sha256": hashlib.sha256(raw).hexdigest()}
    manifest = tmp_path / "manifest.json"
    raw = json.dumps({"schema": SCHEMA, "status": "candidate_only_not_runtime",
                      "memberships": memberships, "sources": list(sources.values())}).encode()
    manifest.write_bytes(raw)
    return manifest, hashlib.sha256(raw).hexdigest()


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
