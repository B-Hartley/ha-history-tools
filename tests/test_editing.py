"""Exercise real Spook file operations when the optional backend is installed."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import yaml

from custom_components.ha_history_tools.editing import (
    PENDING, UNDO, edit, editable_files,
)


class Policy(unittest.TestCase):
    def test_paths(self):
        for path in ("configuration.yaml", "scripts.yaml", ".storage/x.yaml",
                     "packages/../x.yaml", "packages/secrets.yaml",
                     "custom_components/x.yaml", "ui-test.py", "packages/.env.yaml"):
            with self.assertRaises(ValueError):
                editable_files([path])
        self.assertEqual(editable_files(["packages/x.yaml"]), {"packages/x.yaml"})


class Editor(unittest.TestCase):
    def setUp(self):
        try:
            from custom_components.spook.writing import (
                config_folder as files, config_folder_drafts as drafts,
                config_folder_files as checks,
            )
        except ModuleNotFoundError as exc:
            if exc.name != "custom_components.spook":
                raise
            self.skipTest("Install Spook 6.2 for file operation tests")
        self.api = SimpleNamespace(files=files, drafts=drafts, checks=checks)
        root = Path(self.enterContext(TemporaryDirectory()))
        self.path = root / "packages/x.yaml"
        self.path.parent.mkdir()
        self.original = b"light: off\nname: !secret example\n"
        self.path.write_bytes(self.original)
        self.folder = self.enterContext(files.open_folder(root))
        self.cache = {PENDING: {}, UNDO: {}}
        self.key = ("alice", "packages/x.yaml")

    def call(self, op="preview", check=lambda: None, **kwargs):
        return edit(self.api, self.folder, self.cache, self.key, check, op, **kwargs)

    def preview(self):
        return self.call(old="off", new="on")["preview"]

    def test_round_trip(self):
        ticket = self.preview()
        self.assertEqual(self.path.read_bytes(), self.original)
        result = self.call("apply", ticket=ticket)
        self.assertEqual(self.path.read_bytes(), self.original.replace(b"off", b"on"))
        with self.assertRaises(ValueError):
            self.call("apply", ticket=ticket)
        self.call("undo", ticket=result["undo"])
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_stale(self):
        ticket = self.preview()
        self.path.write_text("other: change\n")
        with self.assertRaises(ValueError):
            self.call("apply", ticket=ticket)
        self.assertEqual(self.path.read_text(), "other: change\n")

    def test_bad_edit(self):
        with self.assertRaises(yaml.YAMLError):
            self.call(old="off", new="[")
        for old in ("", "missing", ": "):
            with self.assertRaises(ValueError):
                self.call(old=old, new="x")
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_revoked(self):
        def revoked():
            raise PermissionError
        with self.assertRaises(PermissionError):
            self.call("apply", check=revoked, ticket=self.preview())
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_link(self):
        target = self.path.rename(self.path.with_name("other.yaml"))
        self.path.symlink_to(target)
        with self.assertRaises((PermissionError, self.api.files.FolderRefusedError)):
            self.preview()


    def test_hall_lite(self):
        from custom_components.ha_history_tools.editing import HALL_PATH

        self.key = ("alice", HALL_PATH)
        path = self.path.parent.parent / HALL_PATH
        path.parent.mkdir()
        html = "<!doctype html><html>Hall Lite 🎵" + "x" * 25000 + "</html>"
        path.write_text(html)
        first = self.call("read")
        second = self.call("read", offset=first["next_offset"])
        self.assertEqual(first["content"] + second["content"], html)
        self.assertEqual(first["sha256"], second["sha256"])
        with self.assertRaises(ValueError):
            self.call(old="</html>", new="")
        ticket = self.call(old="Hall Lite", new="New")["preview"]
        self.assertEqual(path.read_text(), html)
        result = self.call("apply", ticket=ticket)
        self.assertEqual(path.read_text(), html.replace("Hall Lite", "New"))
        self.call("undo", ticket=result["undo"])
        self.assertEqual(path.read_text(), html)
        ticket = self.call(old="Hall Lite", new="New")["preview"]
        path.write_text(html + " ")
        with self.assertRaises(ValueError):
            self.call("apply", ticket=ticket)


class Access(unittest.IsolatedAsyncioTestCase):
    async def test_access_before_loading_backend(self):
        from unittest.mock import AsyncMock
        from custom_components.ha_history_tools.editing import FILES, SETTINGS_KEY, async_edit

        user = SimpleNamespace(id="alice", is_active=True, is_admin=True)
        ctx = SimpleNamespace(platform="mcp_server", context=SimpleNamespace(user_id="alice"))
        hass = SimpleNamespace(data={SETTINGS_KEY: True, FILES: {"packages/x.yaml"}},
                               auth=SimpleNamespace(async_get_user=AsyncMock(return_value=user)),
                               config=SimpleNamespace(components={"spook"}))
        for obj, attr, bad in ((user, "is_active", False), (user, "is_admin", False),
                               (ctx, "platform", "conversation"), (hass.config, "components", set())):
            previous = getattr(obj, attr)
            setattr(obj, attr, bad)
            with self.assertRaises(PermissionError):
                await async_edit(hass, ctx, "packages/x.yaml", operation="preview")
            setattr(obj, attr, previous)
        with self.assertRaises(PermissionError):
            await async_edit(hass, ctx, "packages/y.yaml", operation="preview")
        hass.data[SETTINGS_KEY] = False
        with self.assertRaises(PermissionError):
            await async_edit(hass, ctx, "packages/x.yaml", operation="preview")


class Wildcards(unittest.TestCase):
    def test_depth_and_boundaries(self):
        from custom_components.ha_history_tools.editing import allowed
        paths = editable_files(["packages/**/*.yaml", "dashboards/**/*.yaml",
                                "ui-*.yaml", "lovelace/explicit.yml"])
        for path in ("packages/a.yaml", "packages/a/b.yaml",
                     "packages/" + "area/" * 20 + "a.yaml",
                     "dashboards/a.yaml", "dashboards/a/b/c.yaml",
                     "ui-technical.yaml", "lovelace/explicit.yml"):
            self.assertTrue(allowed(paths, path), path)
        for path in ("packages/a.yml", "packages/a.py", "packages/../a.yaml",
                     "packages/.hidden/a.yaml", "packages//a.yaml", "packages/token.yaml",
                     "packages/systems/ha-history/ha_history.yaml", "packages/*.yaml",
                     "packages/a\\b.yaml", "packages2/a.yaml", "/packages/a.yaml",
                     "ui-test/sub.yaml", "lovelace/a.yaml", "configuration.yaml",
                     "automations.yaml", "custom_components/a.yaml", ".storage/a.yaml"):
            self.assertFalse(allowed(paths, path), path)

    def test_independent_grants(self):
        from custom_components.ha_history_tools.editing import allowed
        for rule, path in (("packages/**/*.yaml", "dashboards/a.yaml"),
                           ("ui-*.yaml", "packages/ui-a.yaml"),
                           ("dashboards/**/*.yaml", "ui-a.yaml"),
                           ("packages/a.yaml", "packages/sub/a.yaml")):
            self.assertFalse(allowed(editable_files([rule]), path))
        for rule in ("**/*.yaml", "packages/*.yaml", "ui-**.yaml", None, {}):
            with self.assertRaises(ValueError):
                editable_files([rule])


class HallAccess(unittest.IsolatedAsyncioTestCase):
    async def test_independent_opt_in(self):
        from unittest.mock import AsyncMock
        from custom_components.ha_history_tools import async_setup
        from custom_components.ha_history_tools.editing import (
            HALL_ENABLED, HALL_PATH, async_edit, async_hall_lite,
        )

        user = SimpleNamespace(id="alice", is_active=True, is_admin=True)
        ctx = SimpleNamespace(platform="mcp_server", context=SimpleNamespace(user_id="alice"))
        hass = SimpleNamespace(data={}, config=SimpleNamespace(components={"spook"}),
                               auth=SimpleNamespace(async_get_user=AsyncMock(return_value=user)))
        settings = {"diagnostic_inspection": True, "editable_yaml": ["packages/**/*.yaml"]}
        self.assertTrue(await async_setup(hass, {"ha_history_tools": settings}))
        with self.assertRaises(PermissionError):
            await async_hall_lite(hass, ctx, "read")
        with self.assertRaises(ValueError):
            editable_files([HALL_PATH])
        settings["edit_hall_lite"] = True
        self.assertTrue(await async_setup(hass, {"ha_history_tools": settings}))
        self.assertIs(hass.data[HALL_ENABLED], True)
        with self.assertRaises(PermissionError):
            await async_edit(hass, ctx, HALL_PATH, operation="preview")
        with self.assertRaises(TypeError):
            await async_hall_lite(hass, ctx, "read", path="www/other.html")
        user.is_admin = False
        with self.assertRaises(PermissionError):
            await async_hall_lite(hass, ctx, "read")
