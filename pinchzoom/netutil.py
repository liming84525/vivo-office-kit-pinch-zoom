"""网络小工具：TCP 端口探测 + 局域网兜底扫描。

用途：
  1. 区分「手机端口根本没开」和「端口开着但配对失效」——这两种情况的处理方式完全不同。
  2. 手机 WiFi IP 被 DHCP 改了以后，按固定端口（5555）扫一遍局域网把手机找回来。

不依赖任何第三方库。
"""

from __future__ import annotations

import socket
from concurrent.futures import ThreadPoolExecutor

# UDP connect 不会真的发包，只是让系统按默认路由选一次网卡，
# 借它拿到「本机在局域网里的那个 IP」。
_ROUTE_PROBE = ("8.8.8.8", 9)


def tcp_probe(host: str, port: int, timeout: float = 0.6) -> bool:
    """端口能不能连上（只做 TCP 三次握手，不发任何数据）。"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
    except ValueError:
        return False


def local_ipv4() -> str | None:
    """本机在局域网（默认路由那张网卡）上的 IPv4 地址。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(_ROUTE_PROBE)
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        sock.close()

    # 兜底：用主机名解析
    try:
        info = socket.gethostbyname_ex(socket.gethostname())
        for addr in info[2]:
            if not addr.startswith("127.") and ":" not in addr:
                return addr
    except OSError:
        pass
    return None


def subnet_hosts(ip: str, prefix_len: int = 24) -> list[str]:
    """按 /24（可调）展开同网段的所有主机地址。"""
    try:
        parts = ip.split(".")
        if len(parts) != 4:
            return []
        base = [int(p) for p in parts]
    except ValueError:
        return []

    size = 1 << (32 - prefix_len)
    base_int = (base[0] << 24) | (base[1] << 16) | (base[2] << 8) | base[3]
    net = base_int & ~(size - 1)
    hosts: list[str] = []
    # 跳过网络号(.0)和广播地址(.255)
    for offset in range(1, size - 1):
        value = net + offset
        hosts.append(f"{value >> 24}.{(value >> 16) & 0xFF}.{(value >> 8) & 0xFF}.{value & 0xFF}")
    return hosts


def scan_port(hosts: list[str], port: int, timeout: float = 0.35,
              workers: int = 64) -> list[str]:
    """并发扫描一批主机上某个 TCP 端口，返回端口开着的主机列表。"""
    if not hosts:
        return []

    def probe(host: str) -> str | None:
        return host if tcp_probe(host, port, timeout) else None

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(hosts)))) as pool:
        results = list(pool.map(probe, hosts))
    return [h for h in results if h]
