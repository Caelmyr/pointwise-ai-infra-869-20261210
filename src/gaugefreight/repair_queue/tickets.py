import json

from ..storage import canonical, transaction


class RepairTickets:
    def __init__(self, path):
        self.path = path
        with transaction(path, writing=True) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS repair_tickets (
                    fault TEXT PRIMARY KEY,
                    stream TEXT NOT NULL,
                    byte INTEGER NOT NULL,
                    details TEXT NOT NULL,
                    ack TEXT
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS repair_stream_byte ON repair_tickets(stream, byte)")

    def record(self, stream, faults):
        with transaction(self.path, writing=True) as db:
            db.executemany("INSERT OR IGNORE INTO repair_tickets VALUES (?,?,?,?,NULL)",
                           ((fault.key, stream, fault.start, canonical(fault.document())) for fault in faults))

    @staticmethod
    def view(row):
        if row is None:
            raise LookupError("repair ticket not found")
        return {"fault": row["fault"], **json.loads(row["details"]), "ack": None if row["ack"] is None else json.loads(row["ack"])}

    def ack(self, flag):
        value = canonical(flag.document())
        with transaction(self.path, writing=True) as db:
            found = db.execute("SELECT * FROM repair_tickets WHERE fault=?", (flag.fault,)).fetchone()
            view = self.view(found)
            if found["ack"] and found["ack"] != value:
                raise ValueError("fault has already been acknowledged")
            db.execute("UPDATE repair_tickets SET ack=? WHERE fault=?", (value, flag.fault))
            return {**view, "ack": flag.document()}

    def stream(self, stream):
        with transaction(self.path) as db:
            rows = db.execute("SELECT * FROM repair_tickets WHERE stream=? ORDER BY byte", (stream,))
            return [self.view(row) for row in rows]

    def counts(self):
        with transaction(self.path) as db:
            rows = db.execute("""
                SELECT stream, count(*) AS reported,
                       sum(CASE WHEN ack IS NULL THEN 1 ELSE 0 END) AS held,
                       min(byte) AS first_byte, max(byte) AS last_byte
                FROM repair_tickets GROUP BY stream ORDER BY stream
            """)
            return [dict(row) for row in rows]
