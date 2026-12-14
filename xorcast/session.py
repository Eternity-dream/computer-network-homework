"""命令行和网页共用同一个会话入口。"""

import multiprocessing as mp
import random
import threading
import time
from dataclasses import asdict
from pathlib import Path

from .network import MEMBERS, Network
from .protocol import ALL, STRATEGIES, Timing
from .receiver import Loss, receive
from .records import Log, events, new_run, save
from .sender import send
from .tiles import COUNT, PRESETS

SCENARIOS = (
    "clean",
    "complement",
    "identical",
    "overlap",
    "single",
    "retry",
    "blackout",
    "xor_retry",
    "conflict",
    "compatible",
    "random",
)
THREE_ONLY = ("conflict", "compatible")
ROLE_NAMES = {"S": "发送端", "A": "接收端甲", "B": "接收端乙", "C": "接收端丙"}


def losses(scenario, timing, k=0, seed=42, rate=0.15, receivers=None):
    if scenario not in SCENARIOS or not 0 <= k <= 8 or not 0 <= rate <= 1:
        raise ValueError("请检查预设、共同缺块数和丢包率")
    if receivers is None:
        receivers = 3 if scenario in THREE_ONLY else 2
    if receivers not in (2, 3) or (
        scenario not in ("random", "clean")
        and (receivers == 3) != (scenario in THREE_ONLY)
    ):
        raise ValueError("接收端数量与场景不符")
    if scenario in THREE_ONLY:
        return {
            "A": Loss((0,)),
            "B": Loss((1,)),
            "C": Loss((0, 1) if scenario == "conflict" else (2,)),
        }
    if scenario == "xor_retry":
        return {"A": Loss((0,), (0,)), "B": Loss((1,))}
    members = MEMBERS if receivers == 2 else (*MEMBERS, "C")
    if scenario == "clean":
        return {role: Loss() for role in members}
    if scenario == "random":

        def drops(role, phase, length):
            rng = random.Random(f"{seed}/{role}/{phase}")
            return tuple(i for i in range(length) if rng.random() < rate)

        return {
            role: Loss(
                drops(role, "first", COUNT),
                drops(role, "repair", timing.batch * timing.max_rounds),
            )
            for role in members
        }
    if scenario in ("overlap", "complement", "identical"):
        k = {"complement": 0, "identical": 8}.get(scenario, k)
        return {"A": Loss(tuple(range(8))), "B": Loss((*range(k), *range(8, 16 - k)))}
    a = {
        "single": Loss((0,)),
        "retry": Loss((0,), (0,)),
        "blackout": Loss(tuple(range(COUNT))),
    }
    return {"A": a[scenario], "B": Loss()}


def _worker(folder, role, target, *args):
    try:
        with Log(folder, role) as log:
            target(log, *args)
    except (OSError, ValueError):
        # 进程日志包含具体原因，管理器同时检查退出码和 FINISH。
        raise SystemExit(1)


def summarize(folder: Path, members=MEMBERS):
    processes = {}
    receivers = {}
    recovered = {}
    tcp_bytes = 0
    for role in ("S", *members):
        rows = events(folder, role)
        outgoing = [e for e in rows if e["event"] == "control_out"]
        tcp_bytes += sum(e["size"] for e in outgoing)
        last = rows[-1] if rows else {}
        processes[role] = {
            "pid": last.get("pid"),
            "ready": any(e["event"] == "ready" for e in rows),
            "finished": last.get("event") == "finish" and last.get("ok", False),
            "reason": last.get("reason", ""),
        }
        if role == "S":
            sent = [e for e in rows if e["event"] == "sent"]
            scheduling_ns = sum(e["duration_ns"] for e in rows if e["event"] == "plan")
            elapsed = next(
                (e["elapsed_ms"] for e in rows if e["event"] == "complete"), None
            )
            digest = next((e["digest"] for e in rows if e["event"] == "ready"), None)
            continue
        reports = [e["message"] for e in outgoing if e["message"]["type"] == "REPORT"]
        restored = [e for e in rows if e["event"] == "restore"]
        for e in restored:
            if e["round"]:
                recovered.setdefault(e["seq"], {})[role] = e["block"]
        received = [e["seq"] for e in rows if e["event"] == "arrive"]
        dropped = [e["seq"] for e in rows if e["event"] == "drop"]
        receivers[role] = {
            "arrivals": len(received),
            "initial_arrivals": sum(seq < COUNT for seq in received),
            "initial_drops": sum(seq < COUNT for seq in dropped),
            "missing": sorted(ALL.difference(e["block"] for e in restored)),
            "dropped": dropped,
            "recovered": [e["block"] for e in restored if e["round"]],
            "reports": reports,
        }
    repairs = [
        {
            "seq": e["seq"],
            "round": e["round"],
            "block": e["block"],
            "other": e.get("other"),
            "targets": e["targets"],
            "reason": e.get("reason"),
            "expected": e.get("expected", {r: e["block"] for r in e["targets"]}),
            "actual": list(recovered.get(e["seq"], {})),
            "restored": recovered.get(e["seq"], {}),
        }
        for e in sent
        if e["round"]
    ]
    udp_bytes = sum(e["size"] for e in sent)
    coded = sum(e["other"] is not None for e in repairs)
    return {
        "run": folder.name,
        "processes": processes,
        "digest": digest,
        "receivers": receivers,
        "sent": len(sent),
        "original_repairs": len(repairs) - coded,
        "xor_repairs": coded,
        "scheduling_ns": scheduling_ns,
        "repairs": repairs,
        "rounds": sent[-1]["round"] if sent else 0,
        "udp_bytes": udp_bytes,
        "control_bytes": tcp_bytes,
        "total_bytes": udp_bytes + tcp_bytes,
        "elapsed_ms": elapsed,
    }


