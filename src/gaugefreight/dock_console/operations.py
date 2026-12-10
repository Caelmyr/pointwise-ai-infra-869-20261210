from ..bench_receiver.service import Gauges
from ..cassette_assembly.service import inspect, stage, working_set
from ..instrument_record.service import evidence, source_map
from ..repair_queue.service import Repairs
from ..run_ledger.service import Ledger
from ..storage import field
from .contracts import ByteWindow, DockShift


class Dock:
    def __init__(self, path):
        self.source = Ledger(path)
        self.repairs = Repairs(path, self.source)
        self.bench = Gauges(path, self.source)

    def intake_state(self, request):
        stream = field(request, "stream")
        state, records = self.source.snapshot(stream)
        accepted = evidence(records)
        return {
            **state.document(),
            "records": records,
            "conflicts": accepted["conflicts"],
            "duplicates": accepted["duplicates"],
            "sources": source_map(records),
        }

    def cassette(self, request):
        return inspect(self.source, request)

    def extent(self, request):
        search = ByteWindow.parse(request)
        state, rows = self.source.snapshot(search.stream)
        return {
            "stream": search.stream,
            "start": search.start,
            "stop": search.stop,
            "received_to": state.cursor.next_byte,
            "matched": [row for row in rows if search.overlaps(row)],
        }

    def readiness(self, request):
        order = DockShift.parse(request)
        cassette = stage(self.source, order.stream)
        previous = self.bench.history(order.document())["mounts"]
        occupied = next((row for row in previous if row["shift"] == order.shift), None)
        return {
            **order.document(),
            "work": working_set(cassette),
            "current_mount": previous[0] if previous else None,
            "shift_occupied": occupied is not None,
        }

    def compare(self, request):
        from ..cassette_assembly.service import compare

        first = field(request, "from_stream")
        second = field(request, "to_stream")
        return compare(self.source, first, second)

    def gauge_sources(self, request):
        from ..instrument_record.service import gauges

        stream = field(request, "stream")
        _, records = self.source.snapshot(stream)
        return {"stream": stream, **gauges(records)}

    def event(self, request):
        from ..instrument_record.service import provenance

        stream = field(request, "stream")
        label = field(request, "event")
        _, records = self.source.snapshot(stream)
        return {"stream": stream, **provenance(records, label)}

    def max_span(self, request):
        stream = field(request, "stream")
        active = stage(self.source, stream)
        window = []
        for band in active.bands:
            window.append({
                "gauge": band.gauge,
                "span": band.high - band.zero,
                "origin": band.origin,
            })
        return {
            "stream": stream,
            "window": window,
            "largest_span": max((item["span"] for item in window), default=None),
            "errors": sorted(active.gaps),
        }
