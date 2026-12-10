import json
import pytest

from custom_components.ha_history_tools.inspection import (
    allowed_path, read_bounded, inspect, scrub, authorize,
)

@pytest.mark.parametrize("path", ["../configuration.yaml", "/etc/passwd", "secrets.yaml", ".storage/auth", "packages/../secrets.yaml", "custom_components/demo/.env", "packages/token.yaml"])
def test_denied(path):
    assert not allowed_path(path)

def test_symlink(tmp_path):
    (tmp_path / "packages").mkdir()
    (tmp_path / "secret.txt").write_text("hidden")
    (tmp_path / "packages" / "link.yaml").symlink_to(tmp_path / "secret.txt")
    with pytest.raises(OSError):
        read_bounded(tmp_path, "packages/link.yaml")

def test_read_and_dependencies(tmp_path):
    (tmp_path / "configuration.yaml").write_text("entity: light.test\npassword: hidden\n")
    result = inspect(tmp_path, "read_file", "configuration.yaml", 0)
    assert "hidden" not in result["content"]
    assert "light.test" in result["content"]
    assert "configuration.yaml" in inspect(tmp_path, "dependencies", "light.test", 0)["content"]

def test_dashboard(tmp_path):
    storage = tmp_path / ".storage"
    storage.mkdir()
    (storage / "lovelace_dashboards").write_text(json.dumps({"data": {"items": [{"id": "test", "mode": "storage"}]}}))
    (storage / "lovelace.test").write_text(json.dumps({"data": {"config": {"views": [], "token": "hidden"}}}))
    assert "test" in inspect(tmp_path, "list_dashboards", "", 0)["content"]
    assert "hidden" not in inspect(tmp_path, "dashboard", "test", 0)["content"]
    with pytest.raises(ValueError):
        inspect(tmp_path, "dashboard", "auth", 0)

def test_scrub():
    assert "secretvalue" not in scrub("password: secretvalue")


def test_mcp_response_envelope(tmp_path):
    from custom_components.ha_history_tools.inspection import inspection_response
    (tmp_path / "configuration.yaml").write_text("entity: light.test")
    raw = inspect(tmp_path, "read_file", "configuration.yaml", 0)
    response = inspection_response(raw)
    assert "content" not in response
    assert response["result"]["configuration_text"] == "entity: light.test"
    assert response["result"]["next_offset"] is None
    assert response["result"]["path"] == "configuration.yaml"
    assert "content" in raw
