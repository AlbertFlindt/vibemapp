"""Smart Layers rule files: export, import and merging."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from vibemapp.backend import smart_layers as sl
from vibemapp.models import AppRule, RuleMatch
from vibemapp.ui import rules_model as rm

FIREFOX = AppRule("firefox", "Firefox", 1)
KITTY = AppRule("kitty", "Kitty", 2, title_pattern="vim")
STEAM = AppRule("", "All Steam Games", 3, match=RuleMatch.STEAM_GAME)


class RuleFileTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        data = sl.rules_to_file([FIREFOX, KITTY, STEAM], 0, "Flindt")
        self.assertEqual(data["format"], sl.RULE_FILE_FORMAT)
        self.assertEqual(data["layout"], "Flindt")
        rules, fallback, invalid = sl.rules_from_file(json.loads(json.dumps(data)))
        self.assertEqual(rules, [FIREFOX, KITTY, STEAM])
        self.assertEqual((fallback, invalid), (0, 0))

    def test_bare_list_and_whole_config(self) -> None:
        self.assertEqual(sl.rules_from_file([sl.rule_to_json(FIREFOX)])[0], [FIREFOX])
        config = {"version": 1, "layouts": {"abc": {"fallback": 2,
                                                     "rules": [sl.rule_to_json(KITTY)]}}}
        self.assertEqual(sl.rules_from_file(config), ([KITTY], 2, 0))

    def test_invalid_entries_are_counted(self) -> None:
        rules, fallback, invalid = sl.rules_from_file(
            {"rules": [sl.rule_to_json(FIREFOX), {"app_class": 3}, "x"], "fallback": -1})
        self.assertEqual((rules, fallback, invalid), ([FIREFOX], None, 2))

    def test_not_a_rule_file(self) -> None:
        for data in ({}, {"layouts": {}}, {"layouts": {"a": {}, "b": {}}}, "rules", 3):
            with self.assertRaises(sl.RuleFileError):
                sl.rules_from_file(data)

    def test_read_and_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rules.json")
            sl.write_rule_file(path, [FIREFOX], None, "T")
            self.assertEqual(sl.read_rule_file(path), ([FIREFOX], None, 0))
            with open(path, "w", encoding="utf-8") as f:
                f.write("{not json")
            with self.assertRaises(sl.RuleFileError):
                sl.read_rule_file(path)


class ImportMergeTests(unittest.TestCase):
    def test_replace_keeps_file_order_and_drops_missing_layers(self) -> None:
        result = rm.import_rules([FIREFOX], [STEAM, KITTY], 3, replace_all=True)
        self.assertEqual(result.rules, [KITTY])
        self.assertEqual((result.added, result.wrong_layer, result.duplicates), (1, 1, 0))

    def test_add_skips_duplicates_and_places_specific_rules_first(self) -> None:
        other_firefox = AppRule("firefox", "Firefox", 2)
        result = rm.import_rules([FIREFOX, STEAM], [other_firefox, KITTY], 4,
                                 replace_all=False)
        self.assertEqual(result.rules, [FIREFOX, KITTY, STEAM])
        self.assertEqual((result.added, result.duplicates), (1, 1))


if __name__ == "__main__":
    unittest.main()
