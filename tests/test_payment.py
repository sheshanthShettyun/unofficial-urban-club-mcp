from src.order.services.checkout import parse_qr_src


def test_parse_qr_src_png_data_uri():
    assert parse_qr_src("data:image/png;base64,AAAA") == {"qr_base64": "AAAA", "format": "png"}


def test_parse_qr_src_upi_intent():
    assert parse_qr_src("upi://pay?pa=merchant@okaxis&am=499") == {
        "intent": "upi://pay?pa=merchant@okaxis&am=499"}


def test_parse_qr_src_garbage():
    assert parse_qr_src(None) == {}
    assert parse_qr_src("https://example.com") == {}
