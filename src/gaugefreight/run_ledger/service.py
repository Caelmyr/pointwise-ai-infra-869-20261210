from ..storage import field
from .contracts import Packet
from .journal import StreamJournal


class Ledger:
    def __init__(self, path):
        self.journal = StreamJournal(path)

    def push(self, request):
        state, records = self.journal.append(Packet.parse(request))
        return self.report(state, records)

    def close(self, request):
        state, records = self.journal.close(field(request, "stream"))
        return self.report(state, records)

    def snapshot(self, stream):
        return self.journal.snapshot(stream)

    def received(self, request):
        name = field(request, "stream")
        state, rows = self.snapshot(name)
        return {
            **state.document(),
            "record_count": len(rows),
            "error_count": sum(row["fault"] is not None for row in rows),
        }

    @staticmethod
    def report(state, records):
        return {
            **state.document(),
            "records": [item.document() for item in records],
            "added_records": len(records),
            "added_faults": sum(item.fault is not None for item in records),
        }

    def inventory(self, request):
        filter_closed = request.get("closed")
        if filter_closed is not None and type(filter_closed) is not bool:
            raise ValueError("closed filter must be boolean")
        streams = self.journal.inventory()
        selected = [row for row in streams if filter_closed is None or row["closed"] == filter_closed]
        return {
            "streams": selected,
            "total": len(selected),
            "bytes_received": sum(row["next_byte"] for row in selected),
            "pending_bytes": sum(row["pending_bytes"] for row in selected),
            "events": sum(row["events"] for row in selected),
        }
