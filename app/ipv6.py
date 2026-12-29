"""Finite plans for documentation prefixes only. Does not open listeners."""
from ipaddress import IPv6Address, IPv6Network
from typing import Literal

from pydantic import BaseModel, Field


class Plan(BaseModel, extra="forbid"):
    count: int = Field(default=0, strict=True, ge=0, le=64)
    port: int = Field(default=33001, strict=True, ge=1024, le=65535)
    protocol: Literal["http","socks5","both"] = "http"
    socks_port: int = Field(default=35001, strict=True, ge=1024, le=65535)
    layout: Literal["address","subnet"] = "address"


def endpoints(profile):
    plan = profile.v6
    if not plan.count:
        return []
    if not profile.prefix or profile.family == "IPv4":
        raise ValueError("missing IPv6 mode")
    sets = [("http",plan.port),("socks5",plan.socks_port)] if plan.protocol=="both" else [(plan.protocol,plan.port)]
    if any(base+plan.count-1>65535 for _,base in sets):
        raise ValueError("port overflow")
    stride = 1 << 64 if plan.layout == "subnet" else 1
    start = int(profile.prefix.network_address) + (profile.subnet << 64) + 1
    if start + (plan.count-1)*stride > int(profile.prefix.broadcast_address):
        raise ValueError("subnet overflow")
    return [dict(protocol=proto, family="IPv6", port=base+i,
                 source=str(IPv6Address(start+i*stride)),
                 network=str(IPv6Network((start+i*stride,64), strict=False)))
            for i in range(plan.count) for proto,base in sets]


def validate_ports(lines):
    taken = {8080,8085}
    taken.update(e.port for line in lines for e in line.wan.endpoints)
    for line in lines:
        for ep in endpoints(line.profile):
            if ep["port"] in taken:
                raise ValueError("IPv6 port conflict")
            taken.add(ep["port"])
    return taken
