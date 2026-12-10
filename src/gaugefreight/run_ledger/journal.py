import json

from ..instrument_record.service import check
from ..storage import canonical, transaction
from ..wire_frames.contracts import Cursor
from ..wire_frames.service import finalize, ingest
from .contracts import State


class StreamJournal:
    def __init__(self, path):
        self.path = path
        with transaction(path, writing=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS streams(name TEXT PRIMARY KEY, checkpoint TEXT, closed INTEGER)")
            db.execute("""
                CREATE TABLE IF NOT EXISTS stream_events(
                    stream TEXT NOT NULL, start INTEGER NOT NULL, data TEXT NOT NULL,
                    PRIMARY KEY(stream, start), FOREIGN KEY(stream) REFERENCES streams(name)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS stream_chunks(
                    stream TEXT NOT NULL, start INTEGER NOT NULL, data_hex TEXT NOT NULL,
                    PRIMARY KEY(stream, start), FOREIGN KEY(stream) REFERENCES streams(name)
                )
            """)

    @staticmethod
    def state(db, name):
        row = db.execute("SELECT checkpoint, closed FROM streams WHERE name=?", (name,)).fetchone()
        if row is None:
            return State(name, Cursor(), False)
        return State(name, Cursor.restore(json.loads(row["checkpoint"])), bool(row["closed"]))

    @staticmethod
    def save(db, state, frames):
        db.execute("""
            INSERT INTO streams VALUES (?,?,?)
            ON CONFLICT(name) DO UPDATE SET checkpoint=excluded.checkpoint,closed=excluded.closed
        """, (state.stream, canonical(state.cursor.document()), int(state.closed)))
        records = check(frames)
        db.executemany("INSERT INTO stream_events VALUES (?,?,?)",
                       ((state.stream, frame.start, canonical(frame.document())) for frame in records))
        return records

    def append(self, packet):
        with transaction(self.path, writing=True) as db:
            state = self.state(db, packet.stream)
            if state.closed:
                raise ValueError("stream is closed")
            if packet.offset != state.cursor.next_byte:
                raise ValueError(f"expected source offset {state.cursor.next_byte}")
            current, frames = ingest(state.cursor, packet.part)
            state = State(packet.stream, current, False)
            records = self.save(db, state, frames)
            db.execute("INSERT OR IGNORE INTO stream_chunks VALUES (?,?,?)",
                       (packet.stream, packet.offset, packet.part.hex()))
            return state, records

    def close(self, stream):
        with transaction(self.path, writing=True) as db:
            state = self.state(db, stream)
            if state.closed:
                return state, ()
            dangling = finalize(state.cursor)
            end = state.cursor.next_byte
            final = State(stream, Cursor(end, end), True)
            records = self.save(db, final, () if dangling is None else (dangling,))
            return final, records

    def snapshot(self, stream):
        with transaction(self.path) as db:
            state = self.state(db, stream)
            rows = db.execute("SELECT data FROM stream_events WHERE stream=? ORDER BY start", (stream,))
            return state, [json.loads(row["data"]) for row in rows]

    def chunks(self, db, stream, lo=None, hi=None):
        if lo is None:
            rows = db.execute("SELECT start, data_hex FROM stream_chunks WHERE stream=? ORDER BY start",
                              (stream,))
        else:
            rows = db.execute(
                "SELECT start, data_hex FROM stream_chunks WHERE stream=? AND start < ? "
                "AND start + length(data_hex)/2 > ? ORDER BY start",
                (stream, hi, lo))
        return [(row["start"], bytes.fromhex(row["data_hex"])) for row in rows]

    def open_faults(self, db, stream):
        rows = db.execute("SELECT data FROM stream_events WHERE stream=? AND json_extract(data, '$.fault') IS NOT NULL ORDER BY start",
                          (stream,))
        return [json.loads(row["data"]) for row in rows]

    def replace_record(self, db, stream, record):
        db.execute("UPDATE stream_events SET data=? WHERE stream=? AND start=?",
                   (canonical(record.document()), stream, record.start))

    def inventory(self):
        with transaction(self.path) as db:
            rows = db.execute("""
                SELECT name, checkpoint, closed, count(stream_events.start) AS events
                FROM streams LEFT JOIN stream_events ON streams.name=stream_events.stream
                GROUP BY streams.name ORDER BY streams.name
            """)
            values = []
            for row in rows:
                cursor = Cursor.restore(json.loads(row["checkpoint"]))
                state = State(row["name"], cursor, bool(row["closed"]))
                values.append({**state.document(), "events": row["events"]})
            return values
