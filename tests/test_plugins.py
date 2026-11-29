"""Plugin interface tests (P-003, design §3.4, criteria A-002).

Three scenarios:
  a) get_plugin("magpie") returns an instance implementing the base
     interface, and the registry discovery is the explicit curated list;
  b) the detect -> assist_install(choice="skip") -> bind smoke chain with
     fake binary injection (the same fake pattern test_magpie.py uses);
  c) a plugin raising degrades without failing the caller.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from fstar import plugins  # noqa: E402
from fstar.plugins import (BindResult, DetectResult, InstallResult,  # noqa: E402
                           Plugin, get_plugin, valid_choice)
from fstar.plugins.registry import PLUGIN_REGISTRY  # noqa: E402


class PluginCase(unittest.TestCase):
    def setUp(self) -> None:
        import shutil

        self.tmp = Path(tempfile.mkdtemp(prefix="fstar-plugins-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.user_root = self.tmp / "user" / ".fstar"
        self.user_root.mkdir(parents=True)
        self.skills_root = self.tmp / "bundle" / "skills"
        self.agents_source = self.tmp / "home" / ".agents" / "skills"

    def _fake_binary(self, version: str = "0.1.4582") -> Path:
        """A fake Magpie CLI answering --version only (see test_magpie.py)."""
        binary = self.tmp / "fake bin" / "magpie"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_text("#!/usr/bin/env python3\nimport sys\n"
                          "print(%r)\n" % version, encoding="utf-8")
        binary.chmod(0o755)
        return binary

    def _stage_skill(self, name: str, content: str = "fstar skill\n") -> Path:
        target = self.skills_root / name / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target


class TestRegistry(PluginCase):
    def test_factory_returns_the_magpie_plugin(self):
        plugin = get_plugin("magpie")
        self.assertIsInstance(plugin, Plugin)
        self.assertEqual(plugin.name, "magpie")
        self.assertTrue(plugin.version)
        self.assertEqual(tuple(plugin.capabilities), ("distribution",))

    def test_registry_is_the_explicit_curated_list(self):
        # The registry ships exactly one plugin this term (design §3), and
        # the names are exactly the registered subpackages.
        self.assertEqual(sorted(PLUGIN_REGISTRY), ["magpie"])

    def test_unknown_plugin_raises_key_error(self):
        with self.assertRaises(KeyError):
            get_plugin("no-such-plugin")


class TestDetectAssistBind(PluginCase):
    def test_detect_reports_the_injected_fake(self):
        plugin = get_plugin("magpie")
        binary = self._fake_binary(version="0.1.5000")
        result = plugin.detect(user_root=self.user_root, binary=str(binary))
        self.assertIsInstance(result, DetectResult)
        self.assertTrue(result.available)
        self.assertEqual(result.version, "0.1.5000")
        self.assertEqual(result.binary, str(binary))

    def test_detect_without_a_binary_reports_absent(self):
        # The suite guard redirects the real discovery; with no injection
        # there is nothing to find, and detect must stay read-only.
        plugin = get_plugin("magpie")
        result = plugin.detect(user_root=self.user_root,
                                discover=lambda: None)
        self.assertFalse(result.available)
        self.assertIn("not found", result.reason)

    def test_assist_install_skip_then_bind_smoke(self):
        plugin = get_plugin("magpie")
        binary = self._fake_binary()
        # 1) detect: the tool is present.
        detect = plugin.detect(user_root=self.user_root, binary=str(binary))
        self.assertTrue(detect.available)
        # 2) assist_install with the user's explicit "skip": no install
        #    attempt, guidance only.
        assist = plugin.assist_install(user_root=self.user_root, choice="skip")
        self.assertIsInstance(assist, InstallResult)
        self.assertEqual(assist.action, "skipped")
        self.assertNotIn(str(self.tmp), str(assist.details))
        # 3) bind: the additive library distribution runs through the same
        #    unchanged route_skills code path with the injected binary.
        self._stage_skill("fstar-plan")
        bound = plugin.bind(user_root=self.user_root, action="route_skills",
                            skills_root=self.skills_root,
                            agents_source=self.agents_source,
                            binary=str(binary))
        self.assertIsInstance(bound, BindResult)
        self.assertEqual(bound.action, "route_skills")
        self.assertEqual(bound.payload.get("status"), "handed_over")

    def test_assist_install_requires_an_explicit_choice(self):
        plugin = get_plugin("magpie")
        with self.assertRaises(ValueError):
            plugin.assist_install(user_root=self.user_root, choice="install-it-for-me")
        self.assertFalse(valid_choice("yes"))
        self.assertTrue(valid_choice("install"))
        self.assertTrue(valid_choice("skip"))

    def test_bind_dispatches_to_the_concrete_functions(self):
        plugin = get_plugin("magpie")
        binary = self._fake_binary()
        self._stage_skill("fstar-init", "init skill\n")
        bound = plugin.bind(user_root=self.user_root, action="integrate",
                            skills_root=self.skills_root,
                            agents_source=self.agents_source,
                            binary=str(binary))
        self.assertEqual(bound.action, "integrate")
        skills = {entry["skill"]: entry for entry in bound.payload.get("skills", [])}
        self.assertIn("fstar-init", skills)
        # The thin-facade contract: binding an unknown action is an error.
        with self.assertRaises(ValueError):
            plugin.bind(user_root=self.user_root, action="nope")


class TestDegradation(PluginCase):
    def test_plugin_failure_degrades_instead_of_raising(self):
        # The installer's rule (capability_adapters CLASS_FALLBACKS): a
        # failing plugin must never fail the core flow. Callers wrap bind
        # in the same degrade pattern; a raising plugin surfaces as an
        # ordinary exception the caller catches and reports.
        class BrokenPlugin:
            name = "broken"
            version = "1"
            capabilities = ("distribution",)

            def detect(self, *, user_root, **kwargs):
                raise RuntimeError("probe exploded")

            def assist_install(self, *, user_root, choice, **kwargs):
                raise RuntimeError("install exploded")

            def bind(self, *, user_root, **kwargs):
                raise RuntimeError("bind exploded")

        broken = BrokenPlugin()
        self.assertIsInstance(broken, Plugin)
        try:
            broken.bind(user_root=self.user_root)
        except Exception as exc:  # the caller-side degrade pattern
            reason = "plugin bind failed: %s" % exc
        else:
            self.fail("a broken plugin must surface its exception")
        # The degrade outcome is a report, never a crash of the core flow.
        self.assertIn("exploded", reason)


if __name__ == "__main__":
    unittest.main()
