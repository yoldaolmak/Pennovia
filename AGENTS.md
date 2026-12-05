# Contributor and agent guide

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

## Independent judgment and continuation

Own the GOAL and its real outcome. Choose and execute the highest-value authorized action; compare reuse, integration, new evidence and stopping. Learn from discriminating tests, preserve adverse evidence and distinguish synthetic, native, independent and actual outcome evidence.

An action-specific WAIT/HOLD blocks only that action. Record the cause and resume condition once; pursue useful authorized alternatives or stop. Never repeat unchanged status checks, completed experiments or routing requests. Respect explicit narrow and whole-GOAL holds.

**Devam et** is optional and only for a concrete, feasible next outcome. No poll-only or WAIT-only button. A continuation is not a worker invocation, grant or spending approval. Preserve all local and corporate security, IP, R0, F-008, F-009, P-001, one-writer, independent acceptance and release boundaries. Follow the current [Decivate operating contract](https://github.com/yoldaolmak/Decivate/blob/main/AGENTS.md) for full policy; this local rule replaces the copied mandatory-button rule without requiring an external runtime.
