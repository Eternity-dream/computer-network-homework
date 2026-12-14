"""单机 IPv4 组播配置与套接字。"""

import socket
from contextlib import contextmanager
from dataclasses import dataclass
from ipaddress import IPv4Address

DATAGRAM_SIZE = 796
MEMBERS = ("A", "B")


@dataclass(frozen=True)
class Network:
    interface: str = "127.0.0.1"
    group: str = "239.255.42.99"
    port: int = 42000
    ttl: int = 0
    tcp_port: int = 42001

    def __post_init__(self):
        interface = IPv4Address(self.interface)
        if interface.is_multicast or interface.is_unspecified:
            raise ValueError("请指定本机接口的 IPv4 单播地址")
        if not IPv4Address(self.group).is_multicast:
            raise ValueError("目的地址必须是 IPv4 组播组")
        if not all(1 <= p <= 65535 for p in (self.port, self.tcp_port)):
            raise ValueError("端口范围为 1–65535")
        if self.ttl not in (0, 1):
            raise ValueError("本机实验的 TTL 取 0 或 1")

    @property
    def destination(self):
        return self.group, self.port

    @property
    def control(self):
        return "127.0.0.1", self.tcp_port


@contextmanager
def publisher(net: Network):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(
            socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(net.interface)
        )
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, net.ttl)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
        yield sock


@contextmanager
def subscriber(net: Network):
    membership = socket.inet_aton(net.group) + socket.inet_aton(net.interface)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", net.port))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
        try:
            yield sock
        finally:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_DROP_MEMBERSHIP, membership)