class Session:
    def __init__(
        self,
        root: Path,
        net: Network | None = None,
        timing: Timing | None = None,
        image="alpine",
        scenario="complement",
        k=0,
        seed=42,
        rate=0.15,
        strategy="baseline",
        receivers=None,
        pair_id=None,
        previews=True,
    ):
        net = net or Network()
        timing = timing or Timing()
        if not 0 <= timing.interval <= 0.100:
            raise ValueError("发送间隔范围为 0–100 ms")
        if strategy not in STRATEGIES:
            raise ValueError("未知重传策略")
        self.net = net
        self.timing = timing
        self.path = PRESETS.get(image, Path(image))
        self.losses = losses(scenario, timing, k, seed, rate, receivers)
        self.members = tuple(self.losses)
        self.config = {
            "network": asdict(net),
            "timing": asdict(timing),
            "image": image,
            "strategy": strategy,
            "pair_id": pair_id,
            "previews": previews,
            "scenario": scenario,
            "k": k if scenario == "overlap" else None,
            "seed": seed,
            "rate": rate if scenario == "random" else None,
            "members": list(self.members),
            "losses": {r: asdict(loss) for r, loss in self.losses.items()},
        }
        self.folder = new_run(root, self.config)
        self.cancelled = threading.Event()
        self.workers = {}
        self.result = None
        self.failed_role = None

    def snapshot(self):
        if self.result is not None:
            return self.result
        return summarize(self.folder, self.members) | {"status": "running"}

    def _start(self, ctx, role, target, *args):
        worker = ctx.Process(
            name=f"xorcast-{role}",
            target=_worker,
            args=(self.folder, role, target, self.net, self.timing, *args),
        )
        worker.start()
        self.workers[role] = worker

    def _check_exit(self):
        if self.failed_role is None:
            self.failed_role = next(
                (r for r, p in self.workers.items() if p.exitcode), None
            )

    def _execute(self):
        ctx = mp.get_context("spawn")
        listening = ctx.Event()
        deadline = time.monotonic() + self.timing.prepare
        self._start(
            ctx, "S", send, self.path, listening, self.members, self.config["strategy"]
        )
        while not listening.wait(0.02):
            if self.cancelled.is_set() or not self.workers["S"].is_alive():
                return
            if time.monotonic() >= deadline:
                raise TimeoutError("发送端启动超时")
        for role in self.members:
            self._start(ctx, role, receive, self.losses[role], self.config["previews"])
        deadline = time.monotonic() + self.timing.prepare + self.timing.total + 3
        while any(p.is_alive() for p in self.workers.values()):
            if self.cancelled.wait(0.02):
                return
            self._check_exit()
            if self.failed_role:
                # 给仍连接的成员留出记录断线原因的时间。
                deadline = min(deadline, time.monotonic() + 0.5)
            if time.monotonic() >= deadline:
                raise TimeoutError("收发进程退出超时")

    def run(self):
        error = ""
        try:
            self._execute()
        except KeyboardInterrupt:
            self.cancelled.set()
        except (OSError, RuntimeError) as exc:
            error = str(exc)
        finally:
            # 先保留意外退出的进程。清理其他进程时产生的退出码不作为故障原因。
            self._check_exit()
            for p in self.workers.values():
                if p.is_alive():
                    p.terminate()
                p.join(1)
                if p.is_alive():
                    p.kill()
                    p.join()
        data = summarize(self.folder, self.members)
        data.update(strategy=self.config["strategy"], pair_id=self.config["pair_id"])
        for role, worker in self.workers.items():
            info = data["processes"][role]
            info["exitcode"] = worker.exitcode
            if worker.exitcode and not info["reason"]:
                info["reason"] = (
                    f"{ROLE_NAMES[role]}意外退出"
                    if self.failed_role == role
                    else "已停止"
                )
        if self.cancelled.is_set():
            status, reason = "cancelled", "用户停止"
        elif self.failed_role:
            status = "failed"
            reason = data["processes"][self.failed_role]["reason"]
        else:
            failures = [
                p
                for p in data["processes"].values()
                if not p["finished"] or p.get("exitcode")
            ]
            status = "failed" if error or failures else "success"
            reason = error or next((p["reason"] for p in failures if p["reason"]), "")
        data.update(status=status, ok=status == "success", reason=reason)
        save(self.folder / "summary.json", data)
        self.result = data
        return data
