"""End-to-end replay for a damaged cassette handover.

Strategy chosen for the bench: **keep the old cassette mounted**.  The bench
has a single usable mount per shift, so the old cassette keeps serving both of
its frozen ranges while the new generation cassette is repaired.  Only once
the new stream contains only verifiable complete frames is it installed
through the existing flow, and read heads then bind to that frozen snapshot.
"""

from .wire_frames.decoder import encode


def _feed(client, stream, raw, width=13, origin=0):
    receipts = []
    for start in range(0, len(raw), width):
        receipts.append(client.call("push", {
            "stream": stream,
            "offset": origin + start,
            "data_hex": raw[start:start + width].hex(),
        }))
    return receipts


def _frame_map(readings):
    return {item["event"]: encode(item) for item in readings}


def _damage(raw):
    """Flip a payload byte so the CRC fails while every byte coordinate stays."""
    damaged = bytearray(raw)
    tab = damaged.index(b"\t")
    damaged[tab + 1] = (damaged[tab + 1] + 1) % 256
    return bytes(damaged)


def repair_shift(app, fixture):
    bench = fixture["bench"]
    old_stream = fixture["old_cassette"]["stream"]
    new_stream = fixture["new_cassette"]["stream"]
    old_shift = fixture["old_cassette"]["shift"]
    new_shift = fixture["new_cassette"]["shift"]
    old = _frame_map(fixture["old_cassette"]["readings"])
    new = _frame_map(fixture["new_cassette"]["readings"])
    g1_zero = next(item for item in fixture["new_cassette"]["readings"]
                   if item["gauge"] == "G1" and item["kind"] == "zero")
    g2_zero = next(item for item in fixture["new_cassette"]["readings"]
                   if item["gauge"] == "G2" and item["kind"] == "zero")
    report = {"bench": bench, "strategy": "keep-old cassette until repair completes"}

    # Stage 1: old generation cassette arrives intact and gets mounted.
    old_raw = b"".join(old[item["event"]] for item in fixture["old_cassette"]["readings"])
    _feed(app, old_stream, old_raw)
    app.call("close", {"stream": old_stream})
    old_install = app.call("install", {"bench": bench, "shift": old_shift, "stream": old_stream})
    report["old_installation"] = old_install["installation"]
    report["old_mount"] = app.call("mount", {"bench": bench})
    report["old_readouts"] = [
        app.call("read-gauge", {"bench": bench, "gauge": "G1", "counts": 126}),
        app.call("read-gauge", {"bench": bench, "gauge": "G2", "counts": 230}),
    ]

    # Stage 2: new generation cassette; both zero frames are damaged in transit.
    ordered = fixture["new_cassette"]["readings"]
    damaged_g1 = _damage(new[g1_zero["event"]])
    damaged_g2 = _damage(new[g2_zero["event"]])
    pieces = []
    for item in ordered:
        if item["event"] == g1_zero["event"]:
            pieces.append(damaged_g1)
        elif item["event"] == g2_zero["event"]:
            pieces.append(damaged_g2)
        else:
            pieces.append(new[item["event"]])
    new_raw = b"".join(pieces)
    # Split inside a multi-byte UTF-8 character of the G1 zero frame.
    cut = new_raw.index(g1_zero["event"].encode()) + 1
    _feed(app, new_stream, new_raw[:cut], width=11)
    # Simulate a process restart: a brand new console opens the same database.
    restarted = app.restart()
    _feed(restarted, new_stream, new_raw[cut:], width=11, origin=cut)
    restarted.call("close", {"stream": new_stream})
    app = restarted
    before = app.call("faults", {"stream": new_stream})
    report["new_cassette_before_repair"] = {
        "ready": app.call("cassette", {"stream": new_stream})["ready"],
        "faults": before["faults"],
        "bands": app.call("cassette", {"stream": new_stream})["bands"],
    }
    report["bench_while_held"] = {
        "mounted_installation": app.call("mount", {"bench": bench})["installation"],
        "readout_g1": app.call("read-gauge", {"bench": bench, "gauge": "G1", "counts": 126}),
        "readout_g2": app.call("read-gauge", {"bench": bench, "gauge": "G2", "counts": 230}),
        "install_attempt": _capture(lambda: app.call(
            "install", {"bench": bench, "shift": new_shift, "stream": new_stream})),
    }

    # Stage 3: resends begin at a half-character split point inside the bad frame.
    good_g1 = new[g1_zero["event"]]
    g1_start = sum(len(new[item["event"]]) for item in ordered
                   if ordered.index(item) < ordered.index(g1_zero))
    g2_start = sum(len(new[item["event"]]) for item in ordered
                   if ordered.index(item) < ordered.index(g2_zero))
    split = good_g1.index(g1_zero["event"].encode()) + 2  # second byte boundary of a 3-byte char
    # A suffix resend starting inside the half-character split point is stored
    # as bounded splice context; the frame stays unverifiable until its prefix
    # arrives.  A conflicting value at a coordinate it owns is then refused.
    suffix = app.call("repair-push", {
        "stream": new_stream, "offset": g1_start + split,
        "data_hex": good_g1[split:].hex(),
    })
    rejected = {
        "outside_fault": _capture(lambda: app.call("repair-push", {
            "stream": new_stream, "offset": g1_start + len(good_g1) + 4,
            "data_hex": b"7a7a0a".hex()})),
        "conflict": _capture(lambda: app.call("repair-push", {
            "stream": new_stream, "offset": g1_start + split,
            "data_hex": (b"\x01" + good_g1[split + 1:]).hex()})),
    }
    receipts = [suffix]
    # Same-value retry of an already stored suffix: idempotent, no new span.
    receipts.append(app.call("repair-push", {
        "stream": new_stream, "offset": g1_start + split,
        "data_hex": good_g1[split:].hex(),
    }))
    # Missing-prefix delivery: completes the first verifiable frame.
    receipts.append(app.call("repair-push", {
        "stream": new_stream, "offset": g1_start,
        "data_hex": good_g1[:split].hex(),
    }))
    coverage_mid = app.call("repair-coverage", {"stream": new_stream})
    report["first_repair"] = {
        "receipts": receipts,
        "rejected": rejected,
        "coverage": {
            "patched_ranges": coverage_mid["patched_ranges"],
            "missing_ranges": coverage_mid["missing_ranges"],
            "upstream_available_end": coverage_mid["upstream_available_end"],
            "repaired_complete": coverage_mid["repaired_complete"],
        },
    }
    # Independent legal frame after the bad segment was always checkable.
    g1_limit = next(item for item in ordered if item["gauge"] == "G1" and item["kind"] == "limit")
    report["first_repair"]["independent_limit_event"] = app.call(
        "event", {"stream": new_stream, "event": g1_limit["event"]})

    # Stage 4: full resend of the second zero frame completes the cassette.
    good_g2 = new[g2_zero["event"]]
    final_receipt = app.call("repair-push", {
        "stream": new_stream, "offset": g2_start,
        "data_hex": good_g2.hex(),
    })
    coverage = app.call("repair-coverage", {"stream": new_stream})
    cassette = app.call("cassette", {"stream": new_stream})
    report["second_repair"] = {
        "receipt": final_receipt,
        "coverage": {
            "covered_ranges": coverage["covered_ranges"],
            "missing_ranges": coverage["missing_ranges"],
            "patched_ranges": coverage["patched_ranges"],
            "repaired_complete": coverage["repaired_complete"],
            "recovered": coverage["recovered"],
        },
        "cassette_ready": cassette["ready"],
        "gaps": cassette["gaps"],
    }

    # Stage 5: only now does the bench switch, via the ordinary install flow.
    new_install = app.call("install", {"bench": bench, "shift": new_shift, "stream": new_stream})
    report["new_installation"] = new_install["installation"]
    report["after_switch"] = {
        "current_mount": app.call("mount", {"bench": bench})["installation"],
        "new_readouts": [
            app.call("read-gauge", {"bench": bench, "gauge": "G1", "counts": 126}),
            app.call("read-gauge", {"bench": bench, "gauge": "G2", "counts": 230}),
        ],
        "old_credentials": app.call(
            "mount", {"bench": bench, "installation": old_install["installation"]}),
        "old_readout_retained": app.call("read-gauge", {
            "bench": bench, "installation": old_install["installation"],
            "gauge": "G1", "counts": 126}),
        "history": app.call("history", {"bench": bench}),
    }

    # Stage 6: later upstream traffic cannot alter a frozen installation.
    later_stream = fixture["later_cassette"]["stream"]
    later_raw = b"".join(encode(item) for item in fixture["later_cassette"]["readings"])
    _feed(app, later_stream, later_raw)
    app.call("close", {"stream": later_stream})
    later_install = app.call(
        "install", {"bench": bench, "shift": fixture["later_cassette"]["shift"], "stream": later_stream})
    report["frozen_binding"] = {
        "latest_installation": later_install["installation"],
        "default_readout": app.call("read-gauge", {"bench": bench, "gauge": "G1", "counts": 126}),
        "pinned_new_readout": app.call("read-gauge", {
            "bench": bench, "installation": new_install["installation"],
            "gauge": "G1", "counts": 126}),
        "pinned_old_readout": app.call("read-gauge", {
            "bench": bench, "installation": old_install["installation"],
            "gauge": "G1", "counts": 126}),
    }
    return report


def _capture(action):
    try:
        return {"ok": action()}
    except (ValueError, LookupError) as error:
        return {"error": str(error)}
