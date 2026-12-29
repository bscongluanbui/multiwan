"""One SQLite connection per worker; never hold a write lock during agent I/O."""
from app.db.store import write
from app.schemas.control import Command, Endpoint, Event, Inventory, Job, Wan


class WanService:
    def __init__(self, db):
        self.db = db

    def inventory(self):
        groups = {}
        for row in self.db.execute("SELECT * FROM proxy_endpoints ORDER BY wan_id,id"):
            groups.setdefault(row["wan_id"], []).append(
                Endpoint(protocol=row["protocol"], port=row["listen_port"]))
        return Inventory(wans=[Wan(wan_id=k, endpoints=v) for k, v in groups.items()])

    def create(self, label="", endpoints=None, *, profile=None, reserved=()):
        with write(self.db):
            inventory = self.inventory()
            label = label.strip()
            if not label:
                used_names = {r[0].casefold() for r in self.db.execute("SELECT label FROM wans")}
                label = next(f"WAN {i:02d}" for i in range(1, 18) if f"wan {i:02d}" not in used_names)
            wid = self.db.execute("INSERT INTO wans(label) VALUES (?)", (label,)).lastrowid
            if endpoints is None:
                used = set(reserved) | {ep.port for wan in inventory.wans for ep in wan.endpoints}
                slot = next((i for i in range(1, 17)
                             if not {31000+i, 32000+i} & used), None)
                if not slot:
                    raise ValueError("no free default port pair")
                endpoints = [Endpoint(protocol="http", port=31000+slot),
                             Endpoint(protocol="socks5", port=32000+slot)]
            wan = Wan(wan_id=wid, endpoints=endpoints)
            Inventory(wans=(*inventory.wans, wan))
            self.db.executemany(
                "INSERT INTO proxy_endpoints(wan_id,protocol,listen_port) VALUES(?,?,?)",
                [(wid, ep.protocol, ep.port) for ep in wan.endpoints])
            self.db.execute("INSERT INTO wan_runtime(wan_id,state) VALUES(?,'DISABLED')", (wid,))
            if profile:
                self.db.execute("INSERT INTO profiles VALUES(?,?)", (wid,profile.model_dump_json()))
            return wan

    def delete(self, wid):
        with write(self.db):
            deleted = self.db.execute("""
                DELETE FROM wans WHERE id=? AND desired_enabled=0
                AND EXISTS(SELECT 1 FROM wan_runtime WHERE wan_id=wans.id AND state='DISABLED')
                AND NOT EXISTS(SELECT 1 FROM jobs WHERE target_id=wans.id
                               AND status IN ('queued','running'))""", (wid,))
            if not deleted.rowcount:
                raise ValueError("WAN missing or not stopped")

    def job(self, request_id):
        row = self.db.execute("SELECT * FROM jobs WHERE request_id=?",
                              (str(request_id),)).fetchone()
        if row:
            return Job(request=Command(request_id=row["request_id"], wan_id=row["target_id"],
                                       action=row["action"]), status=row["status"],
                       event=Event.model_validate_json(row["event_json"]) if row["event_json"] else None)

    def enqueue(self, cmd: Command):
        with write(self.db):
            prior = self.job(cmd.request_id)
            if prior:
                if prior.request != cmd:
                    raise ValueError("request ID conflict")
                return prior
            before=self.db.execute("SELECT desired_enabled FROM wans WHERE id=?",(cmd.wan_id,)).fetchone()
            if not self.db.execute("UPDATE wans SET desired_enabled=? WHERE id=?",
                                   (cmd.action != "stop", cmd.wan_id)).rowcount:
                raise ValueError("unknown WAN")
            self.db.execute("""INSERT INTO jobs(request_id,target_id,action,status,prior_enabled)
                               VALUES(?,?,?,'queued',?)""", (str(cmd.request_id), cmd.wan_id, cmd.action,before[0]))
            return self.job(cmd.request_id)

    def claim(self):
        with write(self.db):
            row = self.db.execute("""
                SELECT request_id FROM jobs q WHERE status='queued'
                AND NOT EXISTS(SELECT 1 FROM jobs r WHERE r.target_id=q.target_id
                               AND r.status='running') ORDER BY id LIMIT 1""").fetchone()
            if row:
                self.db.execute("UPDATE jobs SET status='running' WHERE request_id=?", (row[0],))
                return self.job(row[0])

    def run_next(self, agent):
        claimed = self.claim()
        if not claimed:
            return None
        cmd = claimed.request
        try:
            result = agent.execute(cmd)
            if (result.request != cmd or result.status not in ('failed', 'succeeded')
                    or not result.event or result.event.wan_id != cmd.wan_id):
                raise ValueError("invalid response")
        except Exception:
            result = Job(request=cmd, status="failed")
        with write(self.db):
            current = self.job(cmd.request_id)
            if current.status != "running":
                return current
            event = result.event
            error = "AGENT_ERROR" if result.status == "failed" else None
            if event:
                updated = self.db.execute("""
                    UPDATE wan_runtime SET state=?, generation=?, observed_at=?
                    WHERE wan_id=? AND generation<?""",
                    (event.state, event.generation, event.timestamp, cmd.wan_id, event.generation))
                if not updated.rowcount:
                    result = Job(request=cmd, status="failed")
                    error = "STALE_EVENT"
            else:
                self.db.execute("UPDATE wan_runtime SET state=NULL WHERE wan_id=?", (cmd.wan_id,))
            self.db.execute("""UPDATE jobs SET status=?, event_json=?, sanitized_error=?,
                               completed_at=CURRENT_TIMESTAMP WHERE request_id=?""",
                            (result.status, result.event.model_dump_json() if result.event else None,
                             error, str(cmd.request_id)))
            return result

    def recover(self):
        """Call once at exclusive startup, before workers. Never replay uncertain actions."""
        with write(self.db):
            self.db.execute("""UPDATE jobs SET status='failed', sanitized_error='INTERRUPTED',
                               completed_at=CURRENT_TIMESTAMP WHERE status='running'""")
            self.db.execute("UPDATE wan_runtime SET state=NULL, observed_at=NULL")

    def generations(self):
        return dict(self.db.execute("SELECT wan_id,generation FROM wan_runtime"))
