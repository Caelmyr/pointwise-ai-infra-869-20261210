from dataclasses import dataclass

from ..storage import digest, field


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
