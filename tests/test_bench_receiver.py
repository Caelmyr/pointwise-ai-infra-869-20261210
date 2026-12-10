import unittest
from gaugefreight.bench_receiver.service import Gauges
from gaugefreight.wire_frames.service import encode
from test_instrument_record import raw
from test_run_ledger import StreamCase


REQ = {"bench": "target", "shift": "day", "stream": "metal"}


class MountedCase(StreamCase):
    def setUp(self):
        super().setUp()
        self.gauge = Gauges(self.path, self.journal)

    def load_pair(self, stream="metal", reading=100, close=True):
        payload = encode(raw(counts=reading)) + encode(raw(event="high", kind="limit", reference="zero", counts=150))
        self.feed(payload, stream=stream)
        if close:
            self.journal.close({"stream": stream})

class TestBenchReceiver(MountedCase, unittest.TestCase):

    def test_installation_and_read(self):
        self.load_pair()
        first = self.gauge.install(REQ)
        actual = self.gauge.read({**REQ, "gauge": "probe", "counts": 126})
        self.assertEqual(actual["offset_counts"], 26)
        self.assertEqual(actual["installation"], first["installation"])

    def test_replay(self):
        self.load_pair()
        initial = self.gauge.install(REQ)
        self.assertEqual(self.gauge.install(REQ), initial)
        self.assertEqual(len(self.gauge.history(REQ)["mounts"]), 1)

    def test_incomplete(self):
        self.load_pair(close=False)
        with self.assertRaisesRegex(ValueError, "complete closed"):
            self.gauge.install(REQ)
        self.assertEqual(self.gauge.history(REQ)["mounts"], [])

    def test_shift_locked(self):
        self.load_pair()
        self.gauge.install(REQ)
        self.load_pair("next", 110)
        with self.assertRaisesRegex(ValueError, "already installed"):
            self.gauge.install({**REQ, "stream": "next"})

    def test_history_bound(self):
        self.load_pair()
        first = self.gauge.install(REQ)
        self.load_pair("new", 110)
        self.gauge.install({**REQ, "stream": "new", "shift": "night"})
        query = {**REQ, "gauge": "probe", "counts": 126}
        reopened = Gauges(self.path, self.journal)
        self.assertEqual(reopened.read(query)["offset_counts"], 16)
        self.assertEqual(reopened.read({**query, "installation": first["installation"]})["offset_counts"], 26)

    def test_wrong_bench(self):
        self.load_pair()
        first = self.gauge.install(REQ)
        with self.assertRaisesRegex(LookupError, "no such installation"):
            self.gauge.mount({**first, "bench": "other"})
