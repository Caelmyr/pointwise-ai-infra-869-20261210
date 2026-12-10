from dataclasses import dataclass


MAX_LINE = 8192


@dataclass(frozen=True)
class Frame:
    start: int
    stop: int
    body: dict | None
    fault: str | None

    def document(self):
        return {
            "start": self.start,
            "stop": self.stop,
            "body": self.body,
            "fault": self.fault,
        }


@dataclass(frozen=True)
class Cursor:
    start: int = 0
    next_byte: int = 0
    token: bytes = b""
    overlong: bool = False

    def document(self):
        return {
            "start": self.start,
            "next_byte": self.next_byte,
            "token": self.token.hex(),
            "overlong": self.overlong,
        }

    @classmethod
    def restore(cls, payload):
        token = bytes.fromhex(payload["token"])
        start = payload["start"]
        end = payload["next_byte"]
        overlong = payload["overlong"]
        if not 0 <= start <= end or len(token) > MAX_LINE:
            raise ValueError("malformed parser checkpoint")
        if not overlong and len(token) != end - start:
            raise ValueError("parser checkpoint byte mismatch")
        return cls(start, end, token, overlong)
