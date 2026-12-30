"""Opt-in MCP adapter for Spook 6.2's VS Code folder writer."""

from contextlib import ExitStack
from hashlib import sha256
import os
from pathlib import Path
import time
from types import SimpleNamespace
import uuid

from .diagnostics import page
from .inspection import MAX_BYTES, SETTINGS_KEY, authorize, safe_yaml_path, yaml_nodes

HALL_ENABLED = "ha_history_tools_edit_hall_lite"
HALL_PATH = "www/hall-lite.html"
FILES = "ha_history_tools_editable_yaml"
PENDING = "ha_history_tools_pending"
UNDO = "ha_history_tools_undo"


PATTERNS = frozenset({"packages/**/*.yaml", "dashboards/**/*.yaml", "ui-*.yaml"})


def eligible(path):
    """Validate the concrete target independently of any wildcard."""
    return (
        safe_yaml_path(path)
        and not any(char in path for char in "*?[]")
        and (path.startswith(("packages/", "dashboards/", "lovelace/"))
             or ("/" not in path and path.startswith("ui-")))
    )


def editable_files(paths):
    """Accept explicit filenames and only the documented wildcard forms."""
    if not isinstance(paths, list) or any(
        not isinstance(path, str) or (path not in PATTERNS and not eligible(path))
        for path in paths
    ):
        raise ValueError("Invalid editable_yaml list")
    return frozenset(paths)


def allowed(paths, path):
    """Match zero or more directory levels without filesystem expansion."""
    if not eligible(path):
        return False
    if path in paths:
        return True
    if not path.endswith(".yaml") or path.rsplit("/", 1)[-1] == "ha_history.yaml":
        return False
    if "/" not in path:
        return "ui-*.yaml" in paths
    root = path.split("/", 1)[0]
    return root in ("packages", "dashboards") and f"{root}/**/*.yaml" in paths


def spook_backend():
    """Load optional private APIs outside the event loop. No fallback writer."""
    from custom_components.spook.ectoplasms.spook.editor import config_folder as editor
    from custom_components.spook.writing import (
        config_folder as files,
        config_folder_drafts as drafts,
        config_folder_files as checks,
        config_writing as locks,
    )
    return SimpleNamespace(editor=editor, files=files, drafts=drafts, checks=checks, locks=locks)


def current(api, folder, path):
    with ExitStack() as stack:
        place = folder.place(stack, path)
        if place.names != tuple(path.split("/")) or place.there.st_nlink != 1:
            raise PermissionError("Linked files are excluded")
        fd = api.files.open_file(stack, place)
        with os.fdopen(fd, "rb", closefd=False) as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("File too large")
        marker = api.files.marker_of(place.there)
        if marker != api.files.marker_of(os.fstat(fd)):
            raise ValueError("File changed")
        return data, marker


def publish(api, folder, path, data, marker, check):
    """Same draft lifecycle as Spook's folder_write WebSocket command."""
    draft = api.drafts.start_draft(folder, path, len(data))
    try:
        if draft.names != tuple(path.split("/")):
            raise PermissionError("Linked files are excluded")
        draft.add(0, data)
        return api.drafts.finish_draft(folder, draft, marker, check)
    finally:
        draft.drop()


def edit(api, folder, cache, key, check, operation, old="", new="", ticket="", offset=0):
    path = key[1]
    before, marker = current(api, folder, path)
    if path == HALL_PATH and operation == "read":
        if old or new or ticket:
            raise ValueError("Read takes only an offset")
        check()
        return {"sha256": sha256(before).hexdigest(), **page(before.decode(), offset)}
    if offset:
        raise ValueError("Offset is for reads only")
    if operation == "preview":
        text = before.decode("utf-8")
        if not old or old == new or max(len(old), len(new)) > 24000:
            raise ValueError("Supply a distinct exact replacement of up to 24000 characters")
        start = text.find(old)
        if start < 0 or text.find(old, start + 1) >= 0:
            raise ValueError("Original must match exactly once")
        after = text.replace(old, new, 1).encode()
        if len(after) > MAX_BYTES:
            raise ValueError("Result too large")
        if path == HALL_PATH:
            # Catch truncated documents. This is not a JS validator or sandbox.
            html = after.decode().strip().lower()
            if ("\x00" in html or not html.startswith("<!doctype html>")
                    or not html.endswith("</html>")):
                raise ValueError("Expected a complete Hall Lite document")
        else:
            nodes = yaml_nodes(after.decode())
            if len(nodes) != 1 or nodes[0].id not in ("mapping", "sequence"):
                raise ValueError("Expected one YAML mapping or sequence")
        ticket = uuid.uuid4().hex
        check()
        cache[PENDING][key] = (ticket, marker, after, time.monotonic() + 600)
        return {"preview": ticket, "line": text.count("\n", 0, start) + 1,
                "before_sha256": sha256(before).hexdigest(),
                "after_sha256": sha256(after).hexdigest(), "saved": False}

    if operation not in ("apply", "undo") or old or new:
        raise ValueError("Use only path and ticket for apply or undo")
    pending = cache[PENDING if operation == "apply" else UNDO].get(key)
    if not pending or pending[0] != ticket or pending[1] != marker or time.monotonic() >= pending[3]:
        raise ValueError("Wrong ticket, expired or file changed")
    seen = api.checks.marker_of_text(folder, path, sha256(before).hexdigest())
    if seen != marker:
        raise ValueError("File changed")
    result = publish(api, folder, path, pending[2], marker, check)
    cache[PENDING].pop(key, None)
    cache[UNDO].pop(key, None)
    reply = {"saved": True, "sha256": result["hash"], "reloaded": False}
    if operation == "apply":
        undo = uuid.uuid4().hex
        cache[UNDO][key] = (undo, result["marker"], before, float("inf"))
        reply["undo"] = undo
    return reply


async def async_edit(hass, context, path, **args):
    if path == HALL_PATH:
        raise PermissionError("Use the dedicated Hall Lite tool")
    return await _run(hass, context, path, args)


async def async_hall_lite(hass, context, operation, old="", new="", ticket="", offset=0):
    """No caller-supplied file name or directory."""
    return await _run(hass, context, HALL_PATH, {
        "operation": operation, "old": old, "new": new, "ticket": ticket, "offset": offset,
    })


async def _run(hass, context, path, args):
    await authorize(hass, context)
    uid = context.context.user_id
    user = await hass.auth.async_get_user(uid)

    def check():
        enabled = (hass.data.get(HALL_ENABLED) is True if path == HALL_PATH
                   else allowed(hass.data.get(FILES, ()), path))
        if (not user or not user.is_active or not user.is_admin or user.id != uid
                or hass.data.get(SETTINGS_KEY) is not True
                or not enabled
                or "spook" not in hass.config.components):
            raise PermissionError("Requires admin, enabled file and loaded Spook")

    check()
    api = await hass.async_add_executor_job(spook_backend)
    async with api.locks.writing(hass):
        await authorize(hass, context)
        check()
        root = Path(hass.config.config_dir)
        databases = api.editor.databases_of(hass)
        cache = {k: hass.data.setdefault(k, {}) for k in (PENDING, UNDO)}

        def run():
            with api.editor.open_home(root, databases) as folder:
                return edit(api, folder, cache, (uid, path), check, **args)

        return await api.locks.async_until_done(hass, run)
