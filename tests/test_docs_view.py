"""Documentation tab: renders, is reachable by nav and ?view=docs, and shows no broken values."""
import re
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def _new(**state):
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["live_dust_on"] = False  # no network in tests
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def _text(at):
    body = " ".join(e.proto.body for e in at.get("html"))
    body = re.sub(r"<style.*?</style>|<script.*?</script>", "", body, flags=re.S)
    return re.sub(r"<[^>]+>", " ", body)


class DocsView(unittest.TestCase):
    def test_renders_all_sections(self):
        at = _new(nav="docs")
        self.assertEqual(len(at.exception), 0)
        t = _text(at)
        for s in ("Building Overview", "Floor Plan &amp; Zones", "Live simulation", "Layer 1", "Layer 2",
                  "Automation rules", "Glossary", "Theme", "Use case"):
            self.assertIn(s, t)
        self.assertEqual(at.query_params.get("view"), ["docs"])

    def test_no_broken_values(self):
        self.assertIsNone(re.search(r"\b(nan|NaN|None|undefined|inf)\b", _text(_new(nav="docs"))))

    def test_figures_follow_the_engine(self):
        t = _text(_new(nav="docs"))
        at = _new(nav="docs")
        self.assertRegex(t, r"CO₂ above 900 ppm")
        self.assertRegex(t, r"Low below 40")
        self.assertEqual(len(at.exception), 0)

    def test_other_views_unaffected(self):
        for nav in ("overview", "zones"):
            at = _new(nav=nav)
            self.assertEqual(len(at.exception), 0, nav)
            self.assertNotIn("Glossary", _text(at))

    def test_bad_nav_value_falls_back(self):
        at = _new(nav="bogus")
        self.assertEqual(len(at.exception), 0)
        self.assertNotIn("Glossary", _text(at))


if __name__ == "__main__":
    unittest.main()
