from dataclasses import dataclass

from .contracts import Reading


@dataclass(frozen=True)
class Record:
    start: int
    stop: int
    reading: Reading | None
    fault: str | None

    def document(self):
        return {
            "start": self.start,
            "stop": self.stop,
            "reading": None if self.reading is None else self.reading.document(),
            "fault": self.fault,
        }


def decode_frame(frame):
    if frame.fault:
        return Record(frame.start, frame.stop, None, frame.fault)
    try:
        reading = Reading.parse(frame.body)
    except ValueError as error:
        return Record(frame.start, frame.stop, None, f"record:{error}")
    return Record(frame.start, frame.stop, reading, None)


def relations(items):
    inventory = {}
    conflicts = set()
    redundant = 0
    for item in items:
        reading = item.get("reading")
        if reading is None:
            continue
        key = reading["event"]
        old = inventory.get(key)
        if old is None:
            inventory[key] = reading
        elif old == reading:
            redundant += 1
        else:
            conflicts.add(key)
    for key in conflicts:
        del inventory[key]
    return inventory, sorted(conflicts), redundant
