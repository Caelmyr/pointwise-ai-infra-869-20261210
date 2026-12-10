from ..http_api import UnknownOperation
from ..wire_frames.service import inspect_upload
from .operations import Dock


class Console:
    def __init__(self, path):
        self.dock = Dock(path)
        self.operations = {
            "push": self.dock.source.push,
            "received": self.dock.source.received,
            "close": self.dock.source.close,
            "frames": self.dock.intake_state,
            "extent": self.dock.extent,
            "cassette": self.dock.cassette,
            "faults": self.dock.repairs.faults,
            "ack-fault": self.dock.repairs.acknowledge,
            "fault-at": self.dock.repairs.mode_at,
            "repair-push": self.dock.repairs.repair_push,
            "repair-coverage": self.dock.repairs.repair_coverage,
            "recoveries": self.dock.repairs.recoveries,
            "install": self.dock.bench.install,
            "mount": self.dock.bench.mount,
            "history": self.dock.bench.history,
            "read-gauge": self.dock.bench.read,
            "readiness": self.dock.readiness,
            "preview-bytes": inspect_upload,
            "streams": self.dock.source.inventory,
            "repair-handoff": self.dock.repairs.handoff,
            "repair-summary": self.dock.repairs.summary,
            "compare-cassettes": self.dock.compare,
            "gauge-sources": self.dock.gauge_sources,
            "event": self.dock.event,
            "max-span": self.dock.max_span,
            "compare-mounts": self.dock.bench.comparison,
            "read-gauges": self.dock.bench.readings,
            "shift-mount": self.dock.bench.on_shift,
        }

    def call(self, action, body):
        if not isinstance(body, dict):
            raise ValueError("expected operation parameters")
        handler = self.operations.get(action)
        if handler is None:
            raise UnknownOperation(action)
        return handler(body)

    def restart(self):
        """Reopen the same database, simulating a process restart."""
        return Console(self.dock.source.journal.path)
