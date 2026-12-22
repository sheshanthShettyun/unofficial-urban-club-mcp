from src.utils.text import capture_stdout


def test_capture_stdout_buffers_prints():
    with capture_stdout() as buf:
        print("hello")
    assert buf.getvalue().strip() == "hello"
