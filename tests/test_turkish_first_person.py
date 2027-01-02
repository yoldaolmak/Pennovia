"""Turkish marks the person on the verb; the profile must see it."""
import pytest

from pennovia.voice.analyzer import _first_person_rate, analyze


@pytest.mark.parametrize("sentence", [
    "Sabah erkenden yola çıktım.", "Oraya nasıl gideceğimi bilmiyordum.", "Burayı çok seviyorum.",
    "Yarın tekneyle döneceğim.", "Anahtarı odada unutmuşum.", "Artık gitmeliyim.", "Köyde üç gün kalmıştım.",
    "Bence erken gitmek gerekir.", "Kendimi başka bir ülkede sandım.",
])
def test_first_person_without_a_pronoun_is_counted(sentence):
    assert _first_person_rate([sentence], "tr") == 1


@pytest.mark.parametrize("sentence", [
    "Eğitim ve üretim bu ilde gelişti.", "Yönetim yardım istedi.", "Adım adım ilerlediler.",
    "Kadim kent denize bakıyor.", "Didim kalabalıktı.", "Yerim dar, diye bir söz vardır.",
    "Yorum yazan çok oldu.", "Ulaşım kolay, bilet ucuz.", "Gittiler, gördüler, döndüler.", "Kalabalık bir meydandı.",
])
def test_nouns_and_other_persons_are_not_counted(sentence):
    assert _first_person_rate([sentence], "tr") == 0


def test_english_text_is_measured_as_before():
    assert _first_person_rate(["Gittim is a Turkish word.", "I left."], "en") == 0.5


def test_single_line_breaks_separate_paragraphs_when_lines_end_sentences():
    by_line = "Köye vardık. Hava serindi.\nÇay içtik. Biraz yürüdük.\nAkşam oldu. Yağmur başladı."
    assert analyze([by_line], language="tr").avg_paragraph_sentences == 2
    assert analyze([by_line.replace("\n", "\n\n")], language="tr").avg_paragraph_sentences == 2
    wrapped = "Köye akşam vardık ve hava\nçok serindi. Çay içtik, sonra\nbiraz yürüdük. Akşam oldu, yağmur\nbaşladı."
    assert analyze([wrapped], language="tr").avg_paragraph_sentences == 3
