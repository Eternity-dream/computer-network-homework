"""从配对结果生成离线可读的实验图。"""

import math

from .protocol import STRATEGIES

INK = "#203b40"
TEAL = "#2d5b63"
WARM = "#ac582c"
COLORS = [TEAL, WARM]


def text(x, y, label, size=15, anchor="middle", weight=400):
    return f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{anchor}" font-weight="{weight}">{label}</text>'


def line(x1, y1, x2, y2, color, width=1):
    return f'<path d="M{x1} {y1} L{x2} {y2}" stroke="{color}" stroke-width="{width}"/>'


def point(x, y, color):
    return f'<circle cx="{x}" cy="{y}" r="4" stroke="{color}" fill="white" stroke-width="2"/>'


def chart(title, subtitle, ylabel, ticks, scale):
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 490" font-family="Inter,system-ui,sans-serif" fill="#203b40">',
        f"<title>{title}</title>",
        '<rect width="840" height="490" rx="16" fill="#f4f8f6"/>',
        text(32, 42, title, 23, "start", 600),
        text(32, 74, subtitle, 15, "start"),
        text(32, 112, ylabel, 14, "start"),
    ]
    for i, name in enumerate(("普通重传", "IDNC")):
        x = 600 + i * 125
        parts.extend([point(x, 38, COLORS[i]), text(x + 14, 43, name, 15, "start")])
    for tick in ticks:
        y = scale(tick)
        parts.extend([text(64, y + 5, tick, 14, "end"), line(76, y, 808, y, "#d3e2de")])
    return parts


def overlap(pairs):
    def scale(value):
        return 410 - 32 * (value - 8)

    def x(k):
        return 112 + 82 * k

    parts = chart(
        "E1　共同缺块越多，可节省的补包越少",
        "线表示理论值，点表示实测值。每档 3 对，重复点沿水平方向错开。",
        "补包数",
        range(8, 17, 2),
        scale,
    )
    parts.append(line(x(0), scale(16), x(8), scale(8), TEAL, 2))
    parts.append(line(x(0), scale(8), x(8), scale(8), WARM, 2))
    for k in range(9):
        parts.append(text(x(k), 447, k))
    for a, b, valid in pairs:
        if not valid or a["group"] != "E1":
            continue
        offset = (int(a["seed"]) - 1) * 10
        for i, result in enumerate((a, b)):
            parts.append(
                point(
                    x(int(a["k"])) + offset + 24 * i - 12,
                    scale(int(result["repairs"])),
                    COLORS[i],
                )
            )
    parts.append(text(440, 477, "共同缺块数 k"))
    return parts


def completion(pairs, groups):
    samples = [(a, b) for a, b, valid in pairs if valid and a["group"] == "E2"]
    ceiling = max(
        200,
        100
        * math.ceil(
            max((float(s["elapsed_ms"]) for pair in samples for s in pair), default=0)
            / 100
        ),
    )

    def scale(value):
        return round(414 - 284 * value / ceiling, 2)

    parts = chart(
        "E2　不同模拟丢包率下的全员完成时间",
        "空心点为各次实测，粗横线为中位数，短横线为 P95。仅绘制双方成功的有效对。",
        "毫秒",
        range(0, ceiling + 1, 100),
        scale,
    )
    for j, group in enumerate(g for g in groups if g["group"] == "E2"):
        center = 164 + 183 * j
        rate = float(group["rate"])
        parts.append(text(center, 446, f"{rate:.0%} · {group['valid']} 对"))
        if not group["valid"]:
            continue
        for i, strategy in enumerate(STRATEGIES):
            x = center - 37 + 74 * i
            color = COLORS[i]
            for a, b in samples:
                if float(a["rate"]) == rate:
                    dx = (int(a["seed"]) * 7 % 20 - 9.5) * 2.5
                    parts.append(
                        point(x + dx, scale(float((a, b)[i]["elapsed_ms"])), color)
                    )
            y50 = scale(group[strategy + "_p50_ms"])
            y95 = scale(group[strategy + "_p95_ms"])
            parts.append(line(x - 30, y50, x + 30, y50, color, 4))
            parts.append(line(x - 14, y95, x + 14, y95, color, 2))
    parts.append(text(440, 478, "各接收端独立模拟丢包率"))
    return parts


def charts(root, pairs, groups):
    for name, parts in [("E1", overlap(pairs)), ("E2", completion(pairs, groups))]:
        (root / f"{name}.svg").write_text(
            "\n".join([*parts, "</svg>", ""]), encoding="utf-8"
        )
