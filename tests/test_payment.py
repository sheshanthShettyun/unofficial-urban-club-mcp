from src.order.services.checkout import parse_qr_src


def test_parse_qr_src_png_data_uri():
    assert parse_qr_src("data:image/png;base64,AAAA") == {"qr_base64": "AAAA", "format": "png"}


def test_parse_qr_src_upi_intent():
    assert parse_qr_src("upi://pay?pa=merchant@okaxis&am=499") == {
        "intent": "upi://pay?pa=merchant@okaxis&am=499"}


def test_parse_qr_src_garbage():
    assert parse_qr_src(None) == {}
    assert parse_qr_src("https://example.com") == {}


def test_save_qr_writes_decoded_bytes_to_the_given_path(tmp_path):
    import base64

    from src.order.services.checkout import CheckoutService

    service = CheckoutService(page=None)
    payload = base64.b64encode(b"fake-png-bytes").decode()
    target = tmp_path / "upi_qr.png"
    result = service._save_qr({"qr_base64": payload, "format": "png"}, target)
    assert target.read_bytes() == b"fake-png-bytes"
    assert str(target) in result["status"]
    assert result["format"] == "png"
