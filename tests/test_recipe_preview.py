"""配方 JSON 校验与预览的测试（不含任何网络或蓝牙行为）。"""

import contextlib
import copy
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("recipe_preview", ROOT / "scripts/recipe_preview.py")
preview_mod = importlib.util.module_from_spec(SPEC)
sys.modules["recipe_preview"] = preview_mod
SPEC.loader.exec_module(preview_mod)


def recipe():
    return json.loads((ROOT / "examples/ethiopia-duwancho.recipe.json").read_text())


class RecipeTests(unittest.TestCase):
    def test_example_keeps_parameters(self):
        payload = recipe()
        self.assertEqual(preview_mod.validate(payload), payload)
        self.assertEqual(preview_mod.preview(payload)["ratio"], 16)
        self.assertEqual([p["pattern"] for p in payload["recipe"]["pours"]], [2, 2, 2, 1])

    def test_out_of_range_values_are_rejected_not_clamped(self):
        cases = [
            ("doseGrams", 19), ("doseGrams", 4), ("doseGrams", "15"), ("doseGrams", True),
            ("doseGrams", float("nan")), ("doseGrams", 15.05), ("cupType", "xpod"),
            ("recipe.grinderSize", 0), ("recipe.grinderSize", 81), ("recipe.grinderSize", 50.1),
            ("recipe.rpm", 95), ("recipe.rpm", "110"), ("recipe.grandWater", 501),
            ("recipe.grandWater", 239), ("recipe.pours", []),
            ("pour.flowRate", 0.5), ("pour.flowRate", 7), ("pour.flowRate", 3.15),
            ("pour.pausing", 60), ("pour.pausing", 300), ("pour.pausing", -1),
            ("pour.temperature", "BP"), ("pour.temperature", "RT"),
            ("pour.temperature", 59), ("pour.temperature", 96),
            ("pour.temperature", 97), ("pour.temperature", 99),
            ("pour.temperature", 92.5), ("pour.volume", True), ("pour.volume", 0),
            ("pour.pattern", 3), ("pour.pattern", True), ("pour.vibAfter", "false"),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                payload = recipe()
                if field.startswith("recipe."):
                    payload["recipe"][field.split(".")[1]] = value
                elif field.startswith("pour."):
                    payload["recipe"]["pours"][0][field.split(".")[1]] = value
                else:
                    payload[field] = value
                before = copy.deepcopy(payload)
                with self.assertRaises(preview_mod.PreviewError):
                    preview_mod.validate(payload)
                self.assertEqual(repr(payload), repr(before))

    def test_missing_extra_and_stored_confirmation_rejected(self):
        for modify in (
            lambda p: p.pop("doseGrams"),
            lambda p: p.update(confirmSafety=True),
            lambda p: p["recipe"].pop("rpm"),
            lambda p: p["recipe"]["pours"][0].update(extra="unknown"),
        ):
            payload = recipe()
            modify(payload)
            with self.assertRaises(preview_mod.PreviewError):
                preview_mod.validate(payload)

    def test_fingerprint_binds_content_not_key_order(self):
        payload = recipe()
        self.assertEqual(preview_mod.digest(payload),
                         preview_mod.digest(dict(reversed(list(payload.items())))))
        changed = copy.deepcopy(payload)
        changed["recipe"]["grinderSize"] = 52
        self.assertNotEqual(preview_mod.digest(payload), preview_mod.digest(changed))

    def test_duplicate_keys_and_oversize_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "recipe.json"
            for raw in ('{"doseGrams": 15, "doseGrams": 18}', " " * (preview_mod.MAX_BYTES + 1)):
                path.write_text(raw)
                with self.assertRaises(preview_mod.PreviewError):
                    preview_mod.load_recipe(path)

    def test_preview_never_touches_network(self):
        with patch("socket.create_connection", side_effect=AssertionError("网络被调用")):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = preview_mod.main(["preview",
                                         str(ROOT / "examples/ethiopia-duwancho.recipe.json")])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out.getvalue())["mode"], "offline_preview")



