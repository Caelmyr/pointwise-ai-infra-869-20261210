from ..instrument_record.contracts import integer
from ..storage import field
from .alignment import assemble, wholly_within


def stage(ledger, stream):
    state, lines = ledger.snapshot(stream)
    return assemble(state, lines)


def inspect(ledger, request):
    cassette = stage(ledger, field(request, "stream"))
    return {**cassette.document(), "ready": cassette.ready}


def convert(bands, request):
    gauge = field(request, "gauge")
    reading = integer(request, "counts", -10**8, 10**8)
    for band in bands:
        if band["gauge"] != gauge:
            continue
        if not wholly_within(band, reading):
            raise ValueError("measurement outside mounted gauge band")
        return {
            "gauge": gauge,
            "offset_counts": reading - band["zero"],
            "reading_counts": reading,
            "generation": band["generation"],
        }
    raise LookupError("gauge unavailable in this installation")


def working_set(cassette):
    return {
        "gauges": [band.gauge for band in cassette.bands],
        "next_offset": cassette.source_bytes,
        "held": sorted(cassette.gaps),
        "state": "ready" if cassette.ready else "held",
    }


def compare(ledger, first, second):
    earlier = stage(ledger, first)
    later = stage(ledger, second)
    left = {band.gauge: band.document() for band in earlier.bands}
    right = {band.gauge: band.document() for band in later.bands}
    updates = []
    for key in sorted(left.keys() & right.keys()):
        old = left[key]
        new = right[key]
        if old == new:
            continue
        updates.append({
            "gauge": key,
            "zero_change": new["zero"] - old["zero"],
            "high_change": new["high"] - old["high"],
            "from_generation": old["generation"],
            "to_generation": new["generation"],
        })
    return {
        "from_stream": first,
        "to_stream": second,
        "added": sorted(right.keys() - left.keys()),
        "removed": sorted(left.keys() - right.keys()),
        "modified": updates,
        "from_held": sorted(earlier.gaps),
        "to_held": sorted(later.gaps),
    }
