"""Opt-in, bounded, read-only configuration inspection."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat

from .diagnostics import page, redact

SETTINGS_KEY = "ha_history_tools_inspection"
MAX_BYTES = 2_000_000
MAX_FILES = 1000
ROOT_FILES = {"configuration.yaml", "automations.yaml", "scripts.yaml", "scenes.yaml", "groups.yaml", "ui-lovelace.yaml"}
ROOT_DIRS = {"packages", "blueprints", "dashboards", "lovelace", "custom_components"}
DENIED = re.compile(r"secret|credential|password|token|auth|private|\.env", re.I)
INLINE = re.compile(r"(?im)^([^\n]*?(?:password|passwd|token|secret|api[_-]?key|authorization|cookie|credential)[^\n:=]*[:=])[^\n]*")
URL_AUTH = re.compile(r"(?i)(https?://)[^/\s@]+@")
BEARER = re.compile(r"(?i)bearer\s+[a-z0-9._~+/-]+=*")


def allowed_path(name):
    parts = name.split("/")
    if any(not p or p in {".", ".."} or p.startswith(".") or DENIED.search(p) for p in parts):
        return False
    if len(parts) == 1:
        return name in ROOT_FILES
    if parts[0] not in ROOT_DIRS:
        return False
    suffix = Path(name).suffix
    return suffix in ({".py", ".json", ".yaml", ".yml", ".js", ".ts"} if parts[0] == "custom_components" else {".yaml", ".yml"})


def read_bounded(root, name, storage=False):
    """Open relative to directory descriptors; never follow symlinks."""
    if not storage and not allowed_path(name):
        raise PermissionError("Configuration path is not approved")
    if storage and not re.fullmatch(r"\.storage/lovelace(?:_dashboards|_resources|\.[a-zA-Z0-9_-]+)?", name):
        raise PermissionError("Storage path is not approved")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        parts = name.split("/")
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        child = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(child, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
                raise ValueError("Not a regular file within the size limit")
            data = stream.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("File exceeds size limit")
            return data.decode("utf-8")
    finally:
        os.close(fd)


def scrub(text):
    """Best effort only; approved sources may still contain inline secrets."""
    return BEARER.sub("Bearer [REDACTED]", URL_AUTH.sub(r"\1[REDACTED]@", INLINE.sub(r"\1 [REDACTED]", text)))


def inventory(root):
    files = []
    for name in sorted(ROOT_FILES):
        if (Path(root) / name).is_file() and not (Path(root) / name).is_symlink():
            files.append(name)
    for directory in sorted(ROOT_DIRS):
        base = Path(root) / directory
        if base.is_symlink():
            continue
        for parent, dirs, names in os.walk(base, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not DENIED.search(d) and not (Path(parent) / d).is_symlink())
            for name in sorted(names):
                path = Path(parent) / name
                relative = path.relative_to(root).as_posix()
                if allowed_path(relative) and not path.is_symlink() and path.is_file():
                    files.append(relative)
                    if len(files) >= MAX_FILES:
                        return sorted(files), True
    return sorted(files), False


def storage_read(root, name):
    try:
        return json.loads(read_bounded(root, ".storage/" + name, storage=True)).get("data", {})
    except FileNotFoundError:
        return {}


def dashboard_list(root):
    data = storage_read(root, "lovelace_dashboards")
    return [{"id": "default", "url_path": "lovelace", "mode": "storage_or_yaml"}] + [
        {k: item.get(k) for k in ("id", "url_path", "title", "mode", "require_admin")}
        for item in data.get("items", []) if isinstance(item, dict)
    ]


async def authorize(hass, context):
    if context.platform != "mcp_server" or not context.context or not context.context.user_id:
        raise PermissionError("Authenticated MCP administrator required")
    user = await hass.auth.async_get_user(context.context.user_id)
    if not user or not user.is_active or not user.is_admin or hass.data.get(SETTINGS_KEY) is not True:
        raise PermissionError("Administrator and local diagnostic_inspection opt-in required")


def inspect(root, operation, path, offset):
    if operation == "list_files":
        files, truncated = inventory(root)
        return {"truncated": truncated, **page(json.dumps(files, indent=2), offset)}
    if operation == "list_dashboards":
        value = dashboard_list(root)
    elif operation == "dashboard_resources":
        value = storage_read(root, "lovelace_resources")
    elif operation == "dashboard":
        if path == "default":
            value = storage_read(root, "lovelace")
            if not value:
                return {"format": "yaml", **page(scrub(read_bounded(root, "ui-lovelace.yaml")), offset)}
        else:
            match = next((d for d in dashboard_list(root) if d["id"] == path), None)
            if not match or match.get("mode") != "storage":
                raise ValueError("Select a listed storage dashboard ID; YAML dashboards use read_file")
            value = storage_read(root, "lovelace." + path)
        if not value:
            raise ValueError("No stored dashboard configuration found")
    elif operation == "read_file":
        return {"path": path, **page(scrub(read_bounded(root, path)), offset)}
    elif operation == "dependencies":
        if not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", path):
            raise ValueError("Exact entity ID required")
        pattern = re.compile(r"(?<![\w.])" + re.escape(path) + r"(?![\w.])")
        files, truncated = inventory(root)
        hits = []
        skipped = 0
        for name in files[:250]:
            try:
                body = read_bounded(root, name)
                lines = [i for i, line in enumerate(body.splitlines(), 1) if pattern.search(line)]
                if lines:
                    hits.append({"path": name, "lines": lines[:100]})
            except (OSError, ValueError):
                skipped += 1
        for dashboard in dashboard_list(root)[:50]:
            try:
                key = "lovelace" if dashboard["id"] == "default" else "lovelace." + dashboard["id"]
                if pattern.search(json.dumps(storage_read(root, key))):
                    hits.append({"dashboard": dashboard["id"]})
            except (OSError, ValueError):
                skipped += 1
        return {"partial": truncated or len(files) > 250 or skipped > 0, "skipped": skipped, "note": "Literal references only; dynamic templates and runtime dependencies may be missed", **page(json.dumps(hits, indent=2), offset)}
    else:
        raise ValueError("Unknown inspection operation")
    return {"format": "json", **page(scrub(json.dumps(redact(value), indent=2, ensure_ascii=False)), offset)}


def inspection_response(result):
    """Avoid the MCP transport's reserved top-level content field."""
    payload = dict(result)
    payload["configuration_text"] = payload.pop("content")
    return {"result": payload}


async def read_inspection(hass, context, operation, path="", offset=0):
    await authorize(hass, context)
    result = await hass.async_add_executor_job(inspect, hass.config.config_dir, operation, path, offset)
    await authorize(hass, context)
    return inspection_response(result)
