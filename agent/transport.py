"""Bounded Unix RPC for simulated events only; never runs network commands."""
import os
from app.lifecycle import transitions
import socket
import socketserver
import time
from pathlib import Path

from pydantic import Field

from app.schemas.control import Command, Event, Job, Message, Wan, Endpoint, Inventory


class Packet(Message):
    command: Command
    wan: Wan
    generation: int = Field(ge=0)
    offline: bool = False


def simulate(packet):
    cmd = packet.command
    if cmd.wan_id != packet.wan.wan_id:
        raise ValueError("WAN mismatch")
    Inventory(wans=[packet.wan])
    stopped = cmd.action == "stop"
    failed = not stopped and packet.offline
    event = Event(wan_id=cmd.wan_id, generation=packet.generation + 1,
                  timestamp=time.time(), path=transitions(cmd.action,failed), state="DISABLED" if stopped else
                  "DEGRADED" if failed else "ONLINE")
    return Job(request=cmd, status="failed" if failed else "succeeded", event=event)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(2)
        try:
            packet = Packet.model_validate_json(self.rfile.readline(4096))
            self.wfile.write(simulate(packet).model_dump_json().encode()+b"\n")
        except (ValueError, OSError):
            return


class Client:
    def __init__(self, inventory, generations, path):
        self.wans = {w.wan_id:w for w in inventory.wans}
        self.generations = generations
        self.path = path
        self.link_down = set()

    def execute(self, cmd):
        wid = cmd.wan_id
        payload = Packet(command=cmd, wan=self.wans[wid], generation=self.generations.get(wid,0),
                         offline=wid in self.link_down).model_dump_json().encode()+b"\n"
        for attempt in range(3):
            try:
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.settimeout(1)
                    sock.connect(self.path)
                    sock.sendall(payload)
                    with sock.makefile("rb") as stream:
                        result = Job.model_validate_json(stream.readline(4096))
                if result.request != cmd or not result.event or result.event.wan_id != wid:
                    raise ValueError("invalid response")
                self.generations[wid] = result.event.generation
                return result
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(.05 * (attempt+1))


def agent_inventory(svc):
    # Keep the full ranges in profiles, send only base endpoints in bounded RPC.
    from app.manager import snapshot
    from app.operations import lease
    from app.ipv6 import endpoints
    wans=[]
    for line in snapshot(svc).lines:
        p=line.profile
        ports=list(line.wan.endpoints)
        if lease(p,time.time())["state"]=="SIMULATED":
            for item in endpoints(p)[:2 if p.v6.protocol=="both" else 1]:
                ports.append(Endpoint(family="IPv6",protocol=item["protocol"],port=item["port"]))
        wans.append(Wan(wan_id=line.wan.wan_id,endpoints=ports))
    return Inventory(wans=wans)


def make_agent(svc):
    path = os.getenv("MULTIWAN_SOCKET")
    if path:
        return Client(agent_inventory(svc),svc.generations(),path)
    from app.simulator import FakeAgent
    return FakeAgent(agent_inventory(svc), generations=svc.generations())


def serve():
    import fcntl
    if os.getenv("MULTIWAN_MODE") != "demo":
        raise SystemExit("dry-run only")
    path = Path(os.environ["MULTIWAN_SOCKET"])
    os.umask(0o077)
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.is_socket():
            path.unlink()
        with socketserver.UnixStreamServer(str(path),Handler) as server:
            server.serve_forever()


if __name__ == "__main__":
    serve()
