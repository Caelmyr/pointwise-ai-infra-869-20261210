import unittest
from gaugefreight.cassette_assembly.alignment import assemble
from gaugefreight.cassette_assembly.service import convert, working_set
from gaugefreight.run_ledger.contracts import State
from gaugefreight.wire_frames.contracts import Cursor
from test_instrument_record import observed


def collected(*rows):
    return assemble(State("x", Cursor(30, 30), True), list(rows))


def limit(**updates):
    return observed(10, **{"event":"boundary", "kind":"limit", "reference":"zero", "counts":140, **updates})

class TestCassetteAssembly(unittest.TestCase):

    def test_aligned(self):
        ready = collected(observed(), limit())
        self.assertTrue(ready.ready)
        self.assertEqual(working_set(ready)["gauges"], ["probe"])
        self.assertEqual(convert(ready.document()["bands"], {"gauge": "probe", "counts": 126})["offset_counts"], 26)

    def test_missing_reference(self):
        view = collected(limit())
        self.assertEqual(view.gaps, {"boundary": "zero-missing"})
        self.assertFalse(view.ready)
        self.assertEqual(view.bands, ())

    def test_wrong_gauge(self):
        view = collected(observed(gauge="narrow"), limit())
        self.assertEqual(view.gaps, {"boundary": "wrong-reference"})
        self.assertFalse(view.ready)

    def test_collapsed(self):
        view = collected(observed(), limit(counts=80))
        self.assertEqual(view.gaps, {"boundary": "collapsed-band"})
        self.assertFalse(view.ready)

    def test_conflicted_band(self):
        view = collected(observed(), limit(), limit(event="other"))
        self.assertEqual(view.gaps, {"probe": "multiple-boundaries"})
        self.assertEqual(view.bands, ())

    def test_checks_raw_measurement_limit(self):
        value = collected(observed(), limit())
        with self.assertRaisesRegex(ValueError, "outside mounted"):
            convert(value.document()["bands"], {"gauge": "probe", "counts": 141})
        with self.assertRaisesRegex(LookupError, "unavailable"):
            convert(value.document()["bands"], {"gauge": "other", "counts": 110})
