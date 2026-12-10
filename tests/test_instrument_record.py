import unittest
from gaugefreight.instrument_record.contracts import Reading
from gaugefreight.instrument_record.service import check, evidence, source_map
from gaugefreight.wire_frames.contracts import Frame


def raw(**changes):
    return {"event": "zero", "gauge": "probe", "kind": "zero", "counts": 100, "generation": 1, **changes}


def observed(position=0, **changes):
    return check([Frame(position, position + 5, raw(**changes), None)])[0].document()

class TestInstrumentRecord(unittest.TestCase):

    def test_kind_validated(self):
        row = observed(kind="range")
        self.assertIn("unknown gauge reading", row["fault"])
        self.assertIsNone(row["reading"])
        self.assertEqual(row["stop"], 5)

    def test_dependent_identity(self):
        value = Reading.parse(raw(event="max", kind="limit", reference="zero"))
        self.assertEqual(value.reference, "zero")
        with self.assertRaisesRegex(ValueError, "reference itself"):
            Reading.parse(raw(event="max", kind="limit", reference="max"))

    def test_duplicate_exact(self):
        rows = [observed(0), observed(5)]
        view = evidence(rows)
        self.assertEqual(view["duplicates"], 1)
        self.assertEqual(view["accepted_by_kind"], {"zero": 1})
        self.assertEqual([item["start"] for item in source_map(rows)["zero"]], [0, 5])

    def test_contradiction(self):
        rows = [observed(0), observed(5, counts=101), observed(10)]
        view = evidence(rows)
        self.assertEqual(view["conflicts"], ["zero"])
        self.assertEqual(view["events"], {})

    def test_bad_frame_remains_at_byte_span(self):
        faulted = Frame(3, 12, None, "bad-crc")
        result = check([faulted])[0].document()
        self.assertEqual(result, {"start": 3, "stop": 12, "reading": None, "fault": "bad-crc"})

    def test_sample_bounds(self):
        with self.assertRaisesRegex(ValueError, "invalid counts range"):
            Reading.parse(raw(counts=10**9))
        with self.assertRaisesRegex(ValueError, "invalid generation"):
            Reading.parse(raw(generation=True))
