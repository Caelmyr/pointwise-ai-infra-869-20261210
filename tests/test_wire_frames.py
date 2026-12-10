import unittest
import zlib
from gaugefreight.wire_frames.contracts import Cursor, MAX_LINE
from gaugefreight.wire_frames.service import encode, ingest, round_trip, finalize

class TestWireFrames(unittest.TestCase):

    def test_utf8_every_byte(self):
        raw = encode({"event": "零位甲"})
        whole = round_trip([raw])
        parts = round_trip([bytes([value]) for value in raw])
        self.assertEqual(parts, whole)
        self.assertEqual(parts[0]["stop"], len(raw))
        self.assertEqual(parts[0]["body"]["event"], "零位甲")

    def test_checksum_isolation(self):
        bad = b"00000000\t{}\n"
        good = encode({"event": "B"})
        rows = round_trip([bad + good[:3], good[3:]])
        self.assertEqual(rows[0]["fault"], "bad-crc")
        self.assertEqual(rows[1]["start"], len(bad))
        self.assertIsNone(rows[1]["fault"])

    def test_resume_checkpoint(self):
        raw = encode({"event": "量规"})
        first = 10 + len('"event"'.encode())
        cursor, frames = ingest(Cursor(), raw[:first])
        self.assertEqual(frames, [])
        resumed = Cursor.restore(cursor.document())
        end, results = ingest(resumed, raw[first:])
        self.assertEqual(end.next_byte, len(raw))
        self.assertEqual(results[0].body, {"event": "量规"})

    def test_invalid_utf8(self):
        body = b"\xff"
        raw = f"{zlib.crc32(body):08x}".encode() + b"\t" + body + b"\n"
        result = round_trip([raw])
        self.assertEqual(result[0]["fault"], "invalid-utf8")
        self.assertEqual(result[0]["stop"], len(raw))

    def test_bounded_oversize(self):
        huge = b"a" * (MAX_LINE + 80)
        cursor, frames = ingest(Cursor(), huge)
        self.assertEqual(frames, [])
        self.assertEqual(len(cursor.token), 0)
        self.assertTrue(cursor.overlong)
        rows = round_trip([huge, b"\n", encode({"next": True})])
        self.assertEqual(rows[0]["fault"], "line-too-long")
        self.assertEqual(rows[1]["start"], len(huge) + 1)

    def test_incomplete(self):
        cursor, frames = ingest(Cursor(), b"abc")
        self.assertEqual(frames, [])
        self.assertEqual(finalize(cursor).fault, "incomplete-line")
        self.assertEqual(finalize(cursor).stop, 3)
