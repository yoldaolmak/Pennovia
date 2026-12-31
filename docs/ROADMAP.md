# Pennovia — capability roadmap

## Scoped capability roadmaps

One public MIT author-voice engine (Core, CLI, local Studio). Preserve VoiceProfile v1, loopback-only Studio and draft exports. Existing v0.2.0 real-model trial demonstrates pipeline only; neutral control 83/100 vs guided 77/68 uncalibrated scores are adverse fidelity evidence. No real author superiority or deployment claim. First priority is measured voice fidelity, not a new engine.

These are addressable refinements of existing work, not an additional backlog.
All gates below are prospective. Read the current [contributor contract](../AGENTS.md)
and the relevant section. Use existing positive and negative regression checks,
independent review, exact revision and postmerge verification. No external
effect, credentials, new service, release, or license grant follows.

### Source Ingestion and Voice Profile

- Scope and evidence: Use lawful source material; preserve topic/genre/source separation and portable profile.
- Bounded acceptance: Independent exact source/consent, duplicate, insufficient and unrelated samples; stable schema; no identity inferred from profile.
- Subsequent use: verify actual independently reviewed outcome on the authorized
  scope. Retain failures, unknowns, and meaningful comparators. Do not infer
  commercial adoption or live release from tests.

### Voice-Guided Generation

- Scope and evidence: Preserve authored meaning while using profile through existing model interfaces.
- Bounded acceptance: Blind independent author/editor judgments vs strong neutral model, matched genre/topic/context; no synthetic score as fidelity or factual truth.
- Subsequent use: verify actual independently reviewed outcome on the authorized
  scope. Retain failures, unknowns, and meaningful comparators. Do not infer
  commercial adoption or live release from tests.

#### Private candidate evaluation

Run this only on an authorized local POSIX machine with Pennovia installed, using provider-neutral authorized ActoNet consultation (`--prepare-only` + `--ingest-responses` or an authorized `--consult-url` / host transport; no mandatory Ollama dependency). Keep the Graphova candidate directory, its manifest, the brief, any fact packet and the new output directory as real (non-symlink) paths outside Git worktrees and CI workspaces. Obtain the manifest SHA-256 from an independently authenticated handoff. Confirm each author's consent for internal refinement and local review, source lineage, and the declared redistribution restriction before using `--attest`. Outbound consultation requests use only aggregated statistical style descriptors plus the brief/fact leads—never raw private excerpts, `sample_sentences`, `signature_phrases`, author labels, source IDs/URLs, or holdout text. Matched arms use identical `--provider`, `--model`, `--max-tokens` (default `1800`), `--temperature` (default `0.7`), `allow_fallback: false`, and `system_source: "caller"`, with randomized arm order and explicit seed disclosure (`seed_supported: false` when omitted). The command checks the pinned manifest, Graphova materializer source records (`source_unit`, matching positive `post_id`, `source_version`, `receipt`, verified provenance, `rights_status` set to `INTERNAL_REFINEMENT_ONLY_NO_REDISTRIBUTION`, `text_sha256`, and `word_count >= 300`), and source bytes without fabricating missing evidence. The operator establishes authorization.

**Manifest versions and local-only two-axis provenance adapter:**
- `graphova.private_voice_candidate_manifest.v1` requires a single positive `provenance_status` string and continues to reject ambiguous legacy literals such as `CURRENT_WP_VERSION_HISTORICAL_ORIGINAL_UNVERIFIED`.
- `graphova.private_voice_candidate_manifest.v2` supports two-axis source provenance when the contemporary WordPress version is independently verified while the historical original remains unknown or unverified. A `v2` manifest must declare top-level `current_source_proof` (`proof_id`, 64-hex `proof_sha256`, `source_origin`, optional `captured_at`), omit legacy `provenance_status`, and for every source provide:
  - structured `receipt` (`receipt_id`, `proof_id`, `proof_sha256`, `source_unit`, `post_id`, `source_version`, `text_sha256`, optional `captured_at`) exact-bound to `current_source_proof` and the source record, and
  - structured `provenance` (`current_source_status`, `historical_original_status`, `proof_id`, `proof_sha256`, `receipt_id`) exact-bound to `current_source_proof` and `receipt`, where `current_source_status` is positively verified and `historical_original_status` is either positively verified or explicitly unknown/unverified (never disputed, external, rejected, invalid, or pending).
- For `v2` manifests, `private-local` fails closed unless the caller also supplies `--current-source-proof` (a real non-symlink local file outside Git worktrees and CI workspaces) and its separately pinned `--current-source-proof-sha256`. The actual proof file byte hash must match both the external pin and the manifest's `current_source_proof.proof_sha256`. The proof JSON (parsed with duplicate-key rejection) must declare schema `decivate.private_current_source_proof_index.v1`, `source_binding_pass: true`, exact `source_count`, matching `proof_id` and `source_origin`, `rights_status` set to `INTERNAL_REFINEMENT_ONLY_NO_REDISTRIBUTION`, a valid `candidate_bundle_sha256`, and a unique per-source record (`source_unit`, `post_id`, `source_version`, `receipt_id`, `text_sha256`, `word_count`, matching `candidate_bundle_sha256`, valid `snapshot_sha256`, and `source_binding_pass: true`) matching every manifest source record with no missing or extra sources. This proof index is **operator-authenticated local evidence**, not cryptographic origin or authorship verification; current-source proof byte authentication is independent of historical originality (preserved separately in `historical_original_status`), and `--attest` remains required.
- To use `v2` without creating a second corpus owner or modifying Graphova, run a local-only projection in your private non-Git handoff directory that maps the materialized Graphova candidate and your independently authenticated current-source proof index into a `v2` manifest, pins both `--manifest-sha256` and `--current-source-proof-sha256`, and verifies author consent and rights before `--attest`. If independent authentication of the current-source proof cannot be established, keep the run on `HOLD` rather than weakening checks.

