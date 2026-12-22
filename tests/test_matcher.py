from src.catalog.matcher import score, tokenize


def test_tokenize_normalizes_and_drops_stopwords():
    assert tokenize("My ceiling fans are not working!") == ["ceiling", "fan", "not", "working"]


def test_score_rewards_exact_over_prefix():
    q = ["fan", "repair"]
    assert score(q, "fan repair") == 1.0
    assert 0 < score(q, "fan repainting") < 1.0
    assert score(q, "ac service") == 0.0
