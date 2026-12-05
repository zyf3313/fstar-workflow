"""Round-4 findings: pre_tool drops allow-with-input decisions; an install
with a different launcher path leaves stale registrations."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fstar.agents import gates, hooks
from fstar.install import installer
from tests.hook_fixtures import HookCase


class PreToolPassThroughTests(HookCase):
    def _seed_path_rule(self):
        from fstar.core import knowledge, paths
        user_dir = paths.user_knowledge_path(self.user)
        user_dir.mkdir(parents=True, exist_ok=True)
        meta = {"trigger": "path", "paths": "src/**", "description": "src 规则",
                "source": "conversation:test"}
        (user_dir / "src-rule.md").write_text(knowledge.render(meta, "PATHRULE 标记正文"), encoding="utf-8")

    def test_read_with_path_rule_reaches_the_host(self):
        """The full hook path, not just gates.decide, must carry the context."""
        import os
        self._seed_path_rule()
        with mock.patch.dict(os.environ, {"FSTAR_USER_ROOT": str(self.user)}):
            document = hooks.pre_tool(self.payload(
                tool_name="Read", tool_input={"file_path": str(self.project.root / "src" / "a.py")}))
        specific = document.get("hookSpecificOutput") or {}
        self.assertEqual("allow", specific.get("permissionDecision"))
        self.assertIn("PATHRULE 标记正文", (specific.get("updatedInput") or {}).get("additionalContext", ""))

    def test_read_without_rule_stays_silent(self):
        import os
        with mock.patch.dict(os.environ, {"FSTAR_USER_ROOT": str(self.user)}):
            document = hooks.pre_tool(self.payload(
                tool_name="Read", tool_input={"file_path": str(self.project.root / "docs" / "b.md")}))
        self.assertEqual({}, document)


class StaleLauncherTests(unittest.TestCase):
    def _tmp_name(self):
        return self._tmp.name

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.project = base / "repo"
        (self.project / ".fstar").mkdir(parents=True)
        (self.project / ".fstar" / ".schema-version").write_text("2\n", encoding="utf-8")
        self.user = base / "user"
        self.user.mkdir()
        self.roots = installer.Roots(self.project, False, self.user)
        other = self._tmp.name + "/other/fstar.cjs"
        Path(other).parent.mkdir(parents=True, exist_ok=True)
        Path(other).write_text("#!/usr/bin/env node\n", encoding="utf-8")
        with mock.patch.object(installer, "LAUNCHER", Path(other)):
            installer._apply_hooks(self.roots)

    def _commands(self):
        data = json.loads(self.roots.settings.read_text(encoding="utf-8"))
        return [h["command"] for ev in data["hooks"].values() for m in ev for h in m["hooks"]]

    def test_install_replaces_a_foreign_launcher_path(self):
        newer = self._tmp_name() + "/newer/fstar.cjs"
        Path(newer).parent.mkdir(parents=True, exist_ok=True)
        Path(newer).write_text("#!/usr/bin/env node\n", encoding="utf-8")
        with mock.patch.object(installer, "LAUNCHER", Path(newer)):
            installer._apply_hooks(self.roots)
        commands = self._commands()
        self.assertEqual(len(installer.HOOK_EVENTS), len(commands))
        for command in commands:
            self.assertIn("newer/fstar.cjs", command)
        self.assertNotIn("other/fstar.cjs", " ".join(commands))

    def test_doctor_reports_missing_when_only_a_stale_path_exists(self):
        newer = self._tmp_name() + "/newer/fstar.cjs"
        Path(newer).parent.mkdir(parents=True, exist_ok=True)
        Path(newer).write_text("#!/usr/bin/env node\n", encoding="utf-8")
        with mock.patch.object(installer, "LAUNCHER", Path(newer)):
            report = installer.plan_hooks(self.roots)
        self.assertFalse(report["registered"])
        self.assertFalse(all(report["present"].values()))


if __name__ == "__main__":
    unittest.main()
