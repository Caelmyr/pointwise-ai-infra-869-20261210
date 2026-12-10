import json
import tempfile
import unittest
from pathlib import Path

from gaugefreight.dock_console.service import Console
from gaugefreight.replay import repair_shift
from gaugefreight.wire_frames.decoder import encode


def damage(message):
    block = bytearray(message)
    tab = block.index(b"\t")
    block[tab + 1] = (block[tab + 1] + 1) % 256
    return bytes(block)


class KeepOldStrategyTests(unittest.TestCase):
    def setUp(self):
        owner = tempfile.TemporaryDirectory()
        self.addCleanup(owner.cleanup)
        self.path = Path(owner.name) / "dock.db"
        self.app = Console(self.path)
        fixture = json.loads(
            (Path(__file__).resolve().parents[1] / "fixtures/repair-shift.json").read_text())
        self.fx = fixture

    def feed(self, client, stream, raw, width=11, origin=0):
        for start in range(0, len(raw), width):
            client.call("push", {
                "stream": stream, "offset": origin + start,
                "data_hex": raw[start:start + width].hex(),
            })

    def test_replay_keeps_old_cassette_until_new_stream_is_fully_verified(self):
        report = repair_shift(self.app, self.fx)
        # While the new cassette is held, the bench still reads the old ranges.
        held = report["bench_while_held"]
        self.assertEqual(held["mounted_installation"], report["old_installation"])
        self.assertEqual(held["readout_g1"]["offset_counts"], 26)
        self.assertEqual(held["readout_g2"]["offset_counts"], 30)
        self.assertIn("only a complete closed cassette", held["install_attempt"]["error"])
        # Half-character resend: legal retry, same-value retry, conflict, prefix.
        first = report["first_repair"]
        self.assertIn("does not cover an open fault", first["rejected"]["outside_fault"]["error"])
        self.assertIn("conflicts with the stored patch", first["rejected"]["conflict"]["error"])
        self.assertFalse(first["coverage"]["repaired_complete"])
        self.assertEqual(first["coverage"]["missing_ranges"], [[197, 283]])
        # The independent valid frame between the two bad frames stayed checkable.
        self.assertEqual(first["independent_limit_event"]["spans"],
                         [{"gauge": "G1", "generation": 8, "start": 86, "stop": 197}])
        # Once repaired, the new cassette is complete and gets installed normally.
        second = report["second_repair"]
        self.assertTrue(second["cassette_ready"])
        self.assertTrue(second["coverage"]["repaired_complete"])
        self.assertEqual(second["coverage"]["missing_ranges"], [])
        switched = report["after_switch"]
        self.assertEqual(switched["new_readouts"][0]["generation"], 8)
        self.assertEqual(switched["new_readouts"][0]["offset_counts"], 24)
        # Old installation credentials still read their frozen ranges.
        self.assertEqual(switched["old_readout_retained"]["generation"], 7)
        self.assertEqual(switched["old_readout_retained"]["offset_counts"], 26)

    def test_read_head_is_frozen_to_installation_and_independent_of_later_traffic(self):
        report = repair_shift(self.app, self.fx)
        binding = report["frozen_binding"]
        self.assertEqual(binding["default_readout"]["generation"], 9)
        self.assertEqual(binding["pinned_new_readout"]["generation"], 8)
        self.assertEqual(binding["pinned_new_readout"]["offset_counts"], 24)
        self.assertEqual(binding["pinned_old_readout"]["generation"], 7)
        self.assertEqual(binding["pinned_old_readout"]["offset_counts"], 26)
        shifts = [row["shift"] for row in report["after_switch"]["history"]["mounts"]]
        self.assertEqual(shifts, ["day-2", "day-1"])

    def test_repair_survives_process_restart_at_half_character_split(self):
        fx = self.fx
        nc = fx["new_cassette"]
        stream = nc["stream"]
        frames = {item["event"]: encode(item) for item in nc["readings"]}
        g1_zero = next(item for item in nc["readings"] if item["gauge"] == "G1" and item["kind"] == "zero")
        g2_zero = next(item for item in nc["readings"] if item["gauge"] == "G2" and item["kind"] == "zero")
        raw = b"".join(
            damage(frames[item["event"]]) if item["event"] in (g1_zero["event"], g2_zero["event"])
            else frames[item["event"]] for item in nc["readings"])
        cut = raw.index(g1_zero["event"].encode()) + 1
        self.feed(self.app, stream, raw[:cut], origin=0)
        restarted = Console(self.path)  # new process, same on-disk database
        self.feed(restarted, stream, raw[cut:], origin=cut)
        restarted.call("close", {"stream": stream})
        faults = restarted.call("faults", {"stream": stream})["faults"]
        self.assertEqual([row["error"] for row in faults], ["bad-crc", "bad-crc"])
        # Repair through a third process instance.
        worker = Console(self.path)
        g1_start = 0
        good = frames[g1_zero["event"]]
        split = good.index(g1_zero["event"].encode()) + 2
        worker.call("repair-push", {"stream": stream, "offset": g1_start + split,
                                    "data_hex": good[split:].hex()})
        worker.call("repair-push", {"stream": stream, "offset": g1_start,
                                    "data_hex": good[:split].hex()})
        coverage = worker.call("repair-coverage", {"stream": stream})
        self.assertEqual(coverage["missing_ranges"], [[197, 283]])
        g2_start = sum(len(frames[item["event"]]) for item in nc["readings"]
                       if item["event"] in (g1_zero["event"],
                        next(x for x in nc["readings"] if x["gauge"] == "G1" and x["kind"] == "limit")["event"]))
        worker.call("repair-push", {"stream": stream, "offset": g2_start,
                                    "data_hex": frames[g2_zero["event"]].hex()})
        final = worker.call("repair-coverage", {"stream": stream})
        self.assertTrue(final["repaired_complete"])
        self.assertTrue(worker.call("cassette", {"stream": stream})["ready"])

    def test_damaged_tail_extension_is_bounded_and_completes_incomplete_line(self):
        stream = "tail"
        head = encode({"event": "zero", "gauge": "G1", "kind": "zero",
                       "counts": 100, "generation": 7})
        # A truncated frame tail with no newline becomes an incomplete-line fault.
        partial = head[:-4]
        self.feed(self.app, stream, head + partial)
        self.app.call("close", {"stream": stream})
        worker = Console(self.path)
        missing_offset = len(head) + len(partial)  # first byte never received
        receipt = worker.call("repair-push", {
            "stream": stream, "offset": missing_offset,
            "data_hex": head[-4:].hex()})
        self.assertEqual(receipt["recovered"][0]["event"], "zero")
        coverage = worker.call("repair-coverage", {"stream": stream})
        self.assertTrue(coverage["repaired_complete"])


if __name__ == "__main__":
    unittest.main()
