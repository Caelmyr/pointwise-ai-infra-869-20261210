from dataclasses import dataclass

from ..instrument_record.contracts import integer
from ..storage import field
from ..wire_frames.contracts import Cursor
from ..wire_frames.service import receive_chunk


@dataclass(frozen=True)
class Packet:
    stream: str
    offset: int
    part: bytes

    @classmethod
    def parse(cls, request):
        return cls(field(request, "stream"), integer(request, "offset", 0, 10**12), receive_chunk(request))


@dataclass(frozen=True)
class State:
    stream: str
    cursor: Cursor
    closed: bool

    def document(self):
        return {
            "stream": self.stream,
            "next_byte": self.cursor.next_byte,
            "pending_start": self.cursor.start,
            "pending_bytes": self.cursor.next_byte - self.cursor.start,
            "closed": self.closed,
        }