**Secure handoff from Graphova's repo `tmp/`:** Graphova's materializer may write candidate files under Graphova's repository `tmp/` directory, which is inside a Git worktree and is rejected by Pennovia's private path boundary. Do not relax the boundary or symlink into the repository. Instead, copy the materialized candidate directory and manifest byte-for-byte into a dedicated private local non-Git directory with owner-only permissions and verify the exact manifest SHA-256 before running `private-local`:

```bash
install -d -m 700 /private/path/candidate
cp -R /path/to/graphova/tmp/candidate/. /private/path/candidate/
cp /path/to/graphova/tmp/candidate-manifest.json /private/path/candidate-manifest.json
chmod 600 /private/path/candidate-manifest.json
sha256sum /private/path/candidate-manifest.json  # must match the materialized digest exactly
```

```bash
python -m validation.paired_voice private-local \
  --candidate /private/path/candidate \
  --manifest /private/path/candidate-manifest.json \
  --manifest-sha256 "$AUTHENTICATED_MANIFEST_SHA256" \
  --brief /private/path/turkish-brief.txt \
  --provider groq \
  --model 'openai/gpt-oss-120b' \
  --prepare-only \
  --output /private/path/prepared-run \
  --attest

python -m validation.paired_voice private-local \
  --prepared-dir /private/path/prepared-run \
  --ingest-responses /private/path/gateway-responses.json \
  --responses-sha256 "$AUTHENTICATED_RESPONSES_SHA256" \
  --output /private/path/new-review-run \
  --attest
```

Use a fresh output directory. Add `--facts /private/path/fact-packet.json` when the brief relies on supplied fact leads. The same brief, fact leads, genre, model and decoding settings apply to both arms. At least two profiles are needed for classification, with two distinct training documents and one exclusive holdout each after duplicate screening. Each source needs at least 300 whitespace-delimited words and sufficient distinct spans. Admission or local model failure yields `HOLD`. Review completion receipts and eligibility checks before interpreting any ratings.

Give authorized local reviewers access only to `blind-review/`. Keep `answer-key.json` and `evidence.json` with the evaluation coordinator, who can compare each reference choice against the target to tally identity confusions by condition, retaining uncertain answers. Review naturalness, Turkish fluency, experience fidelity and unsupported claims separately. The reviewer materials contain private source text and drafts. Keep them on the authorized machine. The public workflow still uses public sources and public artifacts.

Offline regression command with synthetic inputs only:

```bash
python -m pytest -q tests/test_private_paired_voice.py tests/test_paired_voice.py tests/test_prompt_fidelity.py tests/test_fact_packet.py tests/test_first_person_consistency.py
```

The trial design provides no quality or authorship finding by itself.

#### PR #87 continuation — 2027-01-01

- Existing private corpus remains the source of truth; do not regenerate, clone its ownership, or expose its text to CI.
- First migration operation `op_20261231T061359Z_9c8a6f20ce2d4e76` was held. `op_20261231T232436Z_cfddaaaff46440c9` produced no diff. `op_20261231T232739Z_6fc5875b5d8f4c35` added provider-neutral completion metadata at `329764f545b08124f3eea45fe60c29e5bf6f20a7`; CI run 53055742197 measured 502 passed, one stale assertion failed and two skipped (Python 3.11, 86.69% coverage).
- This continuation addresses that assertion and the existing release-receipt and transport contracts. Verify the resulting exact head before acceptance; no actual private model or quality result is claimed.
- Next large work: use existing manifest/proof and membership/hierarchy to audit corpus completeness, near-duplicate leakage, per-profile coverage, source dominance and style-evidence parity. Preserve six main personas and four specialist modes; compare neutral vs independent vs hierarchical conditions using held-out references and real provider receipts. Optimize with measured evidence, not corpus volume or fabricated scores.

### Voice Audit and Revision

- Scope and evidence: Explain profile fit, readability and meaningful correction without forced uniformity.
- Bounded acceptance: Independent known/negative cases and actual author judgment; retain original adverse benchmark, no uncalibrated score promotion.
- Subsequent use: verify actual independently reviewed outcome on the authorized
  scope. Retain failures, unknowns, and meaningful comparators. Do not infer
  commercial adoption or live release from tests.

### Local Studio and Export

- Scope and evidence: One engine, local review, user-edited output and draft export.
- Bounded acceptance: Independent clean installation, exact source/draft, failed provider, wrong destination and unauthorized publication controls; no hosted service.
- Subsequent use: verify actual independently reviewed outcome on the authorized
  scope. Retain failures, unknowns, and meaningful comparators. Do not infer
  commercial adoption or live release from tests.
