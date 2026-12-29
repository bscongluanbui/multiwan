from time import time
from app.lifecycle import transitions

from app.schemas.control import Command, Event, Inventory, Job


class FakeAgent:
    def __init__(self, inventory: Inventory, clock=time, generations=None):
        self.clock = clock
        self.wans = {wan.wan_id: wan for wan in inventory.wans}
        self.events = {}
        self.generations = dict(generations or {})
        self.jobs = {}
        self.link_down = set()

    def accept(self, event: Event) -> bool:
        if event.wan_id not in self.wans or event.generation <= self.generations.get(event.wan_id, 0):
            return False
        self.events[event.wan_id] = event
        self.generations[event.wan_id] = event.generation
        return True

    def execute(self, command: Command) -> Job:
        wid = command.wan_id
        if wid not in self.wans:
            raise ValueError("unknown WAN")
        prior = self.jobs.get(command.request_id)
        if prior:
            if prior.request != command:
                raise ValueError("request ID conflict")
            return prior

        failed = wid in self.link_down and command.action != "stop"
        state = "DISABLED" if command.action == "stop" else "DEGRADED" if failed else "ONLINE"
        event = Event(wan_id=wid, state=state, timestamp=self.clock(), path=transitions(command.action,failed),
                      generation=self.generations.get(wid, 0) + 1)
        self.accept(event)
        job = Job(request=command, status="failed" if failed else "succeeded", event=event)
        self.jobs[command.request_id] = job
        return job

