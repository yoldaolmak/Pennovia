"""Exercise the existing private ActoNet transport without model calls or credentials."""
import pytest

from validation import private_paired_voice as private


def _request():
    return private._build_consult_request(
        "P1-neutral", "P1", "neutral", "test", "test-model", "System",
        "Safe synthetic prompt", max_tokens=640, temperature=0.7, seed=None,
    )


@pytest.mark.parametrize("url", ["http://example.org/consult", "ftp://localhost/consult"])
def test_unapproved_cleartext_endpoint_is_not_called(monkeypatch, url):
    monkeypatch.setattr(private.requests, "Session", lambda: pytest.fail("network"))
    with pytest.raises(private.Hold):
        private._consult_via_http(url, _request())


@pytest.mark.parametrize("code", [200, 302])
def test_existing_transport_disables_ambient_auth_and_redirects(monkeypatch, code):
    class Response:
        status_code = code
        content = b'{"ok": true}'

    class Session:
        trust_env = True

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def post(self, url, **kwargs):
            assert url == "http://127.0.0.1:8999/consult"
            assert self.trust_env is False
            assert kwargs["allow_redirects"] is False
            assert kwargs["timeout"] == 300
            assert kwargs["json"]["allow_fallback"] is False
            assert kwargs["json"]["max_tokens"] == 640
            return Response()

    monkeypatch.setattr(private.requests, "Session", Session)
    if code == 200:
        assert private._consult_via_http("http://127.0.0.1:8999/consult", _request()) == {"ok": True}
    else:
        with pytest.raises(private.Hold, match="HTTP 302"):
            private._consult_via_http("http://127.0.0.1:8999/consult", _request())


@pytest.mark.parametrize("budget", [0, -1, 16385, True, None])
def test_finite_decoding_budget_is_retained(budget):
    with pytest.raises(private.Hold):
        private._validate_generation_budget(budget, 0.7, None)


@pytest.mark.parametrize(("status", "reason", "expected"), [
    ("complete", "STOP", "complete"),
    ("truncated", "length", "truncated"),
    ("complete", "length", "unknown"),
    ("unknown", "stop", "unknown"),
    (None, "stop", "complete"),
    ("complete", 123, "unknown"),
])
def test_conflicting_completion_never_counts_as_complete(status, reason, expected):
    actual, _ = private._normalize_completion_status({"completion_status": status,
                                                     "finish_reason": reason})
    assert actual == expected


def _gateway_answer(**changes):
    """The field names and values of a live gateway consultation."""
    text = "A short synthetic answer."
    request = _request()
    return request, {
        "ok": True, "receipt_id": "consult-synthetic", "provider": "test", "model": "test-model",
        "fallback_chain": ["test"], "model_reported": True, "model_match": "exact",
        "unapplied_parameters": [], "provider_completion_status": "STOP", "system_source": "caller",
        "effective_context_sha256": request["effective_context_sha256"],
        "requested_parameters": {"task_type": "experiment", "response_format": None, "temperature": 0.7,
                                 "max_tokens": 640, "allow_fallback": False},
        "text": text, "response_sha256": private._text_sha256(text), **changes,
    }


def test_live_gateway_answer_is_accepted_as_it_is():
    result = private._validate_consult_response(*_gateway_answer())
    assert (result.completion_status, result.model_match, result.model_reported) == ("complete", True, "test-model")


@pytest.mark.parametrize("changes", [
    {"model_match": "mismatch"},
    {"model_match": "unreported", "model_reported": False},
    {"unapplied_parameters": ["temperature", "max_tokens"]},
])
def test_live_gateway_answer_from_other_settings_or_model_is_refused(changes):
    with pytest.raises(private.Hold):
        private._validate_consult_response(*_gateway_answer(**changes))


@pytest.mark.parametrize(("reported", "expected"), [
    ("TRUNCATED", "truncated"), ("UNREPORTED", "unknown"), ("FILTERED", "unknown"),
])
def test_live_gateway_completion_word_is_read(reported, expected):
    answer = private._validate_consult_response(*_gateway_answer(provider_completion_status=reported))
    assert answer.completion_status == expected
