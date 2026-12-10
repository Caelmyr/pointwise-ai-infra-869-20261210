from dataclasses import dataclass

from ..instrument_record.contracts import integer
from ..storage import field


@dataclass(frozen=True)
class ByteWindow:
    stream: str
    start: int
    stop: int

    @classmethod
    def parse(cls, request):
        start = integer(request, "start", 0, 10**12)
        stop = integer(request, "stop", start, 10**12)
        return cls(field(request, "stream"), start, stop)

    def overlaps(self, record):
        return self.start < self.stop and record["start"] < self.stop and record["stop"] > self.start


@dataclass(frozen=True)
class DockShift:
    stream: str
    bench: str
    shift: str

    @classmethod
    def parse(cls, request):
        return cls(field(request, "stream"), field(request, "bench"), field(request, "shift"))

    def document(self):
        return {"stream": self.stream, "bench": self.bench, "shift": self.shift}
