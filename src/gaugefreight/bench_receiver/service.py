from ..cassette_assembly.service import convert, stage
from ..storage import field
from .contracts import Installation
from .mounts import Carriage


class Gauges:
    def __init__(self, path, ledger):
        self.carriage = Carriage(path)
        self.ledger = ledger

    def install(self, request):
        source = stage(self.ledger, field(request, "stream"))
        installation = Installation.issue(request, source)
        return self.carriage.attach(installation)

    def mount(self, request):
        bench = field(request, "bench")
        key = field(request, "installation") if "installation" in request else None
        return self.carriage.find(bench, key)

    def read(self, request):
        installed = self.mount(request)
        observed = convert(installed["cassette"]["bands"], request)
        return {
            **observed,
            "installation": installed["installation"],
            "bench": installed["bench"],
        }

    def history(self, request):
        bench = field(request, "bench")
        versions = self.carriage.list(bench)
        return {"bench": bench, "mounts": [{"installation": row["installation"], "shift": row["shift"],
                    "gauges": [band["gauge"] for band in row["cassette"]["bands"]]} for row in versions]}

    def comparison(self, request):
        bench = field(request, "bench")
        earlier = field(request, "earlier")
        later = field(request, "later")
        first = self.carriage.find(bench, earlier)
        second = self.carriage.find(bench, later)
        old = {item["gauge"]: item for item in first["cassette"]["bands"]}
        current = {item["gauge"]: item for item in second["cassette"]["bands"]}
        changes = []
        for gauge in sorted(old.keys() | current.keys()):
            before = old.get(gauge)
            after = current.get(gauge)
            if before == after:
                continue
            changes.append({"gauge": gauge, "earlier": before, "later": after})
        return {
            "bench": bench,
            "earlier_shift": first["shift"],
            "later_shift": second["shift"],
            "changes": changes,
        }

    def readings(self, request):
        installed = self.mount(request)
        jobs = field(request, "measurements", list)
        if not 1 <= len(jobs) <= 200:
            raise ValueError("one to 200 gauge measurements required")
        results = []
        for index, item in enumerate(jobs):
            if not isinstance(item, dict):
                raise ValueError("each gauge measurement is an object")
            try:
                observed = convert(installed["cassette"]["bands"], item)
            except (ValueError, LookupError) as error:
                results.append({"index": index, "why": str(error), "status": "held"})
            else:
                results.append({"index": index, "status": "read", **observed})
        return {
            "bench": installed["bench"],
            "installation": installed["installation"],
            "measurements": results,
            "held": sum(item["status"] == "held" for item in results),
        }

    def on_shift(self, request):
        return self.carriage.on_shift(field(request, "bench"), field(request, "shift"))
