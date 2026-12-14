import argparse
import json
from pathlib import Path

from .comparison import trial
from .network import Network
from .probe import probe
from .protocol import STRATEGIES, Timing
from .session import SCENARIOS


def main():
    parser = argparse.ArgumentParser(prog="xorcast")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--interface", default=Network.interface)
    common.add_argument("--group", default=Network.group)
    common.add_argument("--port", type=int, default=Network.port, help="UDP 组播端口")
    common.add_argument("--tcp-port", type=int, default=Network.tcp_port)
    common.add_argument("--ttl", type=int, default=Network.ttl, choices=[0, 1])
    common.add_argument("--output", type=Path, default=Path("runs"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe", parents=[common], help="T01 组播预检")
    commands.add_parser("batch", parents=[common], help="串行执行 E1、E2 共 214 场")
    web = commands.add_parser("serve", parents=[common], help="本地控制台")
    web.add_argument("--http-port", type=int, default=8080)
    web.add_argument("--open", action="store_true", help="自动打开浏览器")
    run = commands.add_parser("run", parents=[common], help="运行图像传输或成对对照")
    run.add_argument("--strategy", choices=(*STRATEGIES, "compare"), default="baseline")
    run.add_argument("--receivers", type=int, choices=[2, 3])
    run.add_argument(
        "--image", default="alpine", help="alpine、spectrum 或本地图片路径"
    )
    run.add_argument("--scenario", default="complement", choices=SCENARIOS)
    run.add_argument("--k", type=int, default=0, help="overlap 的共同缺块数")
    run.add_argument("--seed", type=int, default=42)
    run.add_argument("--rate", type=float, default=0.15, help="random 每包丢弃概率")
    run.add_argument("--interval-ms", type=float, default=2)
    args = parser.parse_args()
    try:
        net = Network(args.interface, args.group, args.port, args.ttl, args.tcp_port)
        if args.command == "serve":
            from .console import serve

            if not 1 <= args.http_port <= 65535 or args.http_port == net.tcp_port:
                parser.error("请选择 1–65535 内不同于控制通道的网页端口")
            serve(net, args.output, args.http_port, args.open)
            return 0
        if args.command == "batch":
            from .experiments import run_batch

            result = run_batch(args.output, net)
        elif args.command == "probe":
            result = probe(net, args.output)
        else:
            session = trial(
                args.output,
                net,
                Timing(interval=args.interval_ms / 1000),
                image=args.image,
                scenario=args.scenario,
                k=args.k,
                seed=args.seed,
                rate=args.rate,
                strategy=args.strategy,
                receivers=args.receivers,
            )
            result = session.run()
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
