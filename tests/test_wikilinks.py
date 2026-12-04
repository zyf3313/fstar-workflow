"""A-026: [[name]] links resolve to entry paths through the generated index."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fstar.core import knowledge
from tests.test_rule_loading import entry


class WikiLinkTests(unittest.TestCase):
    def test_resolve(self):
        with tempfile.TemporaryDirectory() as tmp:
            user = Path(tmp)
            entry(user, "提交规范", "trigger: always")
            entry(user / "sub", "api-style", "trigger: auto\ndescription: 写接口时")
            index = knowledge.build_index(user, None)
            links = knowledge.resolve_links("见 [[提交规范]]、[[api-style|接口]] 和 [[不存在]]", index)
            self.assertTrue(links["提交规范"].endswith("提交规范.md"))
            self.assertTrue(links["api-style"].endswith("sub/api-style.md"))
            self.assertIsNone(links["不存在"])
