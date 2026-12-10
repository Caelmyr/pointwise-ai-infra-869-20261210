from ..storage import field
from .contracts import Cursor, Frame
from .decoder import advance, encode, framed_size


def ingest(cursor, raw):
    return advance(cursor, raw)


def receive_chunk(request):
    value = field(request, "data_hex")
    if len(value) > 200000 or len(value) % 2 or any(char not in "0123456789abcdefABCDEF" for char in value):
        raise ValueError("invalid hexadecimal chunk")
    return bytes.fromhex(value)


def finalize(cursor):
    if cursor.next_byte == cursor.start:
        return None
    fault = "line-too-long" if cursor.overlong else "incomplete-line"
    return Frame(cursor.start, cursor.next_byte, None, fault)


def round_trip(parts):
    cursor = Cursor()
    frames = []
    for part in parts:
        cursor, results = ingest(cursor, part)
        frames.extend(results)
    dangling = finalize(cursor)
    if dangling is not None:
        frames.append(dangling)
    return [frame.document() for frame in frames]


def inspect_upload(data):
    body = receive_chunk(data)
    first = data.get("origin", 0)
    if type(first) is not int or not 0 <= first <= 10**12:
        raise ValueError("invalid source origin")
    close = data.get("complete", False)
    if type(close) is not bool:
        raise ValueError("complete must be a boolean")
    cursor, frames = ingest(Cursor(first, first), body)
    if close:
        dangling = finalize(cursor)
        if dangling is not None:
            frames.append(dangling)
    counts = {}
    for item in frames:
        key = item.fault or "valid"
        counts[key] = counts.get(key, 0) + 1
    return {
        "start": first,
        "end": cursor.next_byte,
        "complete_records": len(frames),
        "pending_start": cursor.start,
        "pending_bytes": cursor.next_byte - cursor.start,
        "kinds": counts,
        "frames": [frame.document() for frame in frames],
        "canonical_line_bytes": sum(framed_size(frame.body) for frame in frames if frame.body is not None),
    }
