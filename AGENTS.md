# Contributor and agent guide

For Founder-authorized internal Decivate work only, consult [corporate AGENTS.md](https://github.com/yoldaolmak/Decivate/blob/main/AGENTS.md) for GOAL continuation guidance; local reviewed rules and existing grants prevail, and the reference grants no authority.

**Founder context limit (binding):** Do not request or enumerate ACTONET/MCP tool schemas; use only the already-available task-specific tool contract, or stop if unavailable. Never read the retired Decivate omnibus issue (no. 2) or its comment history. Start with active task, latest scoped checkpoint, exact PR SHA, independent acceptance evidence and current authority/blockers. Stop before context saturation.

[Capability roadmap](docs/ROADMAP.md) gives direct scoped development and acceptance criteria within this standing contract.

Pennovia is a public Python author-voice toolkit: **Core + CLI + local Studio**. All interfaces use the same ingestion, analysis, generation, audit and export code.

**Scope and judgment:** improve working author-voice capabilities, not generic prose polish. Separate voice from topic, genre, imitation and factual authority; preserve the author's intended meaning and editorial control. Compare authentic voice fidelity and readability against a meaningful baseline using lawful samples and independent author/editor judgments when available. A profile match or synthetic score does not establish authorship, consent or superior writing. Preserve CLI behavior and `VoiceProfile` schema v1. Do not add a second engine, hosted service, database or unrelated product integration without a demonstrated need.

**Modules:** `pennovia/ingestion/`, `pennovia/voice/`, `pennovia/audit.py`, `pennovia/exporter/`, `pennovia/cli.py`, `pennovia/studio/`.

```bash
python -m pip install -e ".[dev]"
python -m ruff check pennovia tests
python -m pytest -q
python -m pennovia.demo
pennovia studio --help
```

Tests must run without real provider keys. Use synthetic or licensed samples; never commit private writing, drafts or credentials. Mock integration tests do not establish real-model quality or author identity.

Studio stays loopback-only; it exports WordPress **drafts**. CLI publication requires explicit `--publish`; the Python API also supports explicit publishing. Other products integrate through the [Python API](docs/API.md), not Studio endpoints.

Keep changes small, check relevant docs against actual behavior and preserve documented limitations.

## Continuation
Continue toward the GOAL through independent judgment. Select the highest-value authorized next outcome; resolve root causes, not workarounds. A WAIT/HOLD blocks only the affected action — advance independent authorized work.