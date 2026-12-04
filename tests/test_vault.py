"""A-025: export leaves runtime out; import lists conflicts; sync excludes inbox and needs a first confirmation."""
from __future__ import annotations

import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from fstar.core import vault
from fstar.core.models import DomainError
from tests.v2_fixtures import git


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.user = base / "user"
        (self.user / "knowledge").mkdir(parents=True)
        (self.user / "knowledge" / "a.md").write_text("A\n", encoding="utf-8")
        (self.user / "inbox").mkdir()
        (self.user / "inbox" / "p.md").write_text("候选\n", encoding="utf-8")
        (self.user / "runtime").mkdir()
        (self.user / "runtime" / "mode.json").write_text("{}\n", encoding="utf-8")
        self.archive = base / "vault.zip"

    def test_export_excludes_runtime(self):
        vault.export(self.user, self.archive)
        names = zipfile.ZipFile(self.archive).namelist()
        self.assertIn("knowledge/a.md", names)
        self.assertFalse(any(n.startswith("runtime/") for n in names))

    def test_import_lists_conflicts_and_needs_decisions(self):
        vault.export(self.user, self.archive)
        other = Path(self.tmp.name) / "other"
        (other / "knowledge").mkdir(parents=True)
        (other / "knowledge" / "a.md").write_text("本机不同\n", encoding="utf-8")
        plan = vault.plan_import(other, self.archive)
        self.assertEqual(plan["conflicts"], ["knowledge/a.md"])
        self.assertIn("inbox/p.md", plan["new"])
        with self.assertRaises(DomainError):
            vault.apply_import(other, plan)
        vault.apply_import(other, plan, decisions={"knowledge/a.md": "keep"})
        self.assertEqual((other / "knowledge" / "a.md").read_text(encoding="utf-8"), "本机不同\n")
        self.assertTrue((other / "inbox" / "p.md").is_file())

    def test_unsafe_archive_refused(self):
        bad = Path(self.tmp.name) / "bad.zip"
        with zipfile.ZipFile(bad, "w") as archive:
            archive.writestr("../evil.txt", "x")
        with self.assertRaises(DomainError):
            vault.plan_import(self.user, bad)

    def test_sync_first_time_needs_yes_and_ignores_inbox(self):
        remote = Path(self.tmp.name) / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        git("init", "-q", "-b", "main", cwd=self.user)
        git("config", "user.name", "t", cwd=self.user)
        git("config", "user.email", "t@t", cwd=self.user)
        git("remote", "add", "origin", str(remote), cwd=self.user)
        with self.assertRaises(DomainError) as caught:
            vault.sync(self.user, confirmed=False, private=None)
        self.assertEqual(caught.exception.code, "vault_first_sync")
        self.assertIn("inbox/", (self.user / ".gitignore").read_text(encoding="utf-8"))
        self.assertFalse(any(f.startswith("inbox/") for f in caught.exception.details["files"]))
        self.assertTrue(vault.sync(self.user, confirmed=True, private=None)["synced"])

    def test_commit_failure_is_reported(self):
        remote = Path(self.tmp.name) / "remote2.git"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        git("init", "-q", "-b", "main", cwd=self.user)
        git("remote", "add", "origin", str(remote), cwd=self.user)
        hooks = self.user / ".git" / "hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        hook = hooks / "pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        with self.assertRaises(DomainError) as caught:
            vault.sync(self.user, confirmed=True, private=None)
        self.assertEqual(caught.exception.code, "vault_commit_failed")

    def test_public_repo_refused(self):
        git("init", "-q", "-b", "main", cwd=self.user)
        with self.assertRaises(DomainError) as caught:
            vault.sync(self.user, confirmed=True, private=False)
        self.assertEqual(caught.exception.code, "vault_public_repo")
