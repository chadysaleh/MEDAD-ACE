"""The view radio ("nav") recovers from any corrupted session value.

AppTest cannot put a wrong value into an on-screen widget from outside (its own widget-state reader
fails first), so the value is written from inside the run, just before the app script executes.
"""

import os
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")
WRAP = '''
import streamlit as st
BAD = st.session_state.get("_inject", "__none__")
if BAD != "__none__":
    st.session_state["nav"] = BAD
    st.session_state["_inject"] = "__none__"
__file__ = %r
exec(compile(open(__file__, encoding="utf-8").read(), __file__, "exec"), globals())
''' % APP

BAD_VALUES = ["garbage", "", 7, None, 3.5, ["zones"], {"a": 1}, True, "ZONES", "zones ", "overview\n", "Overview"]


class NavGuard(unittest.TestCase):
    def test_every_corrupted_value_falls_back_to_overview(self):
        for bad in BAD_VALUES:
            with self.subTest(bad=bad):
                at = AppTest.from_string(WRAP, default_timeout=60).run()
                at.radio(key="nav").set_value("zones").run()
                self.assertEqual(at.radio(key="nav").value, "zones")
                at.session_state["_inject"] = bad
                at.run()
                self.assertEqual([e.value for e in at.exception], [])
                self.assertEqual(at.radio(key="nav").value, "overview")   # never None: a tab is selected
                at.radio(key="nav").set_value("zones").run()              # and the app keeps working
                self.assertEqual(at.radio(key="nav").value, "zones")
                self.assertEqual([e.value for e in at.exception], [])

    def test_bogus_view_in_the_url_opens_overview(self):
        at = AppTest.from_file(APP, default_timeout=60)
        at.query_params["view"] = "nonsense"
        at.run()
        self.assertEqual([e.value for e in at.exception], [])
        self.assertEqual(at.radio(key="nav").value, "overview")


if __name__ == "__main__":
    unittest.main()
