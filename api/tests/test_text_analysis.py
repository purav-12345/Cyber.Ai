from app.services import text_analysis as ta


def test_create_mask_replaces_corpus_terms_case_insensitively():
    masked = ta.create_mask(["We use a Firewall and encryption daily"], ["firewall", "encryption"])
    assert masked == ["We use a <mask> and <mask> daily"]


def test_create_text_chunks_splits_by_size():
    assert ta.create_text_chunks("abcdefg", 3) == ["abc", "def", "g"]


def test_normalize_and_filter_candidates():
    assert ta.normalize_candidate_term(" Fire Wall! ") == "firewall"
    assert ta.is_filtered_candidate("the")
    assert ta.is_filtered_candidate("12345")
    assert ta.is_filtered_candidate("ab")
    assert not ta.is_filtered_candidate("vpn")


def test_aggregate_keeps_max_score_and_normalises():
    predictions = [
        [{"term": "VPN", "score": 0.2}, {"term": "the", "score": 0.9}],
        [{"term": "vpn", "score": 0.4}, {"term": "proxy", "score": 0.1}],
    ]
    ranked = ta.aggregate_prediction_candidates(predictions)
    assert ranked == [{"term": "vpn", "score": 1.0}, {"term": "proxy", "score": 0.25}]


def test_aggregate_empty():
    assert ta.aggregate_prediction_candidates([]) == []


def test_corpus_hits_ranked_by_frequency():
    text = "Phishing training. Phishing drills. Firewall rules."
    assert ta.extract_corpus_hits(text, ta.SECURITY_TERMS_CORPUS) == ["phishing", "firewall"]


def test_corpus_hits_empty_text():
    assert ta.extract_corpus_hits("", ta.SECURITY_TERMS_CORPUS) == []


def test_fallback_candidates_prioritise_security_terms():
    text = "backup backup backup backup firewall"
    ranked = ta.extract_fallback_candidates(text, ta.SECURITY_TERMS_CORPUS)
    assert ranked[0] == {"term": "firewall", "score": 0.25}
    assert {"term": "backup", "score": 1.0} in ranked


def test_fallback_candidates_without_words_returns_corpus():
    ranked = ta.extract_fallback_candidates("123 456", ta.SECURITY_TERMS_CORPUS, top_n=2)
    assert ranked == [{"term": "firewall", "score": 0.0}, {"term": "malware", "score": 0.0}]


def test_generate_vulnerabilities_excludes_known_terms():
    preds = [[{"term": "firewall", "score": 0.5}, {"term": "segmentation", "score": 0.4}]]
    vulns, top = ta.generate_vulnerabilities(preds, ta.SECURITY_TERMS_CORPUS)
    assert vulns == ["segmentation"]
    assert [t["term"] for t in top] == ["firewall", "segmentation"]


def test_extract_text_from_pdf(pdf_bytes):
    import io

    text = ta.extract_text_from_pdf(io.BytesIO(pdf_bytes("Encryption is mandatory.")))
    assert "Encryption is mandatory." in text
