"""Tests for the coordinate parser and the per-zone SBS occupancy scaling."""

import ast
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from live_feed import LiveFeedError, parse_coordinates  # noqa: E402

_NAMES = {"ZONES", "ZONE_TYPE_BOUNDS", "SBS_WEIGHTS", "_DUST_RISK_SCORE", "calc_sbs_risk_score",
          "_sbs_factor_contributions", "sbs_risk_band", "compute_zone_metrics", "calc_bpi",
          "THRESHOLDS", "SBS_BAND_RANGES"}


def _app():
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in _NAMES)
            or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in _NAMES for t in n.targets))]
    ns = {"np": np}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "app_extract", "exec"), ns)
    return ns


class ParseCoordinates(unittest.TestCase):
    OK = {
        "25.2048, 55.2708": (25.2048, 55.2708), "25.2 55.3": (25.2, 55.3), "(25.2, 55.3)": (25.2, 55.3),
        "-25.2, -55.3": (-25.2, -55.3), "S25.2 W55.3": (-25.2, -55.3), "25.2S 55.3W": (-25.2, -55.3),
        "25.2 N 55.3 E": (25.2, 55.3), "N25.2 E55.3": (25.2, 55.3), "55.3E 25.2N": (25.2, 55.3),
        "25.2 E 55.3 N": (55.3, 25.2), "12 N 5 W": (12.0, -5.0), "25.2048°N 55.2708°E": (25.2048, 55.2708),
        "lat 25.2 lon 55.3": (25.2, 55.3), "lon 55.3 lat 25.2": (25.2, 55.3),
        "lat: 25.2, lng: 55.3": (25.2, 55.3), "Latitude 25.2 Longitude 55.3": (25.2, 55.3),
    }

    def test_valid_inputs(self):
        for text, want in self.OK.items():
            with self.subTest(text=text):
                got = parse_coordinates(text)
                self.assertAlmostEqual(got[0], want[0], 6)
                self.assertAlmostEqual(got[1], want[1], 6)

    def test_dms(self):
        lat, lon = parse_coordinates("25°12'17.3\"N 55°16'15.0\"E")
        self.assertAlmostEqual(lat, 25.2048, 3)
        self.assertAlmostEqual(lon, 55.2708, 3)

    def test_rejects(self):
        for text in ["", "abc", "lat 25.2", "99 10", "N25.2 N55.3", "lat 25.2 lat 55.3", "1 2 3"]:
            with self.subTest(text=text), self.assertRaises(LiveFeedError):
                parse_coordinates(text)


class ZoneSbsScaling(unittest.TestCase):
    def setUp(self):
        self.app = _app()

    def _metrics(self, occ_of, sim_caps=None):
        zr = {z["id"]: {"co2": 800, "tvoc": 200, "pm25": 20, "occupancy": occ_of(z)} for z in self.app["ZONES"]}
        return self.app["compute_zone_metrics"](zr, "Low", 3, 3, sim_caps)

    def test_full_room_scores_higher_than_empty_by_the_occupancy_weight(self):
        bounds = self.app["ZONE_TYPE_BOUNDS"]
        empty = self._metrics(lambda z: 0)
        full = self._metrics(lambda z: bounds[z["type"]]["occupancy"][1])
        for z in self.app["ZONES"]:
            self.assertAlmostEqual(full[z["id"]]["score"] - empty[z["id"]]["score"],
                                   100 * self.app["SBS_WEIGHTS"]["occupancy"], 6)

    def test_simulation_capacity_is_the_divisor_while_on(self):
        caps = {z["id"]: 2 if z["type"] == "office" else 3 for z in self.app["ZONES"]}
        full = self._metrics(lambda z: caps[z["id"]], caps)
        empty = self._metrics(lambda z: 0, caps)
        for z in self.app["ZONES"]:
            self.assertAlmostEqual(full[z["id"]]["score"] - empty[z["id"]]["score"], 15.0, 6)

    def test_over_capacity_is_clamped(self):
        a = self._metrics(lambda z: 10_000)
        b = self._metrics(lambda z: self.app["ZONE_TYPE_BOUNDS"][z["type"]]["occupancy"][1])
        self.assertEqual({k: v["score"] for k, v in a.items()}, {k: v["score"] for k, v in b.items()})


if __name__ == "__main__":
    unittest.main()
