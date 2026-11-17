"""Tests for the HVAC flush release hysteresis in app.py (apply_alert_hysteresis).

It used to be live-simulation only (hold_building_hvac); it now applies in both modes, with the same
870 ppm release level. app.py is never imported; the pieces are lifted out of it with ``ast`` like
test_people_sim does.
"""

import ast
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
_NAMES = {"calc_bpi", "evaluate_alerts", "THRESHOLDS", "ALERT_HOLD_NOTE", "_alert_still_held",
          "apply_alert_hysteresis", "ALERT_RULE_TEXT"}


def _load() -> dict:
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in _NAMES)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in _NAMES for t in n.targets))]
    ns = {"np": np}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "app_extract", "exec"), ns)
    assert _NAMES <= set(ns), _NAMES - set(ns)
    return ns


APP = _load()
RELEASE = APP["THRESHOLDS"]["co2_flush_clear"]


def readings(co2):
    return {"co2": co2, "tvoc": 100.0, "pm25": 10.0, "occupancy": 10, "bpi": APP["calc_bpi"](co2),
            "dust_risk": "Low", "flu_intensity": 3, "sickness_index": 3, "sbs_risk_score": 10.0}


def raw(co2):
    return APP["evaluate_alerts"](readings(co2), 10.0)


def hold(states, was_active, co2):
    return APP["apply_alert_hysteresis"](states, {"hvac_flush"} if was_active else set(), readings(co2))


class TestHvacHysteresis(unittest.TestCase):
    def test_release_level_sits_below_the_activation_level(self):
        self.assertEqual(RELEASE, 870)
        self.assertGreater(APP["calc_bpi"](RELEASE), 85.0)          # 870 ppm is not an alert by itself
        self.assertFalse(raw(RELEASE)["hvac_flush"])
        self.assertTrue(raw(886.0)["hvac_flush"])                   # BPI < 85 starts at about 885.7 ppm
        self.assertIn(str(RELEASE), APP["ALERT_HOLD_NOTE"]["hvac_flush"])
        self.assertEqual(APP["ALERT_RULE_TEXT"]["hvac_flush"], "CO₂ > 900 ppm  ∨  BPI < 85%")

    def test_never_activates_by_itself(self):
        for co2 in (400.0, 700.0, 869.9, 870.0, 880.0, 885.0):
            states = raw(co2)
            self.assertEqual(hold(states, False, co2), states)
            self.assertFalse(hold(states, False, co2)["hvac_flush"])

    def test_holds_while_active_until_below_release(self):
        for co2 in (870.0, 875.0, 885.0):
            states = raw(co2)
            self.assertFalse(states["hvac_flush"])
            held = hold(states, True, co2)
            self.assertTrue(held["hvac_flush"])
            self.assertFalse(states["hvac_flush"], "input must not be mutated")
            self.assertEqual({k: v for k, v in held.items() if k != "hvac_flush"},
                             {k: v for k, v in states.items() if k != "hvac_flush"})
        for co2 in (869.99, 800.0, 600.0):
            self.assertFalse(hold(raw(co2), True, co2)["hvac_flush"])

    def test_active_rule_passes_through(self):
        for was in (False, True):
            states = raw(950.0)
            self.assertTrue(hold(states, was, 950.0)["hvac_flush"])

    def test_edge_count_on_a_noisy_signal(self):
        """A building CO2 wandering around the threshold: far fewer activations with the hold."""
        rng = np.random.default_rng(3)
        x, co2 = 0.0, []
        for e in rng.normal(0, 3.0, 2000):          # slowly drifting, like a floor-wide mean (std about 7 ppm)
            x = 0.9 * x + e
            co2.append(884.0 + x)
        edges_raw = edges_held = 0
        prev_raw = prev_held = False
        for c in co2:
            r = raw(float(c))["hvac_flush"]
            h = hold(raw(float(c)), prev_held, float(c))["hvac_flush"]
            edges_raw += r and not prev_raw
            edges_held += h and not prev_held
            prev_raw, prev_held = r, h
        self.assertGreater(edges_raw, 60)
        self.assertLess(edges_held, edges_raw / 4)


if __name__ == "__main__":
    unittest.main()
