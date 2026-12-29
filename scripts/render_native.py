"""Render a host-specific Native staging tree without touching the live host."""
import argparse
import ipaddress
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def render(admin, lan, uplink, management, output, admin_extra=(), home_gateway=None,
           single_lan=False, single_subnet=False, home_probe="https", dns_nameservers=None, activate_helper=None):
    addresses = [ipaddress.IPv4Interface(x) for x in (admin, lan)]
    for addr in addresses:
        if addr.network.prefixlen != 24 or not any(addr.ip in ipaddress.ip_network(c) for c in
                ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")) or addr.ip in (addr.network.network_address,addr.network.broadcast_address):
            raise ValueError("Two private /24 host addresses required")
    if single_lan and single_subnet:
        raise ValueError("Specify either --single-lan or --single-subnet")
    if home_probe not in ("https","link"):
        raise ValueError("Invalid home probe mode")
    if single_lan:
        if addresses[0] != addresses[1] or uplink != management:
            raise ValueError("Single LAN requires matching admin/lan address and uplink/management NIC")
    elif single_subnet:
        if addresses[0] != addresses[1] or uplink == management:
            raise ValueError("Single subnet dual-NIC requires matching admin/lan address and separate uplink/management NICs")
    elif addresses[0].network==addresses[1].network or uplink==management:
        raise ValueError("Management and uplink must be separate")
    one_lan = single_lan or single_subnet
    for nic in (uplink,management):
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]{0,14}",nic) or nic=="lo" or re.fullmatch(r"(?:ppp|mwlan)[0-9]+",nic):
            raise ValueError("Invalid network interface")
    network=addresses[1].network
    gateway=ipaddress.IPv4Address(home_gateway) if home_gateway is not None else network[1]
    if gateway not in network or gateway in (network[0], network[-1], addresses[1].ip):
        raise ValueError("Specify --home-gateway as a different host on the LAN")
    extra = [ipaddress.IPv4Interface("127.0.0.1/32")] if one_lan else [addresses[1], ipaddress.IPv4Interface("127.0.0.1/32")]
    allowed = [ipaddress.IPv4Network(net) for net in
               ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")]
    for value in admin_extra:
        interface = ipaddress.IPv4Interface(value)
        if (not any(interface.network.subnet_of(net) for net in allowed)
                or interface.ip in {i.ip for i in addresses + extra}
                or (interface.network.prefixlen < 31 and interface.ip in
                    (interface.network.network_address, interface.network.broadcast_address))):
            raise ValueError("Expected unique LAN or Tailscale host CIDR")
        extra.append(interface)
    if activate_helper is not None and not re.fullmatch(r"/[A-Za-z0-9_./-]+", activate_helper):
        raise ValueError("Invalid activate helper path")
    replacements={"eth1":uplink,"wlan0":management}
    for old,new in zip(("192.168.31.93/24","192.168.1.5/24"),addresses):
        ref=ipaddress.IPv4Interface(old)
        replacements[str(ref.ip)]=str(new.ip)
        replacements[str(ref.network)]=str(new.network)
    pattern=re.compile("|".join(map(re.escape,replacements)))
    files=[*ROOT.glob("scripts/native_*.py"),ROOT/"scripts/native_web.html",
           *ROOT.glob("scripts/arm3-*.sh"),*ROOT.glob("deploy/arm3-lan/*")]
    output.mkdir(parents=True,exist_ok=False)
    for file in files:
        text=pattern.sub(lambda m: replacements[m[0]],file.read_text(encoding="utf-8"))
        if file.name=="native_line.py":
            if single_lan:
                text=text.replace(f"'mw-first':'{uplink}'","'mw-first':'mwlan01'")
                text=text.replace(f'return "{uplink}" if index==0 else f"mwlan{{index+1:02}}"',
                                  'return f"mwlan{index+1:02}"')
                text=text.replace("    if profile==profiles[0]:\n        return\n","")
                text=text.replace("    if not index: return\n","")
                text=text.replace('if cmd=="up" and index and profile not in','if cmd=="up" and profile not in')
            if activate_helper:
                match=re.search(r'(?ms)^ACTIVATE = """\n(.*?)\n"""',text)
                if not match:
                    raise ValueError("ACTIVATE block not found in native_line.py")
                helper_src="#!/usr/bin/python3 -I\n"+match.group(1)+"\n"
                helper_name=Path(activate_helper).name
                compile(helper_src,helper_name,"exec")
                (output/helper_name).write_text(helper_src,encoding="utf-8",newline="\n")
                old_call='run("sudo","-n","/usr/bin/python3","-I","-c",ACTIVATE,uuid,profile,data=json.dumps(credentials).encode())'
                new_call=f'run("sudo","-n","/usr/bin/python3","-I",{activate_helper!r},uuid,profile,data=json.dumps(credentials).encode())'
                if old_call not in text:
                    raise ValueError("ACTIVATE call not found in native_line.py")
                text=text.replace(old_call,new_call,1)
        if file.name=="native_mux.py" and one_lan:
            text=text.replace(f'hosts = ("{addresses[0].ip}", "{addresses[0].ip}")',
                              f'hosts = ("{addresses[0].ip}",)')
        if file.name=="native_performance.py" and one_lan:
            text=text.replace("(2+int(tail))","(1+int(tail))")
        if file.name=="native_web.html" and one_lan:
            text=text.replace(f"{addresses[0].network}, {addresses[0].network}",f"{addresses[0].network}")
        if file.name=="native_home.py":
            paths=[(management,str(gateway))] if single_subnet else [(uplink,str(gateway))]
            if not one_lan and uplink=="eth1" and management!="eth0" and str(gateway)=="192.168.1.1":
                paths.insert(0,("eth0",str(gateway)))
            text=re.sub(r"(?m)^PATHS=.*$",f"PATHS={tuple(paths)!r}",text)
            text=re.sub(r"(?m)^PROBE_MODE=.*$",f"PROBE_MODE={home_probe!r}",text)
        if file.name=="arm3-native-units.sh":
            text=re.sub(r"(?m)^Environment=MULTIWAN_ADMIN_EXTRA=.*$",
                        "Environment=MULTIWAN_ADMIN_EXTRA="+",".join(map(str,extra)),text)
        if file.name=="mw-lan-route":
            throw_nets=[addresses[0].network] if one_lan else [a.network for a in addresses]
            text=text.replace(" ip -4 route replace throw 192.168.0.0/16 table 31001",
                "\n".join(f" ip -4 route replace throw {net} table 31001" for net in throw_nets))
        if file.name=="mw-lan.conf":
            if one_lan:
                text=text.replace(f"http_port {addresses[0].ip}:31001\nhttp_port {addresses[0].ip}:31001",
                                  f"http_port {addresses[0].ip}:31001")
                text=text.replace(f"acl managed_clients src {addresses[0].network} {addresses[0].network}",
                                  f"acl managed_clients src {addresses[0].network}")
            if dns_nameservers:
                text=text.replace("dns_nameservers 127.0.0.53",f"dns_nameservers {dns_nameservers}")
        if file.name=="mw-lan.service":
            text=text.replace("RuntimeDirectory=mw-lan\n","RuntimeDirectory=mw-lan\nLogsDirectory=squid\n",1)
        if file.name=="native_acl.py":
            if one_lan:
                text=text.replace(f'("{addresses[0].network}","{addresses[0].network}","100.64.0.0/10")',
                                  f'("{addresses[0].network}","100.64.0.0/10")')
            text=text.replace("os.fchown(f.fileno(),0,13)",'import grp; os.fchown(f.fileno(),0,grp.getgrnam("proxy").gr_gid)')
        if file.suffix==".py":
            compile(text,str(file),"exec")
        (output/file.name).write_text(text,encoding="utf-8",newline="\n")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for arg in ("admin","lan","uplink","management"):
        parser.add_argument("--"+arg,required=True)
    parser.add_argument("--admin-extra",action="append",default=[],metavar="IP/PREFIX")
    parser.add_argument("--home-gateway")
    parser.add_argument("--single-lan",action="store_true")
    parser.add_argument("--single-subnet",action="store_true")
    parser.add_argument("--home-probe",choices=("https","link"),default="https")
    parser.add_argument("--dns-nameservers")
    parser.add_argument("--activate-helper")
    parser.add_argument("--output",type=Path,required=True)
    render(**vars(parser.parse_args()))
