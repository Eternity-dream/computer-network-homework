import json
from http.client import HTTPConnection
from threading import Thread

from xorcast.console import Console


def request(server, path, body=None, expected=200):
    client = HTTPConnection(*server.server_address, timeout=5)
    try:
        if body is None:
            client.request("GET", path)
        else:
            client.request(
                "POST", path, json.dumps(body), {"Content-Type": "application/json"}
            )
        response = client.getresponse()
        assert response.status == expected
        raw = response.read()
        return (
            json.loads(raw)
            if response.headers.get_content_type() == "application/json"
            else raw
        )
    finally:
        client.close()


def test_console_lifecycle(net, tmp_path):
    port = 0
    for n in range(3):
        with Console(net, tmp_path, port) as server:
            port = server.server_port
            thread = Thread(target=server.serve_forever, args=(0.03,))
            thread.start()
            try:
                assert request(server, "/api/state")["status"] == "idle"
                assert b"XORCast" in request(server, "/")
                request(server, "/api/start", {"scenario": "random", "rate": 2}, 400)
                request(server, "/api/start", {"scenario": "single", "interval": 6})
                request(server, "/api/start", {}, 409)
                state = request(server, "/api/state")
                assert state["status"] == "running"
                run = state["run"]
                server.thread.join(5)
                state = request(server, "/api/state")
                assert state["status"] == "success" and state["run"] == run
                assert state["repairs"][0]["actual"] == ["A"]
                assert len(state["repairs"]) == 1
                first = request(server, state["previews"]["A-0.png"])
                final = request(server, state["previews"]["A.png"])
                assert first != final and final == request(
                    server, state["previews"]["B.png"]
                )
                request(server, "/api/reset", {})
                assert request(server, "/api/state")["status"] == "idle"
                request(server, state["previews"]["A.png"], expected=404)
                if n == 2:
                    request(server, "/api/start", {})
                request(server, "/api/exit", {})
                thread.join(2)
                assert not thread.is_alive() and not server.thread.is_alive()
            finally:
                server.shutdown()
                thread.join()
