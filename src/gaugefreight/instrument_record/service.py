from collections import Counter

from .checking import decode_frame, relations
from .contracts import Reading


def check(frames):
    return tuple(decode_frame(frame) for frame in frames)


def evidence(items):
    by_id, conflicts, redundant = relations(items)
    inventory = Counter(row["kind"] for row in by_id.values())
    return {
        "events": by_id,
        "conflicts": conflicts,
        "duplicates": redundant,
        "accepted_by_kind": dict(inventory),
    }


def source_map(items):
    locations = {}
    for item in items:
        reading = item.get("reading")
        if reading is None:
            continue
        locations.setdefault(reading["event"], []).append({
            "start": item["start"],
            "stop": item["stop"],
            "generation": reading["generation"],
            "gauge": reading["gauge"],
        })
    return locations


def redisplay(row):
    return Reading.parse(row).document()


def gauges(items):
    events = evidence(items)
    groups = {}
    for event in events["events"].values():
        group = groups.setdefault(event["gauge"], {"zero": [], "limit": [], "generations": set()})
        group[event["kind"]].append(event["event"])
        group["generations"].add(event["generation"])
    return {
        "gauges": [{
            "gauge": gauge,
            "zero_events": sorted(group["zero"]),
            "limit_events": sorted(group["limit"]),
            "generations": sorted(group["generations"]),
        } for gauge, group in sorted(groups.items())],
        "discarded_ids": events["conflicts"],
        "duplicate_rows": events["duplicates"],
    }


def provenance(items, identity):
    labels = source_map(items)
    spans = labels.get(identity, [])
    current = evidence(items)
    value = current["events"].get(identity)
    return {
        "event": identity,
        "spans": spans,
        "reading": value,
        "conflicted": identity in current["conflicts"],
    }
