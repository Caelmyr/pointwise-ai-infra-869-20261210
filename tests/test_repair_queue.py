import unittest
from gaugefreight.repair_queue.service import Repairs
from gaugefreight.wire_frames.service import encode
from test_instrument_record import raw
from test_run_ledger import StreamCase


BAD = b"00000000\t{}\n"

class TestRepairQueue(StreamCase, unittest.TestCase):

    def test_faults_in_byte_coordinates(self):
        self.feed(BAD + encode(raw()))
        view = Repairs(self.path, self.journal).faults({"stream": "metal"})
        self.assertEqual(view["open"], 1)
        self.assertEqual(view["faults"][0]["start"], 0)
        self.assertEqual(view["faults"][0]["stop"], len(BAD))
        self.assertEqual(view["by_error"], {"bad-crc": 1})

    def test_ack_persists(self):
        self.feed(BAD)
        repairs = Repairs(self.path, self.journal)
        record = repairs.faults({"stream": "metal"})["faults"][0]
        receipt = repairs.acknowledge({**record, "operator": "teal", "note": "await cart"})
        first = Repairs(self.path, self.journal).faults({"stream": "metal"})
        self.assertEqual(first["open"], 0)
        self.assertEqual(first["faults"], [receipt])

    def test_ack_conflict(self):
        self.feed(BAD)
        repairs = Repairs(self.path, self.journal)
        item = repairs.faults({"stream": "metal"})["faults"][0]
        repairs.acknowledge({**item, "operator": "A", "note": "initial"})
        with self.assertRaisesRegex(ValueError, "already been acknowledged"):
            repairs.acknowledge({**item, "operator": "A", "note": "different"})

    def test_byte_boundary_is_half_open(self):
        self.feed(BAD + BAD)
        repairs = Repairs(self.path, self.journal)
        found = repairs.mode_at({"stream": "metal", "offset": len(BAD)})
        self.assertEqual(found["item"]["start"], len(BAD))
        missing = repairs.mode_at({"stream": "metal", "offset": 2 * len(BAD)})
        self.assertEqual(missing["disposition"], "no-fault")

    def test_first_update_after_restart(self):
        self.feed(BAD)
        repair = Repairs(self.path, self.journal)
        first = repair.update("metal")
        second = repair.update("metal")
        self.assertEqual(first, second)
        self.assertEqual(len(second), 1)

    def test_empty_stream(self):
        report = Repairs(self.path, self.journal).faults({"stream": "absent"})
        self.assertEqual(report, {"stream": "absent", "faults": [], "open": 0, "by_error": {}})
