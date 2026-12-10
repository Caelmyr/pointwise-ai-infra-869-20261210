from dataclasses import dataclass

from ..storage import digest, field
from ..wire_frames.service import receive_chunk


# A single repair segment is never larger than the largest legal frame.
MAX_REPAIR_PART = 8192
# Pending splice context (patches that do not yet complete a frame) is bounded.
MAX_PENDING_PATCH_BYTES = 64 * 8192
# A resend may extend an unterminated tail fault by at most one frame length.
MAX_TAIL_EXTENSION = 8192


@dataclass(frozen=True)
class RepairPacket:
    stream: str
    offset: int
    part: bytes

    @classmethod
    def parse(cls, request):
        from ..instrument_record.contracts import integer

        part = receive_chunk(request)
        if len(part) > MAX_REPAIR_PART:
            raise ValueError("repair segment exceeds bounded frame size")
        return cls(field(request, "stream"), integer(request, "offset", 0, 10**12), part)


@dataclass(frozen=True)
class Fault:
    stream: str
    start: int
    stop: int
    error: str

    @property
    def key(self):
        return digest(self.document())

    def document(self):
        return {"stream": self.stream, "start": self.start, "stop": self.stop, "error": self.error}


@dataclass(frozen=True)
class Flag:
    fault: str
    operator: str
    note: str

    @classmethod
    def parse(cls, request):
        note = field(request, "note")
        if len(note) > 500:
            raise ValueError("repair note exceeds 500 characters")
        return cls(field(request, "fault"), field(request, "operator"), note)

    def document(self):
        return {"fault": self.fault, "operator": self.operator, "note": self.note}
