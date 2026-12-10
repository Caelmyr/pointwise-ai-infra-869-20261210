import json
import tempfile
import unittest
from pathlib import Path
from gaugefreight.diagnostics import demo
from gaugefreight.dock_console.service import Console
from gaugefreight.http_api import dispatch


class DockCase:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "journal"
        self.app = Console(self.path)
        self.fixture = json.loads((Path(__file__).resolve().parents[1] / "fixtures/shift.json").read_text())

class TestDockConsole(DockCase, unittest.TestCase):

    def test_demo(self):
        run = demo(self.app, self.fixture)
        self.assertEqual(run["readout"]["offset_counts"], 26)
        self.assertTrue(run["cassette"]["ready"])
        self.assertEqual(run["cassette"]["bands"][0]["origin"], "零位甲")

    def test_restart(self):
        run = demo(self.app, self.fixture)
        current = Console(self.path).call("mount", self.fixture["install"])
        self.assertEqual(current, run["install"])

    def test_readiness(self):
        run = demo(self.app, self.fixture)
        current = self.app.call("readiness", self.fixture["install"])
        self.assertTrue(current["shift_occupied"])
        self.assertEqual(current["work"]["gauges"], ["G1"])
        self.assertEqual(current["current_mount"]["installation"], run["install"]["installation"])

    def test_byte_extent(self):
        demo(self.app, self.fixture)
        name = self.fixture["install"]["stream"]
        result = self.app.call("extent", {"stream": name, "start": 0, "stop": 1})
        self.assertEqual(result["matched"][0]["reading"]["event"], "零位甲")
        self.assertEqual(len(result["matched"]), 1)

    def test_fragment_view(self):
        demo(self.app, self.fixture)
        observations = self.app.call("frames", self.fixture["install"])
        self.assertEqual(set(observations["sources"]), {"零位甲", "端子乙"})
        self.assertEqual(observations["sources"]["零位甲"][0]["start"], 0)
        self.assertTrue(observations["closed"])

    def test_missing_route(self):
        status, listing = dispatch(self.app, "GET", "/routes")
        self.assertEqual(status, 200)
        self.assertIn("POST /api/read-gauge", listing["operations"])
        self.assertEqual(dispatch(self.app, "POST", "/api/other", {})[0], 404)
