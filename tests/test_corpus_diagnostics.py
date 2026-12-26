from validation.corpus_diagnostics import diagnose_corpus


def test_corpus_diagnostics_distinguishes_within_split_and_cross_split_matches():
    passage = " ".join(f"word{index}" for index in range(40))
    variant = " ".join(f"word{index}" for index in range(4, 38))
    training = [passage, passage.upper() + "!", "Short standalone sample."]
    held_out = [variant, "Independent brief opening."]

    result = diagnose_corpus(training, held_out)

    assert result["cross_split_duplicate_detected"]
    assert [(match["kind"], match["crosses_split"]) for match in result["duplicate_matches"]] == [
        ("exact", False), ("near", True), ("near", True),
    ]
    assert result["largest_training_document_word_share"] == 40 / 83
    assert not result["documents"][2]["near_duplicate_screened"]
    assert training == [passage, passage.upper() + "!", "Short standalone sample."]
    assert held_out == [variant, "Independent brief opening."]
    assert "word39" not in repr(result)


def test_corpus_diagnostics_checks_small_documents_for_normalized_exact_matches():
    result = diagnose_corpus(["Yag\u0306mur, yavaşça."], ["Yağmur yavaşça"])

    assert result["cross_split_duplicate_detected"]
    assert result["duplicate_matches"][0]["kind"] == "exact"
    assert result["duplicate_matches"][0]["five_word_containment"] is None


def test_unrelated_or_empty_documents_do_not_count_as_duplicates():
    result = diagnose_corpus(["", "The street was empty."], ["", "Yağmur yeniden başladı."])

    assert result["duplicate_matches"] == []
    assert not result["cross_split_duplicate_detected"]
    assert result["largest_training_document_word_share"] == 1
