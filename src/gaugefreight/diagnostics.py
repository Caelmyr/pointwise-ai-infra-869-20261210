import random

from .profile import measure
from .wire_frames.service import encode, round_trip


def demo(app, fixture):
    stream = fixture["install"]["stream"]
    raw = b"".join(encode(item) for item in fixture["readings"])
    received = app.call("received", {"stream": stream})
    offset = received["next_byte"]
    if not received["closed"]:
        for start in range(offset, len(raw), 13):
            app.call("push", {"stream": stream, "offset": start, "data_hex": raw[start:start+13].hex()})
        app.call("close", {"stream": stream})
    cassette = app.call("cassette", {"stream": stream})
    selected = app.call("install", fixture["install"])
    reading = app.call("read-gauge", fixture["reading"])
    return {"cassette": cassette, "install": selected, "readout": reading}


def payload(size):
    good = lambda index: encode({"event": f"调零-{index}", "gauge": "G1", "kind": "zero", "counts": 101, "generation": 1})
    return b"".join(good(index) if index % 13 else b"bad\n" for index in range(size))


def bench(size, trials):
    return measure(size, trials, payload, lambda raw: round_trip(raw[index:index+103] for index in range(0, len(raw), 103)))


def fuzz(seed, rounds):
    if not 1 <= rounds <= 20_000:
        raise ValueError("invalid number of trials")
    randomizer = random.Random(seed)
    data = payload(12) + b"unfinished"
    expected = round_trip([data])
    errors = 0
    for _ in range(rounds):
        parts = []
        start = 0
        while start < len(data):
            stop = start + randomizer.randrange(1, 79)
            parts.append(data[start:stop])
            start = stop
        errors += round_trip(parts) != expected
    return {"seed": seed, "rounds": rounds, "violations": errors}
