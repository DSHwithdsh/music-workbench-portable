"""Read-only Navidrome discovery on loopback and directly attached private /24s."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
import http.client
from ipaddress import IPv4Address, IPv4Network
import json
import os
import socket
import subprocess
import threading


DEFAULT_PORT = 4533
_LOOPBACK = "127.0.0.1"
_PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
_PING = "/rest/ping.view?f=json&v=1.16.1&c=MusicWorkbench"


@dataclass(frozen=True)
class DiscoveredServer:
    url: str
    host: str
    port: int
    version: str
    local: bool


def _private_ip(host):
    # is_private alone includes special-purpose ranges outside RFC 1918.
    if not isinstance(host, str):
        return False
    try:
        ip = IPv4Address(host)
    except ValueError:
        return False
    return ip.is_private and any(ip in network for network in _PRIVATE)


def _powershell(script):
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "$ErrorActionPreference = 'Stop'\n" + script],
        capture_output=True, text=True, check=True, timeout=6,
        creationflags=subprocess.CREATE_NO_WINDOW)
    return result.stdout.splitlines()


def local_private_ipv4s() -> list[str]:
    if os.name == "nt":
        try:
            lines = _powershell("""
                $profiles = @{}
                Get-NetConnectionProfile | Where-Object {
                    $_.NetworkCategory -ne 'Public' -and $_.IPv4Connectivity -ne 'Disconnected'
                } | ForEach-Object { $profiles[[uint32]$_.InterfaceIndex] = $_.NetworkCategory }
                Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred | ForEach-Object {
                    $category = $profiles[[uint32]$_.InterfaceIndex]
                    if ($null -ne $category) { "$($_.IPAddress) $category" }
                }
            """)
            preferred, other = [], []
            for line in lines:
                host, _, category = line.strip().partition(" ")
                if _private_ip(host) and category != "Public":
                    (preferred if category == "Private" else other).append(host)
            # A successful query with only Public profiles must stay loopback-only.
            return list(dict.fromkeys(preferred or other))
        except (OSError, subprocess.SubprocessError, UnicodeError):
            pass
    try:
        records = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return []
    return list(dict.fromkeys(addr[0] for *_, addr in records if _private_ip(addr[0])))


def neighbor_private_ipv4s() -> list[str]:
    if os.name != "nt":
        return []
    try:
        lines = _powershell("""
            Get-NetNeighbor -AddressFamily IPv4 -State Reachable,Stale,Delay,Probe,Permanent |
                Select-Object -ExpandProperty IPAddress
        """)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return []
    return list(dict.fromkeys(host for host in map(str.strip, lines) if _private_ip(host)))


def _usable_host(host):
    return _private_ip(host) and not host.endswith((".0", ".255"))


def candidate_hosts(local_ips=None, neighbors=None, *, max_subnets=3) -> list[str]:
    if local_ips is None:
        local_ips = local_private_ipv4s()
    if neighbors is None:
        neighbors = neighbor_private_ipv4s()
    hosts = {_LOOPBACK: None}
    networks = {}
    for host in local_ips:
        if not _usable_host(host):
            continue
        network = IPv4Network(f"{host}/24", strict=False)
        if network not in networks and len(networks) >= max_subnets:
            continue
        networks[network] = None
        hosts[host] = None
    for host in neighbors:
        if _usable_host(host) and IPv4Network(f"{host}/24", strict=False) in networks:
            hosts[host] = None
    for network in networks:
        hosts.update(dict.fromkeys(str(ip) for ip in network.hosts()))
    return list(hosts)


def _valid_port(port):
    return type(port) is int and 1 <= port <= 65535


def _get(host, port, path, timeout):
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        connection.request("GET", path)
        with connection.getresponse() as response:
            return response.status, response.read(16384)
    finally:
        connection.close()


def probe_navidrome(host: str, port: int = DEFAULT_PORT, *, connect_timeout: float = 0.25,
                    http_timeout: float = 1.2, cancel: threading.Event | None = None) -> DiscoveredServer | None:
    if not _valid_port(port) or (host != _LOOPBACK and not _usable_host(host)):
        return None
    if cancel and cancel.is_set():
        return None
    try:
        with socket.create_connection((host, port), timeout=connect_timeout):
            pass
        if cancel and cancel.is_set():
            return None
        status, body = _get(host, port, _PING, http_timeout)
        try:
            doc = json.loads(body)
        except ValueError:
            doc = None  # Some servers serve the web UI for unknown routes.
        sub = doc.get("subsonic-response") if isinstance(doc, dict) else None
        url = f"http://{host}:{port}"
        if isinstance(sub, dict) and str(sub.get("type", "")).lower() == "navidrome":
            return DiscoveredServer(url, host, port, str(sub.get("serverVersion") or ""), host == _LOOPBACK)

        if status not in (200, 404):
            return None
        for path in ("/app/", "/"):
            if cancel and cancel.is_set():
                return None
            status, body = _get(host, port, path, http_timeout)
            if status == 404:
                continue
            if (status == 200 and b"Navidrome" in body
                    and (b"__APP_CONFIG__" in body or b"<title>Navidrome" in body)):
                return DiscoveredServer(url, host, port, "", host == _LOOPBACK)
            break
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return None
    return None


def discover_lan_servers(*, ports=(DEFAULT_PORT,), cancel: threading.Event | None = None,
                         connect_timeout: float = 0.25, http_timeout: float = 1.2,
                         max_workers: int = 48, local_ips=None, neighbors=None) -> list[DiscoveredServer]:
    ports = list(dict.fromkeys(p for p in ports if _valid_port(p)))
    if not ports or (cancel and cancel.is_set()):
        return []
    local_ips = local_private_ipv4s() if local_ips is None else list(local_ips)
    if cancel and cancel.is_set():
        return []
    neighbors = neighbor_private_ipv4s() if neighbors is None else list(neighbors)
    hosts = candidate_hosts(local_ips, neighbors)
    own = {_LOOPBACK, *local_ips}
    targets = [(host, port) for host in hosts for port in ports]
    servers = []
    with ThreadPoolExecutor(max_workers=min(max_workers, max(1, len(targets)))) as pool:
        futures = []
        for host, port in targets:
            if cancel and cancel.is_set():
                break
            futures.append(pool.submit(probe_navidrome, host, port, connect_timeout=connect_timeout,
                                       http_timeout=http_timeout, cancel=cancel))
        for future in as_completed(futures):
            if cancel and cancel.is_set():
                for pending in futures:
                    pending.cancel()
                return []
            server = future.result()
            if server:
                servers.append(replace(server, local=server.host in own))
    return sorted(servers, key=lambda s: (s.host == _LOOPBACK, s.local, IPv4Address(s.host), s.port))
