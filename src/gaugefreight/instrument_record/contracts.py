from dataclasses import dataclass

from ..storage import field


def integer(data, name, lower, upper):
    result = field(data, name, int)
    if not lower <= result <= upper:
        raise ValueError(f"invalid {name} range")
    return result


@dataclass(frozen=True)
class Reading:
    event: str
    gauge: str
    kind: str
    reference: str | None
    counts: int
    generation: int

    @classmethod
    def parse(cls, row):
        name = field(row, "event")
        if len(name) > 100:
            raise ValueError("event label too long")
        gauge = field(row, "gauge")
        kind = field(row, "kind")
        if kind == "zero":
            if row.get("reference") is not None:
                raise ValueError("zero record cannot depend on another event")
            reference = None
        elif kind == "limit":
            reference = field(row, "reference")
            if reference == name:
                raise ValueError("limit cannot reference itself")
        else:
            raise ValueError("unknown gauge reading kind")
        return cls(name, gauge, kind, reference, integer(row, "counts", -10**8, 10**8), integer(row, "generation", 1, 10**6))

    def document(self):
        return {
            "event": self.event,
            "gauge": self.gauge,
            "kind": self.kind,
            "reference": self.reference,
            "counts": self.counts,
            "generation": self.generation,
        }
