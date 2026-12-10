import tempfile
import unittest
from pathlib import Path
from gaugefreight.run_ledger.service import Ledger
from gaugefreight.wire_frames.service import encode
from test_instrument_record import raw


class StreamCase:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "store"
        self.journal = Ledger(self.path)

    def feed(self, source, offset=0, stream="metal"):
        return self.journal.push({"stream": stream, "offset": offset, "data_hex": source.hex()})

class TestRunLedger(StreamCase, unittest.TestCase):

    def test_offset_continuity(self):
        before = encode(raw())
        self.feed(before)
        with self.assertRaisesRegex(ValueError, "expected source offset"):
            self.feed(before, 0)
        self.assertEqual(self.journal.received({"stream": "metal"})["next_byte"], len(before))

    def test_incomplete_across_restart(self):
        item = encode(raw(event="端子"))
        cut = item.index("端".encode()) + 1
        result = self.feed(item[:cut])
        self.assertEqual(result["pending_bytes"], cut)
        self.journal = Ledger(self.path)
        finished = self.feed(item[cut:], cut)
        self.assertEqual(finished["records"][0]["reading"]["event"], "端子")
        self.assertEqual(finished["pending_bytes"], 0)

    def test_close_tail_persists(self):
        self.feed(b"abc")
        closed = self.journal.close({"stream": "metal"})
        self.assertEqual(closed["records"][0]["fault"], "incomplete-line")
        self.assertEqual(self.journal.close({"stream": "metal"})["records"], [])
        self.assertEqual(Ledger(self.path).received({"stream": "metal"})["error_count"], 1)

    def test_stream_isolation(self):
        self.feed(encode(raw()))
        self.feed(b"xyz", stream="other")
        first = self.journal.received({"stream": "metal"})
        second = self.journal.received({"stream": "other"})
        self.assertEqual(first["record_count"], 1)
        self.assertEqual(second["record_count"], 0)
        self.assertEqual(second["pending_bytes"], 3)

    def test_closed_append(self):
        self.feed(encode(raw()))
        self.journal.close({"stream": "metal"})
        with self.assertRaisesRegex(ValueError, "stream is closed"):
            self.feed(encode(raw(event="other")), len(encode(raw())))

    def test_invalid_hex_cannot_advance(self):
        with self.assertRaisesRegex(ValueError, "hexadecimal"):
            self.journal.push({"stream": "metal", "offset": 0, "data_hex": "xx"})
        self.assertEqual(self.journal.received({"stream": "metal"})["next_byte"], 0)
