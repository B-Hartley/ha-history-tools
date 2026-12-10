"""Opt-in, bounded, read-only configuration inspection."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat

import yaml

from .diagnostics import page, redact

SETTINGS_KEY = "ha_history_tools_inspection"
MAX_BYTES = 2_000_000
MAX_SCAN_FILES = 200
MAX_SCAN_BYTES = 16_000_000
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


def safe_yaml_path(name):
    """Only non-hidden, non-sensitive YAML paths under the configuration root."""
    return isinstance(name, str) and not any(
        not p or p in {".", ".."} or p.startswith(".") or DENIED.search(p)
        or "\\" in p for p in name.split("/")
    ) and Path(name).suffix in {".yaml", ".yml"} and name.split("/")[0] not in {
        "www", "media", "backups", "custom_components", "deps", "tts"
    }


def read_bounded(root, name, storage=False, approved_yaml=()):

    """Open relative to directory descriptors; never follow symlinks."""
    if not storage and not allowed_path(name) and not (safe_yaml_path(name) and name in approved_yaml):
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


def yaml_nodes(text):
    """Compose only; never evaluate HA tags or expand secrets."""
    return list(yaml.compose_all(text, Loader=yaml.SafeLoader))


def walk_nodes(nodes):
    pending = list(nodes)
    seen = set()
    while pending:
        node = pending.pop()
        if node is None or id(node) in seen:
            continue
        seen.add(id(node))
        yield node
        if isinstance(node, yaml.MappingNode):
            for key, val in node.value:
                pending.extend((key, val))
        elif isinstance(node, yaml.SequenceNode):
            pending.extend(node.value)


def mapping(node):
    if isinstance(node, yaml.MappingNode):
        return {k.value: v for k, v in node.value if isinstance(k, yaml.ScalarNode)}
    return {}


def scalar(node, default=None):
    return node.value if isinstance(node, yaml.ScalarNode) else default


def yaml_dashboards(root):
    try:
        nodes = yaml_nodes(read_bounded(root, "configuration.yaml"))
    except (OSError, ValueError, yaml.YAMLError):
        return []
    result = []
    for node in nodes:
        lovelace = mapping(mapping(node).get("lovelace"))
        for ident, value in mapping(lovelace.get("dashboards")).items():
            fields = mapping(value)
            filename = scalar(fields.get("filename"))
            if scalar(fields.get("mode")) == "yaml" and safe_yaml_path(filename):
                result.append({
                    "id": ident, "url_path": ident, "mode": "yaml",
                    "filename": filename, "title": scalar(fields.get("title"), ident),
                    "require_admin": scalar(fields.get("require_admin"), "false").lower() == "true",
                })
    return result


def walk_files(root, directory):
    base = Path(root) / directory
    if any(p.is_symlink() for p in [base, *base.parents] if p != Path(root) and Path(root) in p.parents):
        return
    for parent, dirs, names in os.walk(base, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not DENIED.search(d) and not (Path(parent) / d).is_symlink())
        for name in sorted(names):
            path = Path(parent) / name
            if not path.is_symlink() and path.is_file():
                yield path.relative_to(root).as_posix()


def discover_yaml(root):
    """Follow literal HA include tags, without executing constructors."""
    pending = set(ROOT_FILES)
    pending.update(d["filename"] for d in yaml_dashboards(root))
    for directory in ROOT_DIRS - {"custom_components"}:
        pending.update(p for p in walk_files(root, directory) if safe_yaml_path(p))
    visited = set()
    approved = set()
    failures = []
    tags = {"!include", "!include_dir_list", "!include_dir_named",
            "!include_dir_merge_list", "!include_dir_merge_named"}
    while pending:
        name = min(pending)
        pending.remove(name)
        if name in visited or not safe_yaml_path(name):
            continue
        visited.add(name)
        try:
            body = read_bounded(root, name, approved_yaml={name})
        except FileNotFoundError:
            if name not in ROOT_FILES:
                failures.append(name)
            continue
        except (OSError, ValueError):
            failures.append(name)
            continue
        approved.add(name)
        try:
            nodes = yaml_nodes(body)
        except yaml.YAMLError:
            failures.append(name)
            continue
        for node in walk_nodes(nodes):
            if not isinstance(node, yaml.ScalarNode) or node.tag not in tags:
                continue
            raw = node.value
            # Reject traversal even when it would normalize inside /config.
            if not raw or any(not p or p in {".", ".."} or p.startswith(".") or DENIED.search(p) or "\\" in p for p in raw.split("/")):
                continue
            target = (Path(name).parent / raw).as_posix()
            if node.tag == "!include":
                if safe_yaml_path(target):
                    pending.add(target)
            elif target.split("/")[0] not in {"www", "media", "backups", "custom_components", "deps", "tts"}:
                pending.update(p for p in walk_files(root, target) if safe_yaml_path(p))
    return approved, failures


def inventory(root):
    approved, failures = discover_yaml(root)
    files = set(approved)
    files.update(p for p in walk_files(root, "custom_components") if allowed_path(p))
    return sorted(files), failures


def storage_read(root, name):
    try:
        return json.loads(read_bounded(root, ".storage/" + name, storage=True)).get("data", {})
    except FileNotFoundError:
        return {}


def dashboard_list(root):
    data = storage_read(root, "lovelace_dashboards")
    return [{"id": "default", "url_path": "lovelace", "mode": "storage_or_yaml"}] + yaml_dashboards(root) + [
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
        files, failures = inventory(root)
        return {"truncated": False, "discovery_failures": failures[:100], "failure_count": len(failures), "file_count": len(files), **page(json.dumps(files, indent=2), offset)}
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
            if not match:
                raise ValueError("Select a listed dashboard ID")
            if match.get("mode") == "yaml":
                filename = match["filename"]
                return {"format": "yaml", "path": filename, **page(scrub(read_bounded(root, filename, approved_yaml={filename})), offset)}
            if match.get("mode") != "storage":
                raise ValueError("Dashboard mode not supported")
            value = storage_read(root, "lovelace" if path == "lovelace" else "lovelace." + path)
        if not value:
            raise ValueError("No stored dashboard configuration found")
    elif operation == "read_file":
        approved, _ = discover_yaml(root) if not allowed_path(path) else ((), ())
        return {"path": path, **page(scrub(read_bounded(root, path, approved_yaml=approved)), offset)}
    elif operation == "dependencies":
        if not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", path):
            raise ValueError("Exact entity ID required")
        pattern = re.compile(r"(?<![\w.])" + re.escape(path) + r"(?![\w.])")
        files, failures = inventory(root)
        approved = set(files)
        # Configuration first; source code later. Page scanning by file index.
        files.sort(key=lambda name: (name.startswith("custom_components/"), name))
        dashboards = [d for d in dashboard_list(root) if d["mode"] != "yaml"]
        targets = [(name, False) for name in files] + [
            ("lovelace" if d["id"] in {"default", "lovelace"} else "lovelace." + d["id"], True)
            for d in dashboards
        ]
        targets = list(dict.fromkeys(targets))
        if offset < 0 or offset > len(targets):
            raise ValueError("Offset is outside the scan")
        hits = []
        skipped = []
        scanned_bytes = 0
        index = offset
        while index < len(targets) and index - offset < MAX_SCAN_FILES and scanned_bytes < MAX_SCAN_BYTES:
            name, storage = targets[index]
            index += 1
            try:
                body = read_bounded(root, ".storage/" + name if storage else name,
                                    storage=storage, approved_yaml=approved)
                scanned_bytes += len(body.encode("utf-8"))
                lines = [i for i, line in enumerate(body.splitlines(), 1) if pattern.search(line)]
                if lines:
                    hits.append({"dashboard" if storage else "path": name,
                                 "lines": lines[:100], "match_count": len(lines)})
            except FileNotFoundError:
                if not storage:
                    skipped.append(name)
            except (OSError, ValueError):
                skipped.append(name)
        content = json.dumps(hits, indent=2)
        # Preserve every hit within this scan page, even for many matching files.
        while len(content) > 24000 and len(hits) > 1:
            last = hits.pop()
            last_name = last.get("dashboard", last.get("path"))
            index = next(i for i in range(offset, index) if targets[i][0] == last_name and targets[i][1] == ("dashboard" in last))
            content = json.dumps(hits, indent=2)
        return {"partial": index < len(targets) or bool(failures or skipped),
                "skipped": skipped, "discovery_failure_count": len(failures),
                "offset": offset, "next_offset": index if index < len(targets) else None,
                "total_files": len(targets), "total_characters": len(content),
                "note": "Offset is a file index for dependencies; literal references only. File changes between pages may change the scan.",
                "content": content}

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
