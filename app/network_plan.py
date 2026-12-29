"""Validate topology intentions only. No host command or network mutation."""
from hashlib import sha256
from ipaddress import IPv4Interface, IPv4Network
import time
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.store import write

Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}$")]
Tag = Annotated[int, Field(strict=True, ge=1, le=4094)]
Mode = Literal["wifi", "dual", "vlan", "shared"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Port(Strict):
    name: Name
    kind: Literal["wifi", "ethernet", "virtual", "other"]
    up: bool
    usb: bool = False
    driver: str = Field(default="", max_length=64)
    speed: int | None = Field(default=None, gt=0)


class Report(Strict):
    source: Literal["example", "linux"]
    captured: int = Field(default=0, ge=0)
    devices: list[Port] = Field(min_length=1, max_length=128)
    ssh: Name | None = None
    defaults: list[Name] = Field(default_factory=list,max_length=128)

    @model_validator(mode="after")
    def unique(self):
        names = {d.name for d in self.devices}
        if len(names)!=len(self.devices) or (self.ssh and self.ssh not in names) or not set(self.defaults)<=names:
            raise ValueError("invalid inventory")
        return self


def example():
    return Report(source="example", devices=[
        Port(name="wlan0",kind="wifi",up=True),
        Port(name="eth0",kind="ethernet",up=True,speed=1000),
        Port(name="eth1",kind="ethernet",up=True,usb=True,speed=1000),
    ], ssh="wlan0",defaults=["wlan0"])


class Plan(Strict):
    report: Report = Field(default_factory=example)
    mode: Mode = "wifi"
    management: Name = "wlan0"
    uplink: Name = "eth0"
    management_vlan: Tag | None = None
    wan_vlan: Tag | None = None
    confirmed: bool = False
    address_mode: Literal["dhcp","static","dhcp_static"] = "dhcp"
    management_cidr: str = Field(default="",max_length=18)
    bridge: Literal["unknown","modem","host"] = "unknown"
    service_vlan: Tag | None = None
    console_ready: bool = False

    def issues(self):
        devices={d.name:d for d in self.report.devices}
        m,w = devices.get(self.management),devices.get(self.uplink)
        if not m or not w:
            return ["Chọn hai vai trò từ danh sách card hiện có."]
        errors=[]
        if self.address_mode!="dhcp":
            try:
                addr=IPv4Interface(self.management_cidr)
                if ("/" not in self.management_cidr or addr.network.prefixlen>30
                        or addr.ip in (addr.network.network_address,addr.network.broadcast_address)
                        or not any(addr.network.subnet_of(IPv4Network(x)) for x in
                                   ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))):
                    raise ValueError
            except ValueError:
                errors.append("Nhập IP quản trị riêng kèm CIDR hợp lệ, không dùng địa chỉ mạng hoặc broadcast.")
        elif self.management_cidr:
            errors.append("DHCP thuần không có IP phụ.")
        if self.bridge=="host":
            if not self.service_vlan or self.mode!="dual" and self.mode!="wifi":
                errors.append("Tag WAN tại host yêu cầu VLAN ID và Ethernet WAN riêng.")
        elif self.service_vlan is not None:
            errors.append("Không gắn thêm VLAN nếu modem xử lý hoặc chưa xác minh.")
        if m.kind!=("wifi" if self.mode=="wifi" else "ethernet"):
            errors.append("Card quản trị không đúng loại cho mô hình đã chọn.")
        if w.kind!="ethernet":
            errors.append("Đường PPPoE phải dùng Ethernet vật lý.")
        single=self.mode in ("vlan","shared")
        if single != (m.name==w.name):
            errors.append("Cần cùng một cổng LAN." if single else "Cần hai card khác nhau.")
        if single and self.bridge!="unknown":
            errors.append("Chọn một cách xử lý VLAN duy nhất cho mô hình một LAN.")
        if self.mode=="vlan":
            if not self.management_vlan or not self.wan_vlan or self.management_vlan==self.wan_vlan:
                errors.append("Hai VLAN phải khác nhau, trong khoảng 1–4094.")
        elif self.management_vlan is not None or self.wan_vlan is not None:
            errors.append("Chỉ mô hình VLAN nhận hai thẻ VLAN.")
        if single and not self.confirmed:
            errors.append("Cần xác nhận thiết bị hỗ trợ trunk hoặc PPPoE passthrough.")
        if not single and (w.name==self.report.ssh or w.name in self.report.defaults):
            errors.append("Cổng WAN đang phục vụ SSH hoặc default route. Xác minh lại đường quản trị trước.")
        return errors

    def review(self):
        warnings=[]
        if self.mode in ("wifi","dual") and self.bridge=="unknown":
            warnings.append("Chưa xác minh đầu ra bridge tagged/untagged. Không suy ra từ VLAN dịch vụ của modem.")
        if not self.console_ready:
            warnings.append("Chưa xác nhận console dự phòng.")
        if self.address_mode!="dhcp":
            warnings.append("Kiểm tra IP tĩnh không trùng box cũ hoặc vùng cấp DHCP trước khi dùng.")
        if self.report.source=="linux" and not 0 <= time.time()-self.report.captured <= 900:
            warnings.append("Báo cáo đã cũ hoặc sai giờ. Đọc lại NIC sau khi cắm dây.")
        if self.report.source=="example":
            warnings.append("Dữ liệu mẫu, chưa kiểm tra máy thật.")
        if not self.report.ssh:
            warnings.append("Chưa xác minh đường SSH.")
        elif self.report.ssh!=self.management:
            warnings.append("SSH hiện đi qua card khác. Chưa chuyển đường quản trị.")
        if self.management not in self.report.defaults:
            warnings.append("Card quản trị không có trong default route đã ghi nhận.")
        for d in self.report.devices:
            if d.name in (self.uplink,self.management) and not d.up:
                warnings.append(d.name+" chưa có link. Chỉ lưu bản nháp.")
        if self.mode in ("shared","vlan"):
            warnings.append("Dùng chung đường vật lý. Cần console dự phòng và kiểm chứng cách ly trước khi dùng thật.")
        tag=lambda nic,vid: f"{nic} · VLAN {vid}" if vid else nic
        return dict(errors=self.issues(), warnings=warnings, dry_run=True,
                    management=tag(self.management,self.management_vlan),
                    uplink=tag(self.uplink,self.wan_vlan or self.service_vlan))


