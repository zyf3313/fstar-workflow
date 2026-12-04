"""A-030: removed commands and features stay removed.

0.14 surfaces (extension packs, grants/leases, doc-edit, unified acceptance,
cross-project master tasks, the old evidence/dispatch machinery, Magpie
integration) must not come back; the 0.15 surface is what design 7.2 lists.
"""
from __future__ import annotations

import argparse
import importlib
import unittest

from fstar import cli


def _subcommand_names(parser) -> set:
    action = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    return set(action.choices)


class RemovedSurfaceTests(unittest.TestCase):
    def test_removed_commands_gone(self):
        names = _subcommand_names(cli.build_parser())
        for gone in ("extension", "schema", "review", "correction", "acceptance",
                     "evidence", "dispatch", "continue", "doc-edit", "resource",
                     "resource-install", "resource-update", "resource-doctor",
                     "resource-inspect", "learn"):
            self.assertNotIn(gone, names, "removed command resurrected: %s" % gone)

    def test_current_surface_present(self):
        names = _subcommand_names(cli.build_parser())
        # migrate lands with S12, bug with S13, install family with S14.
        expected = {"mode", "confirm", "next", "return", "verify", "accept", "task",
                    "state", "drop", "archive", "note", "export", "import", "sync",
                    "agenda", "init", "rebind", "hook"}
        self.assertTrue(expected <= names, "missing: %s" % sorted(expected - names))
        self.assertLessEqual(len(names), 24 + 2, "more commands than designed: %s" % sorted(names))

    def test_removed_modules_gone(self):
        for module in ("fstar.core.evidence", "fstar.core.dispatch", "fstar.core.crossproject",
                       "fstar.core.extensions", "fstar.core.learn_bridge", "fstar.core.content",
                       "fstar.plugins.capability_adapters", "fstar.plugins.registry",
                       "fstar.install.global_resources"):
            with self.assertRaises(ImportError, msg=module):
                importlib.import_module(module)

    def test_no_leases_extensions_or_statuses_in_schema_2(self):
        from fstar.core import models
        task = models.new_task("t", "title", "full", now="2026-01-01T00:00:00Z",
                               git={"branch": "b", "base": "", "worktree": "", "commit": ""})
        # new_task fills the required subset; A-005 covers the full validation.
        self.assertLessEqual(set(task), set(models.FIELDS))
        for gone in ("extensions", "lease", "leases", "status", "statusDetail",
                     "workItems", "nextStep", "deliverables", "documents"):
            self.assertNotIn(gone, task, "0.14 field resurrected: %s" % gone)
        self.assertEqual(models.MODES, ("fix", "full"))

    def test_state_has_no_set_subcommands(self):
        # 0.14 `state set-status` and friends are gone; state is read-only.
        parser = cli.build_parser()
        action = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        state = action.choices["state"]
        subs = [a for a in state._actions if isinstance(a, argparse._SubParsersAction)]
        self.assertEqual(subs, [])
