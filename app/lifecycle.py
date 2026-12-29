"""Ordered simulated events; no command execution."""
from app.schemas.control import State


def transitions(action: str, unavailable: bool) -> tuple[State,...]:
    if action == "stop":
        return ("STOPPING","DISABLED")
    if action not in {"start","reconnect"}:
        raise ValueError("unexpected operation")
    start = ("STOPPING","RECOVERING") if action=="reconnect" else ()
    dial = start+("PREPARING","DIALING")
    return dial+(("DEGRADED",) if unavailable else ("PPP_UP","VERIFYING","ONLINE"))
