"""Validated, secret-free control messages shared by web and agent."""
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

WanId = Annotated[int, Field(strict=True, ge=1)]
Port = Annotated[int, Field(strict=True, ge=1024, le=65535)]
State = Literal["DISABLED", "PREPARING", "DIALING", "PPP_UP", "VERIFYING",
                "ONLINE", "STOPPING", "DEGRADED", "RECOVERING", "AUTH_ERROR", "CONFIG_ERROR"]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Endpoint(Message):
    family: Literal["IPv4","IPv6"] = "IPv4"
    protocol: Literal["http", "socks5"]
    port: Port


class Wan(Message):
    wan_id: WanId
    endpoints: tuple[Endpoint, ...] = Field(min_length=1, max_length=4)


class Inventory(Message):
    wans: tuple[Wan, ...] = Field(max_length=16)
    dashboard_port: Port = 8080

    @model_validator(mode="after")
    def unique(self):
        ids = set()
        ports = {self.dashboard_port,8085}
        for wan in self.wans:
            if wan.wan_id in ids:
                raise ValueError("duplicate WAN")
            ids.add(wan.wan_id)
            protocols = set()
            for endpoint in wan.endpoints:
                if endpoint.port in ports or (endpoint.family, endpoint.protocol) in protocols:
                    raise ValueError("endpoint conflict")
                ports.add(endpoint.port)
                protocols.add((endpoint.family,endpoint.protocol))
        return self


class Command(Message):
    request_id: UUID
    wan_id: WanId
    action: Literal["start", "stop", "reconnect"]


class Event(Message):
    wan_id: WanId
    generation: int = Field(strict=True, ge=1)
    state: State
    timestamp: float = Field(allow_inf_nan=False)
    path: tuple[State,...] = ()


class Job(Message):
    request: Command
    status: Literal["queued", "running", "succeeded", "failed"]
    event: Event | None = None
