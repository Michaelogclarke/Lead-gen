from leadgen.cli import serve_address


def test_local_default(monkeypatch):
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.delenv("HOST", raising=False)
    assert serve_address(None, None) == ("127.0.0.1", 8000)


def test_render_port(monkeypatch):
    monkeypatch.setenv("PORT", "10000")
    monkeypatch.delenv("HOST", raising=False)
    assert serve_address(None, None) == ("0.0.0.0", 10000)


def test_explicit_wins(monkeypatch):
    monkeypatch.setenv("PORT", "10000")
    assert serve_address("127.0.0.1", 9000) == ("127.0.0.1", 9000)
