import json

from ..storage import canonical, transaction


class Carriage:
    def __init__(self, path):
        self.path = path
        with transaction(path, writing=True) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS gauge_mounts (
                    sequence INTEGER PRIMARY KEY,
                    installation TEXT NOT NULL UNIQUE,
                    bench TEXT NOT NULL,
                    shift TEXT NOT NULL,
                    data TEXT NOT NULL,
                    UNIQUE(bench, shift)
                )
            """)

    def attach(self, installation):
        body = installation.document()
        with transaction(self.path, writing=True) as db:
            result = db.execute("SELECT installation FROM gauge_mounts WHERE bench=? AND shift=?",
                                (installation.bench, installation.shift)).fetchone()
            if result and result["installation"] != installation.token:
                raise ValueError("bench is already installed for this shift")
            db.execute("INSERT OR IGNORE INTO gauge_mounts(installation,bench,shift,data) VALUES (?,?,?,?)",
                       (installation.token, installation.bench, installation.shift, canonical(body)))
        return body

    @staticmethod
    def decode(row):
        if row is None:
            raise LookupError("bench has no such installation")
        return json.loads(row["data"])

    def find(self, bench, identifier):
        with transaction(self.path) as db:
            if identifier is None:
                row = db.execute("SELECT data FROM gauge_mounts WHERE bench=? ORDER BY sequence DESC LIMIT 1", (bench,)).fetchone()
            else:
                row = db.execute("SELECT data FROM gauge_mounts WHERE bench=? AND installation=?", (bench, identifier)).fetchone()
            return self.decode(row)

    def list(self, bench):
        with transaction(self.path) as db:
            return [self.decode(row) for row in db.execute("SELECT data FROM gauge_mounts WHERE bench=? ORDER BY sequence DESC", (bench,))]

    def on_shift(self, bench, shift):
        with transaction(self.path) as db:
            row = db.execute("SELECT data FROM gauge_mounts WHERE bench=? AND shift=?", (bench, shift)).fetchone()
            return self.decode(row)
