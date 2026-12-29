from app.manager import Snapshot
from app.schemas.control import Endpoint, Wan
from app.operations import lease
from app.manager import Profile
import pytest


def test_bad_port_and_overlap():
    def line(n):
        wan=Wan(wan_id=n,endpoints=[Endpoint(protocol="http",port=8085 if n==1 else 31000+n),
                                  Endpoint(protocol="socks5",port=32000+n)])
        return dict(wan=wan,enabled=False,label="demo",profile={"prefix":"2001:db8:3::/56"})
    for lines in ([line(1)], [line(2),line(3)]):
        with pytest.raises(ValueError):
            Snapshot(version="multiwan-demo-1",settings={},lines=lines)


def test_renew_renumber():
    p=Profile(family="Dual",prefix="2001:db8:a::/56",subnet=9,valid_until=100)
    assert lease(p,101)["state"]=="PD_EXPIRED"
    renewed=Profile(**{**p.model_dump(),"valid_until":200})
    assert lease(renewed,101)["source"]=="2001:db8:a:9::1"
    changed=Profile(**{**renewed.model_dump(),"prefix":"2001:db8:b::/56"})
    assert lease(changed,101)["source"]=="2001:db8:b:9::1"
