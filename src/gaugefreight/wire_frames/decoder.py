import json
import zlib

from .contracts import MAX_LINE, Cursor, Frame


def encode(document):
    payload = json.dumps(document, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    stamp = f"{zlib.crc32(payload):08x}".encode()
    return stamp + b"\t" + payload + b"\n"


def decode(raw, start, stop):
    if raw.endswith(b"\n"):
        raw = raw[:-1]
    checksum, separator, body = raw.partition(b"\t")
    if not separator or len(checksum) != 8:
        return Frame(start, stop, None, "bad-header")
    expected = f"{zlib.crc32(body):08x}".encode()
    if checksum != expected:
        return Frame(start, stop, None, "bad-crc")
    try:
        value = json.loads(body.decode("utf-8"))
    except UnicodeDecodeError:
        return Frame(start, stop, None, "invalid-utf8")
    except (ValueError, RecursionError):
        return Frame(start, stop, None, "invalid-json")
    if not isinstance(value, dict):
        return Frame(start, stop, None, "invalid-shape")
    return Frame(start, stop, value, None)


def advance(cursor, part):
    start = cursor.start
    next_byte = cursor.next_byte
    token = bytearray(cursor.token)
    dropping = cursor.overlong
    output = []
    for value in part:
        next_byte += 1
        if value == 10:
            frame = Frame(start, next_byte, None, "line-too-long") if dropping else decode(token, start, next_byte)
            output.append(frame)
            token.clear()
            start = next_byte
            dropping = False
        elif not dropping:
            if len(token) == MAX_LINE:
                token.clear()
                dropping = True
            else:
                token.append(value)
    return Cursor(
        start=start,
        next_byte=next_byte,
        token=bytes(token),
        overlong=dropping,
    ), output


def framed_size(document):
    message = encode(document)
    return len(message) - 1
