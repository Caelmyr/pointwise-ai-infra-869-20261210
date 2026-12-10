import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gaugefreight.diagnostics import demo, fuzz
from gaugefreight.dock_console.service import Console
from gaugefreight.http_api import dispatch
from gaugefreight.wire_frames.service import encode


class TestDockJourney(unittest.TestCase):
    def setUp(self):
        owner = tempfile.TemporaryDirectory()
        self.addCleanup(owner.cleanup)
        self.path = Path(owner.name) / "dock.db"
        self.client = Console(self.path)
        path = Path(__file__).resolve().parents[1] / "fixtures/shift.json"
        self.case = json.loads(path.read_text())
        self.zero, self.limit = self.case["readings"]
        self.zero_bytes = encode(self.zero)
        self.limit_bytes = encode(self.limit)

    def feed(self, body, name="test", width=None):
        step = len(body) if width is None else width
        receipts = []
        for i in range(0, len(body), step):
            receipts.append(self.client.call("push", {
                "stream": name,
                "offset": i,
                "data_hex": body[i:i + step].hex(),
            }))
        return receipts

    def route(self, name, **overrides):
        return {**self.case["install"], "stream": name, **overrides}

    def close(self, stream):
        return self.client.call("close", {"stream": stream})

    def test_raw_preview_at_nonzero_position_has_no_database_side_effect(self):
        message = self.zero_bytes + self.limit_bytes[:-1]
        inputs = {"data_hex": message.hex(), "origin": 400, "complete": True}
        preview = self.client.call("preview-bytes", inputs)
        self.assertEqual(preview["start"], 400)
        self.assertEqual(preview["end"], 400 + len(message))
        self.assertEqual(preview["kinds"], {"valid": 1, "incomplete-line": 1})
        self.assertEqual(preview["frames"][0]["start"], 400)
        self.assertEqual(preview["frames"][1]["start"], 400 + len(self.zero_bytes))
        self.assertEqual(preview["canonical_line_bytes"], len(self.zero_bytes) - 1)
        self.assertEqual(self.client.call("streams", {})["total"], 0)

    def test_restart_at_half_a_multibyte_character_matches_contiguous_push(self):
        message = self.zero_bytes + self.limit_bytes
        self.feed(message, "whole")
        split_at = message.index("端".encode()) + 2
        request = {"stream": "cut", "offset": 0, "data_hex": message[:split_at].hex()}
        first = self.client.call("push", request)
        self.assertEqual(first["added_records"], 1)
        self.assertEqual(first["pending_start"], len(self.zero_bytes))
        second = Console(self.path).call("push", {**request, "offset": split_at, "data_hex": message[split_at:].hex()})
        self.assertEqual(second["added_records"], 1)
        self.assertEqual(second["pending_bytes"], 0)
        self.close("whole")
        self.close("cut")
        direct = self.client.call("frames", {"stream": "whole"})
        resumed = self.client.call("frames", {"stream": "cut"})
        self.assertEqual(resumed["records"], direct["records"])
        self.assertEqual(resumed["sources"], direct["sources"])
        self.assertEqual(resumed["next_byte"], len(message))

    def test_readable_spans_preserve_conflicted_event_provenance(self):
        conflict = encode({**self.zero, "counts": 101})
        self.feed(self.zero_bytes + conflict + self.limit_bytes)
        self.close("test")
        row = self.client.call("event", {"stream": "test", "event": self.zero["event"]})
        locations = row["spans"]
        self.assertEqual(len(locations), 2)
        self.assertEqual(locations[0]["stop"], len(self.zero_bytes))
        self.assertEqual(locations[1]["start"], len(self.zero_bytes))
        self.assertEqual(locations[1]["stop"], len(self.zero_bytes) + len(conflict))
        self.assertIsNone(row["reading"])
        self.assertTrue(row["conflicted"])
        report = self.client.call("gauge-sources", {"stream": "test"})
        self.assertEqual(report["discarded_ids"], [self.zero["event"]])
        self.assertEqual(report["gauges"][0]["zero_events"], [])
        self.assertEqual(report["gauges"][0]["limit_events"], [self.limit["event"]])
        check = self.client.call("cassette", {"stream": "test"})
        self.assertEqual(check["gaps"][self.limit["event"]], "zero-missing")

    def test_damaged_frame_followed_by_valid_canonical_event(self):
        damaged = b"00000000\t{}\n"
        raw = self.zero_bytes + damaged + self.limit_bytes
        chunks = self.feed(raw, width=7)
        self.close("test")
        self.assertEqual(sum(item["added_faults"] for item in chunks), 1)
        retrieved = self.client.call("frames", {"stream": "test"})
        self.assertEqual(retrieved["next_byte"], len(raw))
        self.assertEqual(retrieved["records"][0]["reading"]["event"], self.zero["event"])
        self.assertEqual(retrieved["records"][1]["fault"], "bad-crc")
        self.assertEqual(retrieved["records"][2]["start"], len(self.zero_bytes) + len(damaged))
        self.assertEqual(retrieved["records"][2]["reading"]["event"], self.limit["event"])
        route = self.route("test")
        status, reason = dispatch(self.client, "POST", "/api/install", route)
        self.assertEqual(status, 400)
        self.assertEqual(reason["error"], "only a complete closed cassette can be mounted")
        self.assertEqual(self.client.call("readiness", route)["work"]["state"], "held")

    def test_fault_ticket_requires_actual_ack_and_handoff_preserves_ranges(self):
        bad = b"00000000\t{}\n"
        self.feed(bad + self.zero_bytes + b"unclosed")
        self.close("test")
        handoff = self.client.call("repair-handoff", {"stream": "test"})
        self.assertEqual(handoff["record_count"], 3)
        self.assertEqual(handoff["unresolved"][0]["from_byte"], 0)
        self.assertEqual(handoff["unresolved"][0]["to_byte"], len(bad))
        self.assertEqual(handoff["unresolved"][1]["cause"], "incomplete-line")
        code = handoff["unresolved"][0]["fault"]
        self.client.call("ack-fault", {"fault": code, "operator": "J", "note": "observation recorded"})
        reopened = Console(self.path)
        summary = reopened.call("repair-summary", {})
        self.assertEqual(summary["faults"], 2)
        self.assertEqual(summary["unacknowledged"], 1)
        view = reopened.call("repair-handoff", {"stream": "test"})
        self.assertEqual(view["unresolved"], handoff["unresolved"][1:])
        self.assertTrue(view["closed"])
        self.assertEqual(view["received_end"], len(bad + self.zero_bytes + b"unclosed"))

    def test_empty_source_ranges_and_no_matching_fault(self):
        self.feed(self.zero_bytes)
        summary = self.client.call("extent", {"stream": "test", "start": 10, "stop": 10})
        self.assertEqual(summary["matched"], [])
        whole = self.client.call("extent", {"stream": "test", "start": 0, "stop": len(self.zero_bytes)})
        self.assertEqual(len(whole["matched"]), 1)
        request = {"stream": "test", "offset": len(self.zero_bytes)}
        result = self.client.call("fault-at", request)
        self.assertEqual(result["disposition"], "no-fault")
        self.assertIsNone(result["item"])

    def test_stream_inventory_separates_open_closed_and_pending(self):
        self.feed(self.zero_bytes, "closed")
        self.close("closed")
        self.feed(self.limit_bytes[:5], "open")
        listed = self.client.call("streams", {})
        self.assertEqual(listed["total"], 2)
        self.assertEqual(listed["pending_bytes"], 5)
        self.assertEqual(listed["events"], 1)
        ready = self.client.call("streams", {"closed": True})
        self.assertEqual(ready["pending_bytes"], 0)
        self.assertEqual(ready["bytes_received"], len(self.zero_bytes))
        waiting = self.client.call("streams", {"closed": False})
        self.assertEqual(waiting["pending_bytes"], 5)
        self.assertEqual(waiting["streams"][0]["stream"], "open")
        with self.assertRaisesRegex(ValueError, "closed filter"):
            self.client.call("streams", {"closed": 1})

    def test_two_mounts_can_be_compared_by_retained_installation(self):
        first = demo(self.client, self.case)
        start = encode({**self.zero, "counts": 105, "generation": 8})
        end = encode({**self.limit, "counts": 145, "generation": 8})
        self.feed(start + end, "later")
        self.close("later")
        second = self.client.call("install", self.route("later", shift="night"))
        query = {"bench": second["bench"], "earlier": first["install"]["installation"], "later": second["installation"]}
        compared = self.client.call("compare-mounts", query)
        self.assertEqual(compared["earlier_shift"], "day")
        self.assertEqual(compared["later_shift"], "night")
        self.assertEqual(compared["changes"][0]["earlier"]["generation"], 7)
        self.assertEqual(compared["changes"][0]["later"]["generation"], 8)
        report = self.client.call("compare-cassettes", {"from_stream": self.case["install"]["stream"], "to_stream": "later"})
        self.assertEqual(report["modified"][0]["zero_change"], 5)
        self.assertEqual(report["modified"][0]["high_change"], 5)
        self.assertEqual(self.client.call("shift-mount", first["install"]), first["install"])
        self.assertEqual(self.client.call("max-span", {"stream": "later"})["largest_span"], 40)

    def test_read_batch_preserves_good_positions_despite_held_requests(self):
        demo(self.client, self.case)
        request = {"bench": "dock-A", "measurements": [
            {"gauge": "unknown", "counts": 126},
            {"gauge": "G1", "counts": 141},
            {"gauge": "G1", "counts": 126},
            {"gauge": "G1", "counts": 100},
        ]}
        results = self.client.call("read-gauges", request)
        self.assertEqual(results["held"], 2)
        self.assertEqual([row["index"] for row in results["measurements"]], [0, 1, 2, 3])
        self.assertEqual([row.get("offset_counts") for row in results["measurements"]], [None, None, 26, 0])
        self.assertIn("unavailable", results["measurements"][0]["why"])
        self.assertIn("outside", results["measurements"][1]["why"])
        with self.assertRaisesRegex(ValueError, "one to 200"):
            self.client.call("read-gauges", {**request, "measurements": []})

    def test_parallel_push_cannot_commit_two_conflicting_checkpoints(self):
        def send(content):
            app = Console(self.path)
            return dispatch(app, "POST", "/api/push", {
                "stream": "race",
                "offset": 0,
                "data_hex": content.hex(),
            })

        messages = [self.zero_bytes, self.limit_bytes]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(send, messages))
        self.assertEqual(sorted(code for code, _ in results), [200, 400])
        winner = next(body for code, body in results if code == 200)
        loser = next(body for code, body in results if code == 400)
        self.assertEqual(winner["added_records"], 1)
        self.assertEqual(loser["error"], f"expected source offset {winner['next_byte']}")
        stored = self.client.call("frames", {"stream": "race"})
        self.assertEqual(stored["records"], winner["records"])
        self.assertEqual(len(stored["records"]), 1)

    def test_adjacent_byte_extent_has_no_overlap_with_prior_frame(self):
        self.feed(self.zero_bytes + self.limit_bytes)
        left = len(self.zero_bytes)
        observation = self.client.call("extent", {"stream": "test", "start": left, "stop": left + 1})
        self.assertEqual(len(observation["matched"]), 1)
        self.assertEqual(observation["matched"][0]["reading"]["event"], self.limit["event"])
        self.assertEqual(observation["matched"][0]["start"], left)
        self.assertEqual(observation["matched"][0]["stop"], left + len(self.limit_bytes))
        self.assertEqual(fuzz(24, 21)["violations"], 0)

    def test_out_of_sequence_retry_leaves_pending_bytes_unchanged(self):
        ending = self.zero_bytes[15:]
        self.feed(self.zero_bytes[:15])
        bad = {"stream": "test", "offset": 14, "data_hex": ending.hex()}
        code, issue = dispatch(self.client, "POST", "/api/push", bad)
        self.assertEqual(code, 400)
        self.assertEqual(issue["error"], "expected source offset 15")
        existing = self.client.call("received", bad)
        self.assertEqual(existing["pending_bytes"], 15)
        self.assertEqual(existing["record_count"], 0)
        correct = self.client.call("push", {**bad, "offset": 15})
        self.assertEqual(correct["records"][0]["reading"]["counts"], 100)
        self.assertEqual(correct["pending_bytes"], 0)
        self.assertEqual(correct["next_byte"], len(self.zero_bytes))

    def test_closed_bad_tail_is_visible_in_repair_but_not_as_an_event(self):
        self.feed(self.zero_bytes + self.limit_bytes[:-1])
        self.close("test")
        self.assertEqual(self.client.call("received", {"stream": "test"})["error_count"], 1)
        fault = self.client.call("faults", {"stream": "test"})["faults"][0]
        self.assertEqual(fault["error"], "incomplete-line")
        self.assertEqual(fault["start"], len(self.zero_bytes))
        missing_limit = self.client.call("event", {"stream": "test", "event": self.limit["event"]})
        self.assertEqual(missing_limit["spans"], [])
        self.assertIsNone(missing_limit["reading"])
        self.assertFalse(missing_limit["conflicted"])

    def test_frame_payload_schema_rejection_has_exact_source_interval(self):
        wrong = encode({**self.zero, "counts": "not-counts"})
        good = self.zero_bytes + self.limit_bytes
        result = self.feed(wrong + good)[0]
        self.assertEqual(result["added_records"], 3)
        self.assertEqual(result["added_faults"], 1)
        self.assertEqual(result["records"][0]["start"], 0)
        self.assertEqual(result["records"][0]["stop"], len(wrong))
        self.assertIn("invalid counts", result["records"][0]["fault"])
        self.assertEqual(result["records"][1]["start"], len(wrong))
        self.assertEqual(result["records"][1]["reading"]["event"], self.zero["event"])

    def test_ack_of_transport_error_does_not_make_cassette_installable(self):
        bad = b"broken\n"
        self.feed(self.zero_bytes + bad + self.limit_bytes)
        self.close("test")
        initial = self.client.call("faults", {"stream": "test"})
        self.assertEqual(initial["faults"][0]["start"], len(self.zero_bytes))
        self.client.call("ack-fault", {**initial["faults"][0], "operator": "N", "note": "request resend"})
        reopened = Console(self.path)
        self.assertEqual(reopened.call("faults", {"stream": "test"})["open"], 0)
        self.assertFalse(reopened.call("cassette", {"stream": "test"})["ready"])
        with self.assertRaisesRegex(ValueError, "complete closed cassette"):
            reopened.call("install", self.route("test"))

    def test_identical_records_in_distinct_spans_still_map_to_one_event(self):
        self.feed(self.zero_bytes * 2 + self.limit_bytes)
        self.close("test")
        source = self.client.call("event", {"stream": "test", "event": self.zero["event"]})
        self.assertEqual(len(source["spans"]), 2)
        self.assertEqual(source["reading"]["counts"], 100)
        self.assertEqual(self.client.call("frames", {"stream": "test"})["duplicates"], 1)
        inventory = self.client.call("gauge-sources", {"stream": "test"})
        self.assertEqual(inventory["gauges"][0]["generations"], [7])
        self.assertEqual(inventory["duplicate_rows"], 1)
        self.assertTrue(self.client.call("cassette", {"stream": "test"})["ready"])

    def test_close_cannot_turn_empty_source_into_active_mount(self):
        finished = self.close("paper")
        self.assertTrue(finished["closed"])
        self.assertEqual(finished["next_byte"], 0)
        self.assertEqual(finished["added_records"], 0)
        readiness = self.client.call("readiness", self.route("paper"))
        self.assertEqual(readiness["work"]["state"], "held")
        self.assertEqual(readiness["work"]["gauges"], [])
        self.assertFalse(readiness["shift_occupied"])
        self.assertIsNone(readiness["current_mount"])
        self.assertEqual(self.client.call("max-span", {"stream": "paper"})["largest_span"], None)

    def test_unknown_bench_reads_do_not_alter_available_installations(self):
        normal = demo(self.client, self.case)
        missing = {**self.case["reading"], "bench": "different"}
        code, reply = dispatch(self.client, "POST", "/api/read-gauge", missing)
        self.assertEqual(code, 404)
        self.assertIn("no such installation", reply["error"])
        self.assertEqual(self.client.call("mount", normal["install"]), normal["install"])
        self.assertEqual(self.client.call("history", missing)["mounts"], [])
        self.assertEqual(self.client.call("received", normal["install"]["cassette"])["record_count"], 2)

    def test_repair_preview_validates_explicit_completion_type(self):
        payload = {"data_hex": self.zero_bytes.hex(), "complete": 1}
        with self.assertRaisesRegex(ValueError, "complete must be a boolean"):
            self.client.call("preview-bytes", payload)
        payload["complete"] = False
        payload["origin"] = -1
        with self.assertRaisesRegex(ValueError, "source origin"):
            self.client.call("preview-bytes", payload)
        payload["origin"] = 0
        self.assertEqual(self.client.call("preview-bytes", payload)["kinds"], {"valid": 1})
        self.assertEqual(self.client.call("preview-bytes", payload)["end"], len(self.zero_bytes))
        self.assertEqual(self.client.call("streams", {})["events"], 0)
