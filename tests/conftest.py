import socket

import pytest

from xorcast.network import Network


@pytest.fixture
def net():
    with (
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp,
        socket.socket() as tcp,
    ):
        for sock in (udp, tcp):
            sock.bind(("127.0.0.1", 0))
        return Network(port=udp.getsockname()[1], tcp_port=tcp.getsockname()[1])
