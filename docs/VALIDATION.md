# Validation limits

Pennovia measures **selected features of writing style**. Scores are uncalibrated; they do not verify authorship, lived experience or factual accuracy.

## What is tested

- Corpus reading, English/Turkish analysis, profile JSON compatibility, scoring and exports.
- Synthetic end-to-end CLI and Studio flows: analysis → model-shaped response → review → TXT/HTML/PDF and simulated WordPress draft.
- Errors such as blank provider replies and unusable inputs.

Offline tests use synthetic responses. They verify adapter behavior, **not** live model connectivity, publishing, writing quality or fidelity to a real author's style.

## Real-model validation (source-only CI & blocking release gate)

The separate [Benchmark Contracts & Release Gate](../.github/workflows/live-model-release.yml) workflow runs `--source-only` authenticated benchmark checks (`validation/live_model.py --source-only` and `validation/paired_voice.py --source-only`) and verified response-contract tests in CI, without local Ollama installation or inference. Local Ollama runtime support and model cache seeding have been removed.

The existing release check now accepts a redacted, exact-commit live-model receipt rather than an unconditional failure. After existing authorized private ActoNet evaluation, prepare the receipt locally without copying the corpus, drafts or answer key into Git:
 
```bash
python -m validation.release_attestation prepare \
  --evidence /private/existing-run/evidence.json \
  --commit <exact-candidate-commit> \
  --public-evidence release/live-model-evidence.json \
  --public-answers /private/saved-gateway-answers.json \
  --output /private/new-redacted-receipt.json
```

A trusted repository operator supplies the exact JSON bytes in Actions variable `PENNOVIA_LIVE_MODEL_RECEIPT` and separately pins the command's printed SHA-256 in `PENNOVIA_LIVE_MODEL_RECEIPT_SHA256`. No model keys or corpus contents go to CI. The verifier rejects missing, duplicate, stale or malformed receipts, and the existing main CI and immutable tag checks remain. The trusted operator establishes authenticity of the private evidence; a digest alone is not a signature or proof of narrative quality. The receipt proves recorded execution, not independent editorial acceptance. Once the exact main commit is available, the existing workflow may be dispatched from main with those variables set; no release is issued by preparing a receipt. No claim of calibrated voice fidelity or factual correctness follows from synthetic CI checks. The bundled demo corpus is illustrative and is **not** used as an authenticated Twain sample.

### Release evidence

The receipt proves that a private run was recorded; it holds no draft to look at. A release therefore also needs real-model drafts that the released code can check again. The run uses public-domain writing only, so the drafts and the gateway's response records are public in [`release/live-model-evidence.json`](../release/live-model-evidence.json); the prompts are rebuilt from the code and the named source. To refresh them for a new version or after a prompt change:

```bash
python -m validation.release_evidence prepare \
  --provider <provider> --model <model> --output requests.json
# send each request once through the authorized model gateway, without fallback
python -m validation.release_evidence verify \
  --evidence release/live-model-evidence.json --output checked/
```

`verify` runs in the release job before anything is built. It downloads the named source, rebuilds every prompt with the code being released and refuses evidence from other prompts, another version, another source text, a fallback, a provider that ignored a requested setting, or a reused receipt. Each draft must match its digest, be complete, in the right language and comparable in length. It then writes TXT, HTML and PDF with the product's own exporters and reads each file back word for word.

Limits: a receipt ID names a record held by the model gateway, which CI cannot query, so the origin of a draft rests on that record. The operator's receipt above stays required and pins the exact bytes of these drafts, so a change to the file alone cannot open a release. `prepare` accepts only drafts that match the answers the operator saved from the gateway, so a draft that somebody else wrote cannot be pinned by mistake. Passing does not show narrative quality. No private text, draft or receipt is part of this evidence.

The run of 2 January 2027 (`openai/gpt-oss-120b`, 4 calls) gave four complete drafts of 198 to 216 words. On the uncalibrated distance to the held-out chapter, the neutral draft was closer in **both** pairs (0.300 against 0.428, and 0.346 against 0.555). It shows that the pipeline works, **not** that guidance brings a draft closer to the author.

### Historical v0.2.0 evidence