class BrewerValidationTests(unittest.TestCase):
    """滤杯字段：写错就拒绝，绝不默认回退成 Omni。#11"""

    def setUp(self):
        self.base = recipe()

    def check(self, **changes):
        payload = dict(self.base, **changes)
        return preview_mod.validate(payload)

    def test_old_recipes_without_brewer_are_omni(self):
        self.check()
        self.assertEqual(preview_mod.brewer_of(self.base)["id"], "omni")
        self.assertFalse(preview_mod.brewer_of(self.base)["experimental"])

    def test_valid_brewers(self):
        self.check(brewer={"id": "omni"})
        self.check(cupType="other", brewer={"id": "v60-01"})
        self.check(cupType="other", brewer={"id": "other", "name": "Origami S"})

    def test_rejections(self):
        bad = [
            dict(cupType="other"),                                  # other 却没说是哪个滤杯
            dict(brewer={"id": "v60-01"}),                          # V60 配 Omni 杯型
            dict(cupType="other", brewer={"id": "omni"}),           # Omni 配 other 杯型
            dict(cupType="other", brewer={"id": "other"}),          # 其他滤杯没写名字
            dict(cupType="other", brewer={"id": "other", "name": "  "}),
            dict(cupType="other", brewer={"id": "v60-01", "name": "x"}),
            dict(brewer={"id": "chemex"}),
            dict(cupType="tea"),
        ]
        for changes in bad:
            with self.assertRaises(preview_mod.PreviewError, msg=str(changes)):
                self.check(**changes)

    def test_digest_unchanged_for_old_recipes(self):
        """不写 brewer 的老配方，指纹不变（预览过的配方不会因为升级变成"另一份"）。"""
        self.assertEqual(preview_mod.digest(self.base), preview_mod.digest(recipe()))


class IcedFlashBrewValidationTests(unittest.TestCase):
    """急冷冰手冲可选字段 iceGrams：老配方零影响，带冰配方校验防溢出上限。#23"""

    def _iced_recipe(self, **overrides):
        payload = {
            "cupType": "xdripper",
            "doseGrams": 15,
            "iceGrams": 75,
            "recipe": {
                "grinderSize": 48,
                "rpm": 110,
                "grandWater": 150,
                "pours": [
                    {"volume": 45, "temperature": 95, "flowRate": 3.0, "pattern": 2,
                     "pausing": 18, "vibBefore": False, "vibAfter": True},
                    {"volume": 55, "temperature": 94, "flowRate": 3.5, "pattern": 2,
                     "pausing": 10, "vibBefore": False, "vibAfter": False},
                    {"volume": 50, "temperature": 94, "flowRate": 3.5, "pattern": 1,
                     "pausing": 0, "vibBefore": False, "vibAfter": False},
                ],
            },
        }
        payload.update(overrides)
        return payload

    def test_valid_iced_recipe_reports_hot_and_total_ratios(self):
        payload = self._iced_recipe()
        self.assertEqual(preview_mod.validate(payload), payload)
        info = preview_mod.preview(payload)
        self.assertEqual(info["ratio"], 10.0)
        self.assertEqual(info["ice_grams"], 75)
        self.assertEqual(info["total_ratio"], 15.0)

    def test_hot_recipe_keeps_clean_preview_without_ice_keys(self):
        hot = recipe()
        for t in (95, 98):
            hot["recipe"]["pours"][0]["temperature"] = t
            preview_mod.validate(hot)
        info = preview_mod.preview(recipe())
        self.assertNotIn("ice_grams", info)
        self.assertNotIn("total_ratio", info)

    def test_invalid_ice_grams_or_overflow_rejected(self):
        for bad_ice in (0, 19, 251, True, 75.5, "75"):
            with self.subTest(iceGrams=bad_ice), self.assertRaises(preview_mod.PreviewError):
                preview_mod.validate(self._iced_recipe(iceGrams=bad_ice))
        overflow = self._iced_recipe(iceGrams=120)
        overflow["recipe"]["grandWater"] = 390
        overflow["recipe"]["pours"][0]["volume"] = 285
        with self.assertRaises(preview_mod.PreviewError):
            preview_mod.validate(overflow)


if __name__ == "__main__":
    unittest.main()
