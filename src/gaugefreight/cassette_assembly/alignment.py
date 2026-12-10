from ..instrument_record.service import evidence
from .contracts import Band, Cassette


def link(events, event):
    origin = events.get(event["reference"])
    if origin is None:
        return None, "zero-missing"
    if origin["kind"] != "zero" or origin["gauge"] != event["gauge"]:
        return None, "wrong-reference"
    if origin["generation"] != event["generation"]:
        # A zero from an older installation generation can never certify
        # a boundary belonging to the new generation cassette.
        return None, "generation-mismatch"
    if origin["counts"] >= event["counts"]:
        return None, "collapsed-band"
    return Band(
        gauge=event["gauge"],
        zero=origin["counts"],
        high=event["counts"],
        origin=origin["event"],
        boundary=event["event"],
        generation=event["generation"],
    ), None


def assemble(state, rows):
    inventory = evidence(rows)
    events = inventory["events"]
    errors = {conflict: "event-conflict" for conflict in inventory["conflicts"]}
    bands = {}
    ambiguous = set()
    for name, event in sorted(events.items()):
        if event["kind"] != "limit":
            continue
        band, failure = link(events, event)
        if failure:
            errors[name] = failure
            continue
        if band.gauge in bands:
            ambiguous.add(band.gauge)
        else:
            bands[band.gauge] = band
    for gauge in ambiguous:
        errors[gauge] = "multiple-boundaries"
        del bands[gauge]
    for row in rows:
        if row["fault"]:
            errors[f"byte:{row['start']}"] = row["fault"]
    return Cassette(state.stream, tuple(band for _, band in sorted(bands.items())), errors, state.cursor.next_byte, state.closed)


def wholly_within(band, counts):
    return band["zero"] <= counts <= band["high"]
