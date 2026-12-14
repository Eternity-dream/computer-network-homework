"""在相同的实验条件下串行运行两种策略。"""

import secrets
import threading

from .protocol import STRATEGIES
from .records import save
from .session import Session


def metrics(result):
    return {
        "run": result["run"],
        "status": result["status"],
        "reason": result["reason"],
        "sent": result["sent"],
        "repairs": len(result["repairs"]),
        "original_repairs": result["original_repairs"],
        "xor_repairs": result["xor_repairs"],
        "rounds": result["rounds"],
        "udp_bytes": result["udp_bytes"],
        "control_bytes": result["control_bytes"],
        "total_bytes": result["total_bytes"],
        "elapsed_ms": result["elapsed_ms"],
        "scheduling_ns": result["scheduling_ns"],
    }


def conditions(session):
    result = session.result
    return (
        {k: v for k, v in session.config.items() if k != "strategy"},
        result["digest"],
        [
            r["reports"][0]["bitmap"] if r["reports"] else None
            for r in result["receivers"].values()
        ],
    )


class Comparison:
    def __init__(self, root, net, timing, *, reverse=False, **params):
        self.pair_id = secrets.token_hex(8)
        self.cancelled = threading.Event()
        self.sessions = []
        self.result = None
        self.order = STRATEGIES[::-1] if reverse else STRATEGIES
        self.params = params | {
            "root": root,
            "net": net,
            "timing": timing,
            "pair_id": self.pair_id,
        }
        self._next_session()

    @property
    def current(self):
        return self.sessions[-1]

    def _next_session(self):
        session = Session(**self.params, strategy=self.order[len(self.sessions)])
        session.cancelled = self.cancelled
        self.sessions.append(session)

    def snapshot(self):
        results = {
            s.config["strategy"]: metrics(s.result)
            for s in self.sessions
            if s.result is not None
        }
        return {"pair_id": self.pair_id, "results": results, "status": "running"}

    def run(self):
        self.current.run()
        if not self.cancelled.is_set():
            self._next_session()
            self.current.run()
        pair = self.snapshot()
        success = len(self.sessions) == 2 and all(s.result["ok"] for s in self.sessions)
        matched = success and conditions(self.sessions[0]) == conditions(
            self.sessions[1]
        )
        if self.cancelled.is_set():
            status, reason = "cancelled", "用户停止"
        elif not success:
            status = "failed"
            reason = next(
                s.result["reason"] for s in self.sessions if not s.result["ok"]
            )
        elif not matched:
            status, reason = "failed", "两场的图像或首轮缺块不一致，请重试"
        else:
            status, reason = "success", ""
        pair.update(status=status, ok=status == "success", reason=reason)
        if pair["ok"]:
            a, b = (pair["results"][key] for key in STRATEGIES)
            pair["repair_reduction"] = (
                (a["repairs"] - b["repairs"]) / a["repairs"] if a["repairs"] else None
            )
            pair["bytes_saved"] = a["total_bytes"] - b["total_bytes"]
            pair["time_saved_ms"] = round(a["elapsed_ms"] - b["elapsed_ms"], 3)
        for session in self.sessions:
            save(session.folder / "comparison.json", pair)
        self.result = pair
        return pair


def trial(root, net, timing, *, strategy="baseline", **params):
    if strategy == "compare":
        return Comparison(root, net, timing, **params)
    return Session(root, net, timing, strategy=strategy, **params)
