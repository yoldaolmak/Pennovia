# Validation limits

Pennovia measures **selected features of writing style**. Scores are uncalibrated; they do not verify authorship, lived experience or factual accuracy.

## What is tested

- Corpus reading, English/Turkish analysis, profile JSON compatibility, scoring and exports.
- Synthetic end-to-end CLI and Studio flows: analysis → model-shaped response → review → TXT/HTML/PDF and simulated WordPress draft.
- Errors such as blank provider replies and unusable inputs.

Offline tests use synthetic responses. They verify adapter behavior, **not** live model connectivity, publishing, writing quality or fidelity to a real author's style.

## Real-model validation (explicit optional legacy public benchmarks)

The separate [Live Model & Alpha Release](../.github/workflows/live-model-release.yml) workflow is an **explicit optional legacy Ollama benchmark** (separate from main CI, not required for Pennovia). It runs an **actual local Ollama model**, without provider keys. It downloads original chapters of Mark Twain's [*The Innocents Abroad*](https://www.gutenberg.org/ebooks/3176), builds a profile from chapters I, II and IV, and holds out chapter III. It generates two drafts through Pennovia plus an independent neutral control using the same model; the report includes source hash, model digest, word counts, heuristic results and real TXT/HTML/PDF exports.

The historical three-call travel-guide smoke trial now uses the same finite 900-token decoding budget for both profile-guided and neutral arms, because unbounded CPU-only generations sometimes hit the 300-second transport timeout. The recorded outputs may be incomplete-length article fragments; this is deliberately **not** a full-length travel-guide or quality acceptance test. It still runs the real model, exporters and provider adaptation. The separate paired bilingual trial retains its own matched 640-token budget and acceptance limitations.

The workflow stores the exact drafts and report as downloadable GitHub Actions artifacts. No claim of calibrated voice fidelity or factual correctness follows from this limited case. The bundled demo corpus is illustrative and is **not** used as an authenticated Twain sample in this experiment.

### Published v0.2.0 evidence

The [7 November 2026 release run](https://github.com/yoldaolmak/Pennovia/actions/runs/42406098002) completed real Ollama inference with `qwen2.5:1.5b` and archived the drafts, original-source SHA-256, model digest and TXT/HTML/PDF exports.

| Output | Words | Heuristic audit |
| --- | ---: | ---: |
| Profile-guided draft 1 | 814 | 77/100 |
| Profile-guided draft 2 | 672 | 68/100 |
| Neutral control | — | 83/100 |

The neutral control scored higher. This verifies execution, **not** an advantage in writer-style fidelity. The tagged [alpha release](https://github.com/yoldaolmak/Pennovia/releases/tag/v0.2.0) was published only after the separate live-model job, six main-branch CI checks and package-build verification succeeded.

## Paired bilingual author-voice experiment (quality acceptance)

`validation/paired_voice.py` extends the actual local Ollama run, with no cloud keys or mock model responses. It compares two original-author cases, in English and Turkish, with separate training and held-out writing:

- Mark Twain: chapters I, II and IV of *The Innocents Abroad* for training; chapter III held out. The original Project Gutenberg source or its validated public GITenberg mirror is hashed, and the exact downloaded URL is recorded.
- Ömer Seyfettin: Wikisource originals *Velinimet* and *Nâdan* for training, *Tos* held out; each remote source's byte hash and reuse basis are recorded.

For each case, two fictional story prompts are run twice with the same local model and genre: once with Pennovia's voice profile, once with a neutral control. Independent *descriptive* held-out distances compare eight observable stylistic features without using the product's own `audit()` or `score()` functions. Output-language and word-count comparability are reported, and exact 12-word source spans are flagged. This diagnostic is **not calibrated author recognition** or editorial quality.

The archived `pennovia-paired-voice-evidence` artifact contains the actual outputs under randomized A/B filenames, a separate answer key, source hashes and a blank blind-review form. A reviewer must score voice resemblance, readability and unsupported claims **without first looking at the answer key**. The form being generated does not mean anyone completed an independent review. Invalid comparisons (wrong language, severe repetition, unsupported source copying, drafts under 120 words or a length ratio outside 0.6–1.67) retain their raw distances but **cannot contribute a style win**. The report marks their comparison eligibility as false and records explicit reasons. Paired trials now also use one deterministic, explicitly recorded Ollama seed for both arms of each topic; this reduces unnecessary randomness but does not establish accuracy or authorship. Actual local Ollama completion receipts are included in the paired result: both arms must report `complete` (explicit `done: true` and `done_reason: stop`) for an eligible comparison. `length` or absent/invalid completion metadata makes a pair ineligible even if the stylometric distance is favorable; response token counts are recorded when the provider supplies valid nonnegative integers. Studio displays a token cutoff warning without losing the editable text, and rereview cannot erase that warning until the author edits it. This detects one objective form of truncation, **not** all incomplete or incoherent prose. No superiority or full product acceptance claim may be made without sufficient paired outcomes, independent judgment and failure-case analysis.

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
