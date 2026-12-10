import unittest

from gaugefreight.repair_queue.contracts import MAX_REPAIR_PART
from gaugefreight.repair_queue.reassembly import Reassembly
from gaugefreight.run_ledger.service import Ledger
from gaugefreight.wire_frames.service import encode
from test_instrument_record import raw


def good(event="zero", **changes):
    return encode(raw(event=event, **changes))


def damaged(message):
    block = bytearray(message)
    tab = block.index(b"\t")
    block[tab + 1] = (block[tab + 1] + 1) % 256
    return bytes(block)


class ReassemblyCase(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path

        self.owner = tempfile.TemporaryDirectory()
        self.addCleanup(self.owner.cleanup)
        self.path = Path(self.owner.name) / "repair.db"
        self.ledger = Ledger(self.path)
        self.repair = Reassembly(self.path)

    def push(self, stream, message):
        self.ledger.push({"stream": stream, "offset": 0, "data_hex": message.hex()})
        self.ledger.close({"stream": stream})

    def send(self, stream, offset, part):
        return self.repair.repair(
            self.ledger.journal,
            type("P", (), {"stream": stream, "offset": offset, "part": part})(),
        )

    def test_requires_closed_stream_with_open_fault(self):
        self.ledger.push({"stream": "s", "offset": 0, "data_hex": good().hex()})
        with self.assertRaisesRegex(ValueError, "closed stream"):
            self.send("s", 0, good())
        self.ledger.close({"stream": "s"})
        with self.assertRaisesRegex(ValueError, "no open fault"):
            self.send("s", 0, good())

    def test_full_resend_recovers_bad_crc_frame_and_keeps_byte_interval(self):
        message = good()
        self.push("s", damaged(message))
        receipt = self.send("s", 0, message)
        self.assertEqual(receipt["recovered"], [{"start": 0, "stop": len(message), "event": "zero"}])
        self.assertEqual(receipt["open_faults"], [])
        _, rows = self.ledger.snapshot("s")
        self.assertIsNone(rows[0]["fault"])
        self.assertEqual((rows[0]["start"], rows[0]["stop"]), (0, len(message)))

    def test_missing_prefix_holds_frame_until_whole_span_is_known(self):
        message = good()
        self.push("s", damaged(message))
        cut = message.index(b'"event"') + 3
        first = self.send("s", cut, message[cut:])
        self.assertEqual(first["recovered"], [])
        self.assertEqual(first["open_faults"][0]["missing_from"], 0)
        second = self.send("s", 0, message[:cut])
        self.assertEqual(second["recovered"][0]["event"], "zero")

    def test_resend_starting_inside_multibyte_character(self):
        message = good(event="零位")
        self.push("s", damaged(message))
        cut = message.index("零".encode()) + 2  # midpoint of a 3-byte UTF-8 sequence
        self.send("s", cut, message[cut:])
        coverage = self.repair.coverage(self.ledger.journal, {"stream": "s"})
        self.assertFalse(coverage["repaired_complete"])
        self.send("s", 0, message[:cut])
        coverage = self.repair.coverage(self.ledger.journal, {"stream": "s"})
        self.assertTrue(coverage["repaired_complete"])
        _, rows = self.ledger.snapshot("s")
        self.assertEqual(rows[0]["reading"]["event"], "零位")

    def test_same_value_retry_is_idempotent(self):
        message = good()
        self.push("s", damaged(message))
        cut = 12
        self.send("s", cut, message[cut:])
        again = self.send("s", cut, message[cut:])
        self.assertEqual(again["recovered"], [])
        coverage = self.repair.coverage(self.ledger.journal, {"stream": "s"})
        self.assertEqual(coverage["patch_segments"], [[cut, len(message)]])

    def test_conflicting_same_offset_resend_is_rejected(self):
        message = good()
        self.push("s", damaged(message))
        cut = 12
        self.send("s", cut, message[cut:])
        with self.assertRaisesRegex(ValueError, "conflicts with the stored patch"):
            self.send("s", cut, b"\x01" + message[cut + 1:])

    def test_segment_outside_open_fault_is_refused(self):
        message = good()
        self.push("s", damaged(message) + good(event="other"))
        with self.assertRaisesRegex(ValueError, "does not cover an open fault"):
            self.send("s", len(message) + 5, b"zz")

    def test_segment_must_not_advance_unrelated_watermark(self):
        message = good()
        self.push("s", damaged(message))
        with self.assertRaisesRegex(ValueError, "beyond the recovered fault span"):
            self.send("s", 0, message + b"extra-bytes")

    def test_bounded_segment_and_pending_context(self):
        from gaugefreight.repair_queue.contracts import RepairPacket

        with self.assertRaisesRegex(ValueError, "bounded frame size"):
            RepairPacket.parse({"stream": "s", "offset": 0, "data_hex": "00" * (MAX_REPAIR_PART + 1)})

    def test_pending_splice_context_is_bounded(self):
        from gaugefreight.repair_queue import reassembly as module

        frame = good()
        # Shrink the cap for this test so a handful of unresolved suffix
        # patches is enough to prove the bounded-store rejection.
        original = module.MAX_PENDING_PATCH_BYTES
        module.MAX_PENDING_PATCH_BYTES = 3 * (len(frame) - 4)
        self.addCleanup(setattr, module, "MAX_PENDING_PATCH_BYTES", original)
        count = 5
        stream = "many"
        raw = b"".join(damaged(frame) for _ in range(count))
        for start in range(0, len(raw), 17):
            self.ledger.push({"stream": stream, "offset": start,
                              "data_hex": raw[start:start + 17].hex()})
        self.ledger.close({"stream": stream})
        with self.assertRaisesRegex(ValueError, "pending repair context exceeds bounded storage"):
            for index in range(count):
                self.send(stream, index * len(frame) + 4, frame[4:])

    def test_repair_ticket_marked_recovered_and_handoff_drops_it(self):
        from gaugefreight.repair_queue.service import Repairs

        message = good()
        self.push("s", damaged(message))
        repairs = Repairs(self.path, self.ledger)
        self.assertEqual(repairs.faults({"stream": "s"})["open"], 1)
        self.send("s", 0, message)
        handoff = repairs.handoff({"stream": "s"})
        self.assertEqual(handoff["unresolved"], [])

    def test_independent_valid_frame_after_bad_segment_still_checkable(self):
        first = good(event="zero")
        second = good(event="high")
        self.push("s", damaged(first) + second)
        _, rows = self.ledger.snapshot("s")
        self.assertEqual(rows[1]["reading"]["event"], "high")
        self.assertEqual(rows[1]["start"], len(first))
        self.send("s", 0, first)
        _, rows = self.ledger.snapshot("s")
        self.assertEqual([row["reading"]["event"] for row in rows], ["zero", "high"])

    def test_unknown_stream_coverage_lookup_fails(self):
        with self.assertRaises(LookupError):
            self.repair.coverage(self.ledger.journal, {"stream": "ghost"})


if __name__ == "__main__":
    unittest.main()