class Network(Strict):
    current: Plan = Field(default_factory=Plan)
    previous: Plan | None = None

    @model_validator(mode="after")
    def valid(self):
        if self.current.issues() or (self.previous and self.previous.issues()):
            raise ValueError("invalid network plan")
        return self

    def view(self):
        return dict(plan=self.current, review=self.current.review(), can_undo=self.previous is not None,
                    revision=sha256(self.model_dump_json().encode()).hexdigest())


class Change(Strict):
    revision: str
    plan: Plan


def register(app):
    from app.manager import Settings

    def read(db):
        return Settings.model_validate_json(db.execute("SELECT data FROM preferences WHERE id=1").fetchone()[0])

    @app.get("/api/v1/network")
    async def get():
        return {**read(app.state.service.db).network.view(),"example":example()}

    @app.post("/api/v1/network/inventory")
    async def inventory(data:Report):
        return data

    @app.post("/api/v1/network/check")
    async def check(plan:Plan):
        return plan.review()

    def update(revision, plan=None):
        db=app.state.service.db
        with write(db):
            settings=read(db)
            net=settings.network
            if revision!=net.view()["revision"]:
                raise HTTPException(409,"Cấu hình đã thay đổi. Mở lại trang Cấu hình mạng.")
            if plan is None:
                if net.previous is None:
                    raise HTTPException(409,"Chưa có cấu hình trước.")
                settings.network=Network(current=net.previous)
            else:
                if plan.issues():
                    raise HTTPException(422," ".join(plan.issues()))
                if net.current!=plan:
                    settings.network=Network(current=plan, previous=net.current)
            db.execute("UPDATE preferences SET data=? WHERE id=1",(settings.model_dump_json(),))
            return settings.network.view()

    @app.put("/api/v1/network")
    async def save(data:Change):
        return update(data.revision,data.plan)

    @app.post("/api/v1/network/undo")
    async def undo(revision:str):
        return update(revision)
