import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mcp_server as server


def test_cloud_start(monkeypatch):
    import http.server
    from unittest.mock import Mock
    httpd = Mock()
    monkeypatch.setattr(http.server, "ThreadingHTTPServer", httpd)
    monkeypatch.setattr(sys, "argv", ["mcp_server.py", "--cloud"])
    monkeypatch.setattr(server, "load_env", lambda: None)
    monkeypatch.delenv("FIELD_MCP_PUBLIC_URL", raising=False)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://field.example.org")
    monkeypatch.setenv("CONNECT_API_URL", "https://api.example.org/")
    monkeypatch.setenv("PORT", "8123")
    monkeypatch.setenv("FIELD_MCP_SECRET", "a" * 32)
    server.main()
    assert httpd.call_args.args[0] == ("0.0.0.0", 8123)
    assert server.Field(session="demo").mock == "https://api.example.org/api/mock-trust-ai"
    httpd.return_value.serve_forever.assert_called_once()


@pytest.mark.parametrize("url", ["", "http://localhost:8000", "https://field.example.org", "https://api.example.org/api"])
def test_cloud_requires_separate_https_api(monkeypatch, url):
    monkeypatch.setenv("FIELD_MCP_PUBLIC_URL", "https://field.example.org")
    monkeypatch.setenv("CONNECT_API_URL", url)
    with pytest.raises(SystemExit):
        server.cloud_settings()
