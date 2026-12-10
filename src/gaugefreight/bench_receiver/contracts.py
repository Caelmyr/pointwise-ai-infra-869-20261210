from dataclasses import dataclass

from ..storage import digest, field


@dataclass(frozen=True)
class Installation:
    bench: str
    shift: str
    cassette: dict

    @classmethod
    def issue(cls, request, cassette):
        if not cassette.ready:
            raise ValueError("only a complete closed cassette can be mounted")
        return cls(field(request, "bench"), field(request, "shift"), cassette.document())

    @property
    def token(self):
        return digest(self.body())

    def body(self):
        return {
            "bench": self.bench,
            "shift": self.shift,
            "cassette": self.cassette,
        }

    def document(self):
        return {**self.body(), "installation": self.token}
