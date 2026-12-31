"""Targeted tests for provider-neutral GenerationReceipt and finish-reason normalization."""
import subprocess
import sys
import types

import pytest
import requests

from pennovia import cli
from pennovia.voice import generator
from pennovia.voice.analyzer import VoiceProfile
from tests.test_cli_synthetic_pipeline import SYNTHETIC_DRAFT


PROFILE = VoiceProfile(
    language="en", text_count=1, total_words=350,
    avg_sentence_words=12.0, avg_paragraph_sentences=2.0,
)


class _OpenRouterResp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def _install_fake_openai(monkeypatch, choices, usage=None):
    class FakeOpenAIError(Exception):
        pass

    class FakeCompletions:
        def create(self, **kwargs):
            return types.SimpleNamespace(choices=choices, usage=usage)

    class FakeOpenAI:
        def __init__(self, api_key=None):
            self.chat = types.SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setitem(
        sys.modules, "openai",
        types.SimpleNamespace(OpenAI=FakeOpenAI, OpenAIError=FakeOpenAIError),
    )
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-openai-key")


def _install_fake_anthropic(monkeypatch, stop_reason, usage=None):
    class FakeAnthropicError(Exception):
        pass

    class FakeMessages:
        def create(self, **kwargs):
            return types.SimpleNamespace(
                content=[types.SimpleNamespace(type="text", text=SYNTHETIC_DRAFT)],
                stop_reason=stop_reason,
                usage=usage,
            )

    class FakeAnthropic:
        def __init__(self, api_key=None):
            self.messages = FakeMessages()

    monkeypatch.setitem(
        sys.modules, "anthropic",
        types.SimpleNamespace(Anthropic=FakeAnthropic, AnthropicError=FakeAnthropicError),
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-anthropic-key")


@pytest.mark.parametrize(
    ("finish_reason", "expected_status"),
    [
        ("stop", "complete"),
        ("length", "truncated"),
        ("content_filter", "unknown"),
        (None, "unknown"),
        ("", "unknown"),
        (123, "unknown"),
    ],
)
def test_openai_finish_reason_normalization(monkeypatch, finish_reason, expected_status):
    choice = types.SimpleNamespace(
        message=types.SimpleNamespace(content=SYNTHETIC_DRAFT),
        finish_reason=finish_reason,
    )
    usage = types.SimpleNamespace(prompt_tokens=110, completion_tokens=220)
    _install_fake_openai(monkeypatch, [choice], usage=usage)

    assert isinstance(generator.generate(PROFILE, "story", "Topic", backend="openai"), str)
    receipt = generator.generate(
        PROFILE, "story", "Topic", backend="openai", return_metadata=True,
    )
    assert isinstance(receipt, generator.GenerationReceipt)
    assert receipt.text == SYNTHETIC_DRAFT
    assert receipt.completion_status == expected_status
    assert receipt.backend == "openai"
    assert receipt.prompt_tokens == 110
    assert receipt.generated_tokens == 220


def test_openai_conflicting_choices_remain_unknown(monkeypatch):
    choices = [
        types.SimpleNamespace(
            message=types.SimpleNamespace(content=SYNTHETIC_DRAFT),
            finish_reason="stop",
        ),
        types.SimpleNamespace(
            message=types.SimpleNamespace(content="Other"),
            finish_reason="length",
        ),
    ]
    _install_fake_openai(monkeypatch, choices)
    receipt = generator.generate(
        PROFILE, "story", "Topic", backend="openai", return_metadata=True,
    )
    assert receipt.completion_status == "unknown"


@pytest.mark.parametrize(
    ("choice_extra", "expected_status"),
    [
        ({"finish_reason": "stop"}, "complete"),
        ({"finish_reason": "stop", "native_finish_reason": "end_turn"}, "complete"),
        ({"finish_reason": "length"}, "truncated"),
        ({"finish_reason": "stop", "native_finish_reason": "length"}, "unknown"),
        ({"finish_reason": "stop", "native_finish_reason": 99}, "unknown"),
        ({}, "unknown"),
        ({"finish_reason": None}, "unknown"),
        ({"finish_reason": ["stop"]}, "unknown"),
    ],
)
def test_openrouter_finish_reason_normalization(monkeypatch, choice_extra, expected_status):
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-openrouter-key")
    payload = {
        "choices": [{"message": {"content": SYNTHETIC_DRAFT}, **choice_extra}],
        "usage": {"prompt_tokens": 90, "completion_tokens": 180},
    }
    monkeypatch.setattr(requests, "post", lambda *a, **kw: _OpenRouterResp(payload))

    assert isinstance(generator.generate(PROFILE, "story", "Topic", backend="openrouter"), str)
    receipt = generator.generate(
        PROFILE, "story", "Topic", backend="openrouter", return_metadata=True,
    )
    assert receipt.completion_status == expected_status
    assert receipt.backend == "openrouter"
    assert receipt.prompt_tokens == 90
    assert receipt.generated_tokens == 180


@pytest.mark.parametrize(
    ("stop_reason", "expected_status"),
    [
        ("end_turn", "complete"),
        ("stop_sequence", "complete"),
        ("max_tokens", "truncated"),
        ("tool_use", "unknown"),
        (None, "unknown"),
        (42, "unknown"),
    ],
)
def test_anthropic_stop_reason_normalization(monkeypatch, stop_reason, expected_status):
    usage = types.SimpleNamespace(input_tokens=75, output_tokens=310)
    _install_fake_anthropic(monkeypatch, stop_reason, usage=usage)

    assert isinstance(generator.generate(PROFILE, "story", "Topic", backend="anthropic"), str)
    receipt = generator.generate(
        PROFILE, "story", "Topic", backend="anthropic", return_metadata=True,
    )
    assert receipt.completion_status == expected_status
    assert receipt.backend == "anthropic"
    assert receipt.prompt_tokens == 75
    assert receipt.generated_tokens == 310


def test_codex_remains_unknown_with_metadata_and_preserves_str_default(monkeypatch):
    monkeypatch.setattr(
        subprocess, "run",
        lambda *a, **kw: types.SimpleNamespace(returncode=0, stdout=SYNTHETIC_DRAFT, stderr=""),
    )
    assert generator.generate(PROFILE, "story", "Topic", backend="codex") == SYNTHETIC_DRAFT
    receipt = generator.generate(
        PROFILE, "story", "Topic", backend="codex", return_metadata=True,
    )
    assert isinstance(receipt, generator.GenerationReceipt)
    assert receipt.text == SYNTHETIC_DRAFT
    assert receipt.completion_status == "unknown"
    assert receipt.finish_reason is None
    assert receipt.backend == "codex"


def test_legacy_provider_mock_without_return_metadata_remains_compatible(monkeypatch):
    def legacy_provider(profile, content_type, topic, model="openai/gpt-4o", api_key=None):
        return SYNTHETIC_DRAFT

    monkeypatch.setattr(generator, "generate_openrouter", legacy_provider)
    assert generator.generate(PROFILE, "story", "Topic", backend="openrouter") == SYNTHETIC_DRAFT
    receipt = generator.generate(
        PROFILE, "story", "Topic", backend="openrouter", return_metadata=True,
    )
    assert isinstance(receipt, generator.GenerationReceipt)
    assert receipt.text == SYNTHETIC_DRAFT
    assert receipt.completion_status == "unknown"
    assert receipt.backend == "openrouter"


@pytest.mark.parametrize(
    ("status", "expected_warning"),
    [
        ("truncated", "token limit (truncated)"),
        ("unknown", "could not be confirmed (unknown)"),
    ],
)
def test_cli_generate_warns_on_non_complete_receipt_and_writes_draft(
    monkeypatch, capsys, tmp_path, status, expected_warning,
):
    profile_path = tmp_path / "profile.json"
    PROFILE.save(profile_path)
    out_path = tmp_path / "draft.txt"

    monkeypatch.setattr(
        generator, "generate",
        lambda *a, **kw: generator.GenerationReceipt(
            SYNTHETIC_DRAFT, status, "length" if status == "truncated" else None,
            backend="openrouter",
        ),
    )
    monkeypatch.setattr(sys, "argv", [
        "pennovia", "generate",
        "--profile", str(profile_path),
        "--type", "travel_guide",
        "--topic", "A careful travel guide",
        "--backend", "openrouter",
        "--out", str(out_path),
    ])
    cli.main()
    assert out_path.read_text(encoding="utf-8") == SYNTHETIC_DRAFT
    assert expected_warning in capsys.readouterr().err
