"""A-027: configuration holds one language field and defaults to the system style."""
from __future__ import annotations

import unittest

from fstar.core.paths import DEFAULT_LANGUAGE, language, verify_timeout, exit_checks


class ConfigLanguageTests(unittest.TestCase):
    def test_single_language_field(self):
        self.assertEqual(language({"language": "en"}), "en")
        self.assertEqual(language({}), DEFAULT_LANGUAGE)
        self.assertEqual(language({"interaction": "en"}), DEFAULT_LANGUAGE)

    def test_timeout_default_and_override(self):
        self.assertEqual(verify_timeout({}), 600)
        self.assertEqual(verify_timeout({"verify_timeout": 30}), 30)
        self.assertEqual(verify_timeout({"verify_timeout": 0}), 600)

    def test_exit_checks_mapping(self):
        self.assertEqual(exit_checks({"exit_checks": {"work": "make lint"}}), {"work": "make lint"})
        self.assertEqual(exit_checks({}), {})
