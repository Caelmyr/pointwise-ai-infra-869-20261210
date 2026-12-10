"""Byte-level resend reassembly.

The original transport preserves byte coordinates for every frame.  A repair
segment may restart inside a damaged frame (including in the middle of a
multi-byte UTF-8 character), so repairs work on an explicit coordinate map:

* originally received chunk bytes are the baseline and are never rewritten;
* repair patches only take precedence inside an open fault span;
* overlapping identical bytes are accepted as same-value retries;
* overlapping different bytes at a coordinate that is already authoritative
  (adopted frame or a stored patch) are a hard conflict and change nothing.

Only once a whole frame span can be reconstructed and verified as a complete
frame does the affected cart's source interval become recoverable.
"""

import json

from ..storage import canonical, transaction
from ..wire_frames.decoder import decode
from ..instrument_record.checking import decode_frame
from .contracts import MAX_PENDING_PATCH_BYTES, MAX_TAIL_EXTENSION


class Reassembly:
    def __init__(self, path):
        self.path = path
        with transaction(path, writing=True) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS stream_patches(
                    stream TEXT NOT NULL, start INTEGER NOT NULL, data_hex TEXT NOT NULL,
                    PRIMARY KEY(stream, start)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS stream_recoveries(
                    stream TEXT NOT NULL, start INTEGER NOT NULL, stop INTEGER NOT NULL,
                    source TEXT NOT NULL, patched_span TEXT NOT NULL,
                    PRIMARY KEY(stream, start)
                )
            """)

    # -- coordinate helpers -------------------------------------------------

    @staticmethod
    def merge(chunks, patches, lo, hi, fault_spans, corrupt_spans=()):
        """Reconstruct bytes for [lo, hi).

        Returns ``(buffer, patched, known)``.  Outside fault spans the
        originally received chunk bytes are authoritative.  Inside a fault
        span only repair patches are authoritative, except for
        ``incomplete-line`` truncations whose received bytes are still
        trustworthy and merely need their missing suffix.  Coordinates inside
        a corrupt (bad CRC / invalid encoding) span that no patch reaches stay
        unknown so damaged baseline bytes can never pose as frame content.
        """
        size = hi - lo
        buffer = bytearray(size)
        patched = bytearray(size)
        known = bytearray(size)

        def inside(span_set, coord):
            return any(span_start <= coord < span_stop for span_start, span_stop in span_set)

        for origin, part in chunks:
            begin = max(origin, lo)
            end = min(origin + len(part), hi)
            if begin >= end:
                continue
            for coord in range(begin, end):
                if inside(corrupt_spans, coord):
                    continue
                index = coord - lo
                buffer[index] = part[coord - origin]
                known[index] = 1
        for origin, part in patches:
            begin = max(origin, lo)
            end = min(origin + len(part), hi)
            if begin >= end:
                continue
            for coord in range(begin, end):
                if not inside(fault_spans, coord):
                    continue
                index = coord - lo
                buffer[index] = part[coord - origin]
                known[index] = 1
                patched[index] = 1
        return bytes(buffer), bytes(patched), bytes(known)

    @staticmethod
    def first_gap(covered, lo):
        try:
            return lo + covered.index(0)
        except ValueError:
            return None

    # -- repair intake ------------------------------------------------------

    def repair(self, journal, packet):
        stream, offset, part = packet.stream, packet.offset, packet.part
        end = offset + len(part)
        with transaction(self.path, writing=True) as db:
            state = journal.state(db, stream)
            watermark = state.cursor.next_byte
            if not state.closed:
                raise ValueError("repair segments require a closed stream")
            faults = journal.open_faults(db, stream)
            if not faults:
                raise ValueError("no open fault to repair on this stream")
            tail = max((row for row in faults if row["fault"] == "incomplete-line"),
                       key=lambda row: row["start"], default=None)
            if tail is not None and tail["stop"] == offset and end > offset:
                # A suffix resend continues exactly where truncation stopped.
                touched = [tail]
            else:
                touched = [row for row in faults if row["start"] < end and row["stop"] > offset]
            if not touched:
                raise ValueError("repair segment does not cover an open fault")
            limit = watermark
            if tail is not None and offset <= tail["stop"] and end > watermark:
                if end - watermark > MAX_TAIL_EXTENSION:
                    raise ValueError("tail extension exceeds one bounded frame")
                limit = end
            if end > limit:
                raise ValueError("repair segment advances beyond the recovered fault span")
            if offset >= end:
                raise ValueError("repair segment is empty")

            window_lo = min(offset, min(row["start"] for row in touched))
            window_hi = max(end, limit)
            stored = self.patch_segments(db, stream)
            chunks = journal.chunks(db, stream, window_lo, window_hi)
            replacement = next((seg for seg in stored if seg[0] == offset), None)
            if replacement is not None:
                # A same-offset resend may only replace the previously unverified
                # patch with identical bytes (same-value retry) or a strictly
                # longer segment; conflicting or shrinking resends are rejected.
                old_part = replacement[1]
                if len(part) < len(old_part):
                    raise ValueError("resend is shorter than the stored patch segment")
                if part[:len(old_part)] != old_part:
                    raise ValueError("resend conflicts with the stored patch segment")
                stored = [seg for seg in stored if seg[0] != offset]

            # Bounded coordinate maps limited to the window this part can affect.
            chunk_bytes = self.coordinate_map(chunks, window_lo, window_hi)
            patch_bytes = self.coordinate_map(self.within(stored, window_lo, window_hi),
                                              window_lo, window_hi)
            fault_spans = [(row["start"], row["stop"]) for row in faults]

            def inside_fault(coord):
                return any(start <= coord < stop for start, stop in fault_spans)

            for shift, value in enumerate(part):
                coord = offset + shift
                original = chunk_bytes.get(coord)
                if original is not None and original != value and not inside_fault(coord):
                    raise ValueError(f"repair conflicts with adopted byte at {coord}")
                # Only an existing patch that actually covers this coordinate
                # *inside an open fault span* is authoritative there.
                if inside_fault(coord) and patch_bytes.get(coord) not in (None, value):
                    raise ValueError(f"repair conflicts with stored patch at {coord}")

            pending = sum(len(piece) for _, piece in stored) + len(part)
            if pending > MAX_PENDING_PATCH_BYTES:
                raise ValueError("pending repair context exceeds bounded storage")
            if replacement is not None:
                db.execute("DELETE FROM stream_patches WHERE stream=? AND start=?", (stream, offset))
            db.execute("INSERT INTO stream_patches VALUES (?,?,?)", (stream, offset, part.hex()))

            patches = self.patch_segments(db, stream, window_lo, window_hi)
            extent = max(limit, max((origin + len(piece) for origin, piece in patches), default=watermark))
            recovered, remaining = self.recover(
                db, journal, stream, chunks, patches, touched, extent)
            return self.receipt(stream, db, journal, recovered, remaining, watermark)

    @staticmethod
    def coordinate_map(segments, lo, hi):
        values = {}
        for origin, part in segments:
            begin = max(origin, lo)
            end = min(origin + len(part), hi)
            for coord in range(begin, end):
                values[coord] = part[coord - origin]
        return values

    # -- recovery -----------------------------------------------------------

    @staticmethod
    def within(segments, lo, hi):
        return [(origin, part) for origin, part in segments
                if origin < hi and origin + len(part) > lo]

    def recover(self, db, journal, stream, chunks, patches, targets, extent):
        recovered = []
        remaining = []
        all_open = journal.open_faults(db, stream)
        open_starts = {row["start"] for row in all_open}
        all_fault_spans = [(row["start"], row["stop"]) for row in all_open]
        # Truncated lines keep trustworthy baseline bytes; content faults do not.
        corrupt_reasons = ("bad-crc", "bad-header", "invalid-utf8", "invalid-json",
                           "invalid-shape", "line-too-long")
        all_corrupt_spans = [(row["start"], row["stop"]) for row in all_open
                             if row["fault"] in corrupt_reasons or row["fault"].startswith("record:")]
        for fault in targets:
            start, stop, reason = fault["start"], fault["stop"], fault["fault"]
            if start not in open_starts:
                continue
            if reason == "line-too-long":
                # An overlong line can never become a legal bounded frame.
                remaining.append(fault)
                continue
            lo, hi = start, max(stop, extent)
            local_chunks = self.within(chunks, lo, hi)
            local_patches = self.within(patches, lo, hi)
            if reason == "incomplete-line":
                # The resend extends the truncated frame past its recorded stop.
                effective_faults = self.within_pairs(all_fault_spans, lo, hi) + [(start, hi)]
                touched_patch = any(origin < hi and origin + len(part) > start
                                    for origin, part in local_patches)
            else:
                effective_faults = self.within_pairs(all_fault_spans, lo, hi)
                touched_patch = None
            effective_corrupt = self.within_pairs(all_corrupt_spans, lo, hi)
            buffer, patched, known = self.merge(
                local_chunks, local_patches, lo, hi, effective_faults, effective_corrupt)
            if reason != "incomplete-line" and not any(patched[: stop - start]):
                remaining.append(fault)
                continue
            if reason == "incomplete-line" and not touched_patch:
                remaining.append(fault)
                continue
            newline = buffer.find(b"\n", start - lo)
            if newline < 0 or newline >= hi - lo:
                gap = self.first_gap(known, lo)
                remaining.append({**fault, "missing_from": gap if gap is not None else hi})
                continue
            frame_stop = lo + newline + 1
            if not all(known[start - lo:frame_stop - lo]):
                gap = self.first_gap(known[: frame_stop - lo], lo)
                remaining.append({**fault, "missing_from": gap})
                continue
            raw_frame = buffer[start - lo:frame_stop - lo]
            if raw_frame.find(b"\t") != 8:
                # The resend began inside the frame; its CRC header prefix is
                # still missing, so no verifiable frame exists yet.
                remaining.append({**fault, "missing_from": start})
                continue
            frame = decode(raw_frame, start, frame_stop)
            record = decode_frame(frame)
            if record.fault is not None:
                remaining.append({**fault, "recheck": record.fault})
                continue
            journal.replace_record(db, stream, record)
            patched_coords = [lo + index for index, flag in enumerate(patched[: frame_stop - lo]) if flag]
            db.execute("INSERT OR IGNORE INTO stream_recoveries VALUES (?,?,?,?,?)",
                       (stream, start, frame_stop, "repair-patch",
                        canonical([patched_coords[0], patched_coords[-1] + 1]) if patched_coords else "null"))
            self.resolve_ticket(db, stream, start, stop)
            open_starts.discard(start)
            recovered.append({"start": start, "stop": frame_stop, "event": record.reading.event})
        return recovered, remaining

    @staticmethod
    def within_pairs(pairs, lo, hi):
        return [(a, b) for a, b in pairs if a < hi and b > lo]

    @staticmethod
    def resolve_ticket(db, stream, start, stop):
        # Tickets are keyed by their full fault digest; match by stream/byte.
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='repair_tickets'").fetchone()
        if exists is None:
            return
        rows = db.execute("SELECT fault FROM repair_tickets WHERE stream=? AND byte=?", (stream, start)).fetchall()
        for row in rows:
            db.execute("UPDATE repair_tickets SET ack=? WHERE fault=?",
                       (canonical({"status": "recovered", "via": "repair-patch"}), row["fault"]))

    # -- views --------------------------------------------------------------

    def patch_segments(self, db, stream, lo=None, hi=None):
        if lo is None:
            rows = db.execute("SELECT start, data_hex FROM stream_patches WHERE stream=? ORDER BY start",
                              (stream,))
        else:
            rows = db.execute(
                "SELECT start, data_hex FROM stream_patches WHERE stream=? AND start < ? "
                "AND start + length(data_hex)/2 > ? ORDER BY start",
                (stream, hi, lo))
        return [(row["start"], bytes.fromhex(row["data_hex"])) for row in rows]

    def recovery_rows(self, stream):
        with transaction(self.path) as db:
            rows = db.execute("""SELECT start, stop, source, patched_span FROM stream_recoveries
                                 WHERE stream=? ORDER BY start""", (stream,))
            return [dict(row) for row in rows]

    def coverage(self, journal, request):
        from ..storage import field

        stream = field(request, "stream")
        with transaction(self.path) as db:
            state = journal.state(db, stream)
            if state.cursor.next_byte == 0 and not state.closed:
                raise LookupError("unknown stream")
            faults = journal.open_faults(db, stream)
            fault_spans = [(row["start"], row["stop"]) for row in faults]
            corrupt_reasons = ("bad-crc", "bad-header", "invalid-utf8", "invalid-json",
                               "invalid-shape", "line-too-long")
            corrupt_spans = [(row["start"], row["stop"]) for row in faults
                             if row["fault"] in corrupt_reasons or row["fault"].startswith("record:")]
            chunks = journal.chunks(db, stream)
            patches = self.patch_segments(db, stream)
            watermark = state.cursor.next_byte
            lo = 0
            hi = watermark
            if patches:
                hi = max(hi, max(start + len(part) for start, part in patches))
            buffer, patched, known = self.merge(chunks, patches, lo, hi, fault_spans, corrupt_spans)
            missing = [lo + index for index, flag in enumerate(known) if not flag]
            gap_ranges = self.compress(missing)
            recovered_rows = db.execute(
                "SELECT start, stop, patched_span FROM stream_recoveries WHERE stream=? ORDER BY start",
                (stream,)).fetchall()
            recovered = [{"start": row["start"], "stop": row["stop"]} for row in recovered_rows]
            # Patched coordinates stay visible even after the fault is recovered.
            patched_coords = set()
            for origin, part in patches:
                patched_coords.update(range(origin, origin + len(part)))
            for row in recovered_rows:
                span = json.loads(row["patched_span"])
                if span is not None:
                    patched_coords.update(range(span[0], span[1]))
            open_view = []
            for fault in faults:
                span_patched = any(origin <= coord < origin + len(part)
                                   for origin, part in patches
                                   for coord in range(fault["start"], fault["stop"]))
                open_view.append({**fault, "patched": span_patched})
            return {
                "stream": stream,
                "closed": state.closed,
                "received_end": watermark,
                "upstream_available_end": hi,
                "covered_ranges": self.compress([lo + index for index, flag in enumerate(known) if flag]),
                "missing_ranges": gap_ranges,
                "patched_ranges": self.compress(sorted(patched_coords)),
                "patch_segments": [[start, start + len(part)] for start, part in patches],
                "open_faults": open_view,
                "recovered": recovered,
                "repaired_complete": state.closed and not open_view,
            }

    @staticmethod
    def compress(coords):
        ranges = []
        for coord in coords:
            if ranges and coord == ranges[-1][1]:
                ranges[-1][1] = coord + 1
            else:
                ranges.append([coord, coord + 1])
        return ranges

    def receipt(self, stream, db, journal, recovered, remaining, watermark):
        state = journal.state(db, stream)
        return {
            "stream": stream,
            "received_end": watermark,
            "recovered": recovered,
            "open_faults": remaining,
            "closed": state.closed,
        }
