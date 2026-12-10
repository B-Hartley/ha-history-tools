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


def test_yaml_dashboard_and_nested_includes(tmp_path):
    (tmp_path / "configuration.yaml").write_text(
        "lovelace:\n  dashboards:\n    lovelace-floorplan:\n      mode: yaml\n"
        "      filename: ui-floorplan.yaml\n      title: Floorplan\n"
        "template: !include templates.yaml\n"
    )
    (tmp_path / "ui-floorplan.yaml").write_text("views: !include_dir_list views")
    (tmp_path / "templates.yaml").write_text("sensor: !include extra.yaml")
    (tmp_path / "extra.yaml").write_text("entity: sensor.test")
    (tmp_path / "views").mkdir()
    (tmp_path / "views" / "room.yaml").write_text("entity: light.test")
    (tmp_path / "unrelated.yaml").write_text("not approved")
    dashboards = json.loads(inspect(tmp_path, "list_dashboards", "", 0)["content"])
    assert any(d["id"] == "lovelace-floorplan" for d in dashboards)
    assert "views:" in inspect(tmp_path, "dashboard", "lovelace-floorplan", 0)["content"]
    files = json.loads(inspect(tmp_path, "list_files", "", 0)["content"])
    assert {"ui-floorplan.yaml", "views/room.yaml", "extra.yaml"} <= set(files)
    assert "entity: sensor.test" in inspect(tmp_path, "read_file", "extra.yaml", 0)["content"]
    with pytest.raises(PermissionError):
        inspect(tmp_path, "read_file", "unrelated.yaml", 0)
    assert "views/room.yaml" in inspect(tmp_path, "dependencies", "light.test", 0)["content"]


def test_includes_do_not_expand_secrets_or_follow_symlinks(tmp_path):
    (tmp_path / "configuration.yaml").write_text(
        "a: !include secrets.yaml\nb: !include link.yaml\nc: !secret some_secret\n"
    )
    (tmp_path / "secrets.yaml").write_text("some_secret: hidden")
    (tmp_path / "link.yaml").symlink_to(tmp_path / "secrets.yaml")
    files = json.loads(inspect(tmp_path, "list_files", "", 0)["content"])
    assert "secrets.yaml" not in files
    assert "link.yaml" not in files
    for name in ("secrets.yaml", "link.yaml"):
        with pytest.raises(PermissionError):
            inspect(tmp_path, "read_file", name, 0)


def test_inventory_and_dependencies_continue_past_old_limits(tmp_path, monkeypatch):
    from custom_components.ha_history_tools import inspection
    monkeypatch.setattr(inspection, "MAX_SCAN_FILES", 10)
    component = tmp_path / "custom_components" / "test"
    component.mkdir(parents=True)
    for index in range(1010):
        (component / f"f{index:04}.py").write_text(
            "sensor.test" if index == 1009 else "pass"
        )
    listing = inspect(tmp_path, "list_files", "", 0)
    assert listing["file_count"] == 1010
    assert listing["next_offset"] is not None
    assert listing["truncated"] is False
    offset = 0
    found = []
    while offset is not None:
        response = inspect(tmp_path, "dependencies", "sensor.test", offset)
        found.extend(json.loads(response["content"]))
        offset = response["next_offset"]
    assert any(h.get("path", "").endswith("f1009.py") for h in found)
