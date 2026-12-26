# Paired voice decoding budget

The prospective default is 1280 output tokens per arm. The #81 run showed that the 640-token budget left only one of four pairs eligible for comparison. Set `PENNOVIA_PAIRED_MAX_TOKENS=640` to select the historical budget explicitly. The accepted range is 640 through 1280 inclusive. Keep the same model, seed, cases and output constraints across the two arms at each budget. Preserve every output, including truncated and short drafts.

## Historical #81 results

[Live run 51950738565](https://github.com/search?q=%2251950738565%22&type=issues) executed qwen2.5:1.5b at the 640-token budget. Both corpus split checks were clean. Language was correct in all eight outputs, and the 12-gram check detected no copied spans in any of the eight outputs. In Twain case 1, the guided draft completed and the neutral draft was truncated. Both Twain case 2 drafts completed, with voice distances of 0.2266 guided and 0.4582 neutral. In Turkish case 1, the guided draft was truncated and the neutral draft was 94 words. Both Turkish case 2 drafts were truncated. One of four pairs was eligible. No blind editorial review took place. Main CI run 51951339162 succeeded.

## Prospective run

Record the commit, model, seed and budget with the run artifacts. Report completion, language, detected copied spans and word counts for each arm. Report voice distance separately for eligible pairs and readability separately from voice distance. Preserve the 640-token results as their own historical comparison. Keep #45 open until qualified blind editorial evidence is available.

Corpus expansion is on HOLD until each candidate's exact work and edition or transcription, public-domain status or license, attribution and immutable content hash can be verified. New sources remain inactive. The proposed budget change and tests still require verification against the repository and execution on the exact PR head, followed by full CI, independent Sonnet ISO review, merge and main readback.
