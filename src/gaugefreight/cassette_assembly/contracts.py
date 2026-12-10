from dataclasses import dataclass

from ..storage import digest, field


@dataclass(frozen=True)
class Band:
    gauge: str
    zero: int
    high: int
    origin: str
    boundary: str
    generation: int

    def document(self):
        return {
            "gauge": self.gauge,
            "zero": self.zero,
            "high": self.high,
            "origin": self.origin,
            "boundary": self.boundary,
            "generation": self.generation,
        }


@dataclass(frozen=True)
class Cassette:
    stream: str
    bands: tuple[Band, ...]
    gaps: dict
    source_bytes: int
    closed: bool

    def document(self):
        base = {
            "stream": self.stream,
            "bands": [band.document() for band in self.bands],
            "gaps": self.gaps,
            "source_bytes": self.source_bytes,
            "closed": self.closed,
        }
        return {**base, "cassette": digest(base)}

    @property
    def ready(self):
        return self.closed and bool(self.bands) and not self.gaps
