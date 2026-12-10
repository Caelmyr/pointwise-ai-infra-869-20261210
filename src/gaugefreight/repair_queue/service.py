from collections import Counter

from ..instrument_record.contracts import integer
from ..storage import field
from .contracts import Fault, Flag, RepairPacket
from .reassembly import Reassembly
from .tickets import RepairTickets


class Repairs:
    def __init__(self, path, ledger):
        self.ledger = ledger
        self.tickets = RepairTickets(path)
        self.reassembly = Reassembly(path)

    def update(self, stream):
        _, rows = self.ledger.snapshot(stream)
        faults = [Fault(stream, row["start"], row["stop"], row["fault"]) for row in rows if row["fault"]]
        self.tickets.record(stream, faults)
        return self.tickets.stream(stream)

    def faults(self, request):
        stream = field(request, "stream")
        report = self.update(stream)
        return {
            "stream": stream,
            "faults": report,
            "open": sum(item["ack"] is None for item in report),
            "by_error": dict(Counter(item["error"] for item in report)),
        }

    def acknowledge(self, request):
        return self.tickets.ack(Flag.parse(request))

    def repair_push(self, request):
        return self.reassembly.repair(self.ledger.journal, RepairPacket.parse(request))

    def repair_coverage(self, request):
        return self.reassembly.coverage(self.ledger.journal, request)

    def recoveries(self, request):
        stream = field(request, "stream")
        return {"stream": stream, "recoveries": self.reassembly.recovery_rows(stream)}

    def mode_at(self, request):
        stream = field(request, "stream")
        offset = integer(request, "offset", 0, 10**12)
        for fault in self.update(stream):
            if fault["start"] <= offset < fault["stop"]:
                return {"stream": stream, "offset": offset, "disposition": "fault", "item": fault}
        return {
            "stream": stream,
            "offset": offset,
            "disposition": "no-fault",
            "item": None,
        }

    def handoff(self, request):
        stream = field(request, "stream")
        state, records = self.ledger.snapshot(stream)
        known = self.update(stream)
        unresolved = []
        for item in known:
            if item["ack"] is not None:
                continue
            unresolved.append({
                "fault": item["fault"],
                "from_byte": item["start"],
                "to_byte": item["stop"],
                "byte_count": item["stop"] - item["start"],
                "cause": item["error"],
            })
        return {
            "stream": stream,
            "closed": state.closed,
            "received_end": state.cursor.next_byte,
            "record_count": len(records),
            "unresolved": unresolved,
        }

    def summary(self, request):
        if request:
            raise ValueError("repair-summary takes an empty request")
        streams = self.tickets.counts()
        return {
            "streams": streams,
            "faults": sum(row["reported"] for row in streams),
            "unacknowledged": sum(row["held"] for row in streams),
        }
