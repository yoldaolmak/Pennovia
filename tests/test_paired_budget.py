import pytest

from validation.paired_budget import BUDGET_ENV, paired_max_tokens


def test_paired_budget_defaults_to_1280(monkeypatch, capsys):
    monkeypatch.delenv(BUDGET_ENV, raising=False)
    assert paired_max_tokens() == 1280
    assert capsys.readouterr().err == "Paired decoding max_tokens=1280\n"


@pytest.mark.parametrize("budget", [640, 1024, 1280])
def test_paired_budget_accepts_explicit_values(monkeypatch, capsys, budget):
    monkeypatch.setenv(BUDGET_ENV, str(budget))
    assert paired_max_tokens() == budget
    assert capsys.readouterr().err == f"Paired decoding max_tokens={budget}\n"


@pytest.mark.parametrize("value", ["639", "1281", "", "640.5"])
def test_paired_budget_rejects_invalid_values(monkeypatch, capsys, value):
    monkeypatch.setenv(BUDGET_ENV, value)
    with pytest.raises(ValueError, match=BUDGET_ENV):
        paired_max_tokens()
    assert capsys.readouterr().err == ""