The earlier [7 November 2026 release run](https://github.com/yoldaolmak/Pennovia/actions/runs/42406098002) completed a historical Ollama `qwen2.5:1.5b` trial and archived the drafts, original-source SHA-256, model digest and TXT/HTML/PDF exports.

| Output | Words | Heuristic audit |
| --- | ---: | ---: |
| Profile-guided draft 1 | 814 | 77/100 |
| Profile-guided draft 2 | 672 | 68/100 |
| Neutral control | — | 83/100 |

The neutral control scored higher. This verified historical pipeline execution, **not** an advantage in writer-style fidelity. Local Ollama execution has since been removed.

## Paired bilingual author-voice benchmark (source verification & private consultation)

`validation/paired_voice.py --source-only` verifies two public-domain original-author cases, in English and Turkish, with separate training and held-out writing:

- Mark Twain: chapters I, II and IV of *The Innocents Abroad* for training; chapter III held out. The original Project Gutenberg source or its validated public GITenberg mirror is hashed, and the exact downloaded URL is recorded.
- Ömer Seyfettin: Wikisource originals *Velinimet* and *Nâdan* for training, *Tos* held out; each remote source's byte hash and reuse basis are recorded.

Private external model trials use `validation/paired_voice.py private-local` with provider-neutral ActoNet consultation (`--prepare-only` + `--ingest-responses` or `--consult-url`), matched decoding budgets and temperatures, randomized arm order, and explicit completion receipts. Invalid comparisons (wrong language, severe repetition, unsupported source copying, drafts under 120 words, incomplete generation, or a length ratio outside 0.6–1.67) retain their raw diagnostics but **cannot contribute a style win**. No superiority or full product acceptance claim may be made without sufficient paired outcomes, independent judgment and failure-case analysis.

### Corpus split diagnostics

The paired benchmark reports normalized exact matches and high-containment five-word span matches within and across the training and held-out samples. It stops before generation if either check detects overlap across a split. The report also shows how much training text comes from the largest sample and which samples have enough distinct spans for the near-duplicate check. These signals can reveal overrepresentation or reuse in the supplied text. They cannot establish that the samples represent an author, detect every overlap or certify reuse rights. In particular, the Twain pilot uses separate chapters from a single work. A document-disjoint acceptance trial needs different works and a confirmed reuse basis for each edition or transcription.

The prior bilingual trial remains exploratory. The corpus diagnostics do not change profile construction or establish an improvement in voice. A multi-genre acceptance trial still needs rights-cleared English and Turkish samples, matched factual inputs and generation settings, complete and comparable native-language drafts, and qualified blind review of voice, readability and claims. #45 remains open. Real-model execution is on HOLD for this advisory change. Local tests, independent Sonnet review of the exact revision, full CI and readback of main remain unverified.

## Editorial output integrity

An `audit().passed()` result now also rejects recognisable unfinished factual placeholders (for example `[Taxi Fare]`, `[Attraction1]` or `____`) even if the voice heuristic would exceed 70/100. This is an intentional, high-confidence warning gate, **not** a comprehensive factual verifier. Automatic scoring cannot establish that transportation times, prices, sources or claimed firsthand experiences are true. A separate high-confidence structural check flags pervasive repeating four-word sequences. Severe loops fail the heuristic review; moderately formulaic repetition is reported for editing. This signal deliberately abstains on short drafts and intentionally low-vocabulary source styles. It is not a grammar, factuality, originality or fluency certification. The author must verify such claims and approve drafts before publication.

## How to interpret a score

Audit PASS requires **70/100, at least 200 words, no recognised unresolved placeholders, no confidently detected language mismatch, and no severe repeated-phrase loop**. For an explicitly Turkish or English profile, a sufficiently long draft confidently classified as the other language fails review. Ambiguous language evidence does not trigger this gate; it is not a multilingual content certification. It compares sentence rhythm, first-person rate, questions, transitions, paragraph structure and common AI clichés. Different writers can receive similar scores.

Turkish negation detection covers only listed forms, not every inflected verb. Vocabulary richness uses 500-token windows; recurring phrases do not cross document boundaries. These are descriptive signals, not identity tests.

## Editorial review

Compare the draft with the source writing. Check rhythm, point of view and recurring expressions. Verify facts, quotes and claimed experiences separately.

Pennovia guides drafts; it does **not** identify authors or guarantee voice fidelity. A large authorship-identification benchmark is outside the product's current scope.
