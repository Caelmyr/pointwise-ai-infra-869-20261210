import unittest

from gaugefreight.cassette_assembly.alignment import assemble
from gaugefreight.run_ledger.contracts import State
from gaugefreight.wire_frames.contracts import Cursor
from gaugefreight.instrument_record.service import check
from gaugefreight.wire_frames.contracts import Frame
from test_instrument_record import raw


def record(position, **changes):
    return check([Frame(position, position + 5, raw(**changes), None)])[0].document()


class GenerationBoundaryTests(unittest.TestCase):
    def cassette(self, *rows):
        return assemble(State("x", Cursor(30, 30), True), list(rows))

    def test_old_generation_zero_cannot_certify_new_boundary(self):
        zero = record(0, generation=7)
        limit = record(5, event="high", kind="limit", reference="zero",
                       counts=140, generation=8)
        view = self.cassette(zero, limit)
        self.assertEqual(view.gaps["high"], "generation-mismatch")
        self.assertFalse(view.ready)
        self.assertEqual(view.bands, ())

    def test_same_generation_zero_and_boundary_link(self):
        zero = record(0, generation=8)
        limit = record(5, event="high", kind="limit", reference="zero",
                       counts=140, generation=8)
        view = self.cassette(zero, limit)
        self.assertEqual(view.gaps, {})
        self.assertTrue(view.ready)
        self.assertEqual(view.bands[0].generation, 8)

    def test_two_generations_coexist_without_cross_references(self):
        old_zero = record(0, event="z7", gauge="G1", generation=7)
        old_limit = record(5, event="h7", gauge="G1", kind="limit", reference="z7",
                           counts=140, generation=7)
        new_zero = record(10, event="z8", gauge="G2", generation=8)
        new_limit = record(15, event="h8", gauge="G2", kind="limit", reference="z8",
                           counts=142, generation=8)
        view = self.cassette(old_zero, old_limit, new_zero, new_limit)
        self.assertTrue(view.ready)
        self.assertEqual([band.generation for band in view.bands], [7, 8])


if __name__ == "__main__":
    unittest.main()
