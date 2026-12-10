"""Offline coverage for POSIX plugin preparation and rollback."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from relay import codex_cli, settings
from scripts import plugin_setup


class CodexResolutionTests(unittest.TestCase):
    def test_linux_uses_path_even_with_localappdata_set(self):
        with tempfile.TemporaryDirectory() as directory:
            bin_dir = Path(directory, "OpenAI", "Codex", "bin", "version")
            bin_dir.mkdir(parents=True)
            (bin_dir / "codex.exe").touch()
            path_cli = str(Path(directory, "codex"))
            with (patch.dict(os.environ, {"LOCALAPPDATA": directory}, clear=True),
                  patch.object(sys, "platform", "linux"),
                  patch.object(codex_cli.shutil, "which", return_value=path_cli) as which):
                self.assertEqual(codex_cli.resolve_command("auto"), [path_cli])
                which.assert_called_once_with("codex")

    def test_mac_falls_back_to_documented_app_path(self):
        bundle_cli = "/Applications/Codex.app/Contents/Resources/codex"
        with (patch.dict(os.environ, {}, clear=True), patch.object(sys, "platform", "darwin"),
              patch.object(codex_cli.shutil, "which", side_effect=[None, bundle_cli])):
            self.assertEqual(codex_cli.resolve_command("auto"), [bundle_cli])

    @unittest.skipUnless(sys.platform == "win32", "Windows Desktop codex.exe discovery")
    def test_windows_prefers_desktop_over_path(self):
        with tempfile.TemporaryDirectory() as directory:
            bin_dir = Path(directory, "OpenAI", "Codex", "bin", "version")
            bin_dir.mkdir(parents=True)
            bundle_cli = bin_dir / "codex.exe"
            bundle_cli.touch()
            with (patch.dict(os.environ, {"LOCALAPPDATA": directory}, clear=True),
                  patch.object(codex_cli.shutil, "which") as which):
                self.assertEqual(codex_cli.resolve_command("auto"), [str(bundle_cli)])
                which.assert_not_called()


class PluginSetupTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.config = self.home / "config.toml"
        self.skill = self.home / "skills" / "relay" / "SKILL.md"
        self.skill.parent.mkdir(parents=True)
        self.skill.write_text("old skill", encoding="utf-8")
        self.agent = self.home / "agents" / "orchestrator_expert.toml"
        self.source = self.home / "orchestrator" / "local-marketplace"
        self.settings = self.source.parent / "orchestrator.toml"
        self.other_config = '[mcp_servers.other]\ncommand = "other"\n'
        self.original = ('model = "x"\n[mcp_servers.relay]\ncommand = "python"\n'
                         '[mcp_servers.relay.env]\nNAME = "value"\n'
                         f'[[skills.config]]\npath = {json.dumps(str(self.skill))}\nenabled = false\n'
                         + self.other_config).replace("\n", "\r\n").encode("utf-8")
        self.config.write_bytes(self.original)
        self.enterContext(patch.dict(os.environ, {"CODEX_HOME": str(self.home),
                                                 "RELAY_CONFIG": str(self.home / "absent"),
                                                 "RELAY_CODEX_COMMAND": json.dumps([sys.executable])}))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(redirect_stderr(io.StringIO()))

    def test_dry_run_leaves_install_and_uninstall_untouched(self):
        paths = sorted(self.home.rglob("*"))
        if sys.platform == "win32":
            plugin_setup.setup("install", dry_run=True, with_native_agent=True)
            plugin_setup.setup("uninstall", dry_run=True, with_native_agent=False)
        else:
            for script, extra in (("install.sh", ["--with-native-agent"]), ("uninstall.sh", [])):
                with self.subTest(script=script):
                    result = subprocess.run(["sh", str(plugin_setup.REPO / "scripts" / script), "--dry-run", *extra],
                                            check=True, capture_output=True, text=True, timeout=15)
                    self.assertIn("[dry-run]", result.stdout)
        self.assertEqual(sorted(self.home.rglob("*")), paths)
        self.assertEqual(self.config.read_bytes(), self.original)

    def test_install_prepares_python3_source_and_remove_uses_plugin_entry_point(self):
        with patch.object(settings, "install_plugin", return_value={}) as install:
            plugin_setup.setup("install", dry_run=False, with_native_agent=True)
        install.assert_called_once_with(str(self.source))
        server = json.loads((self.source / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]["orchestrator"]
        self.assertEqual(server["command"], sys.executable)
        self.assertTrue((self.source / server["args"][-1]).is_file())
        self.assertTrue(self.agent.is_file())
        self.assertTrue(self.settings.is_file())
        self.assertFalse(self.skill.exists())
        expected = ('model = "x"\n' + self.other_config).replace("\n", "\r\n").encode("utf-8")
        self.assertEqual(self.config.read_bytes(), expected)
        backup, = self.home.glob("config.toml.orchestrator-backup-*")
        self.assertEqual(backup.read_bytes(), self.original)
        with self.config.open("a", encoding="utf-8") as fh:
            fh.write('\n[plugins."orchestrator@codex-orchestrator"]\nenabled = true\n')
        with patch.object(settings, "uninstall_plugin", return_value={}) as uninstall:
            plugin_setup.setup("uninstall", dry_run=False, with_native_agent=False)
        uninstall.assert_called_once_with()
        self.assertFalse(self.source.exists())
        self.assertFalse(self.agent.exists())
        self.assertTrue(self.settings.is_file())

    def test_install_failure_restores_config_and_legacy_skill(self):
        def reject(_source):
            self.config.write_text("partial Codex write", encoding="utf-8")
            raise RuntimeError("plugin/install rejected")

        with patch.object(settings, "install_plugin", side_effect=reject):
            with self.assertRaisesRegex(RuntimeError, "plugin/install rejected"):
                plugin_setup.setup("install", dry_run=False, with_native_agent=True)
        self.assertEqual(self.config.read_bytes(), self.original)
        self.assertTrue(self.skill.is_file())
        self.assertFalse(self.agent.exists())
        self.assertFalse(self.source.exists())
        self.assertFalse(self.settings.exists())
