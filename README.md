<h1 align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="results/xorcast.png">
    <img src="results/xorcast.gif" alt="XORCast · 甲缺第一行，乙缺第二行。8 个异或补包让两端从 56 块恢复到 64 块。" width="100%">
  </picture>
</h1>

<p align="center">
  <a href="#快速开始"><strong>快速开始</strong></a> ·
  <a href="demo.md">三分钟演示</a> ·
  <a href="docs/results.md">实测结果</a> ·
  <a href="XORCast.pdf">实验报告 PDF</a> ·
  <a href="docs/protocol.md">协议设计</a>
</p>

**XORCast** 是一个能逐包回放的图像组播实验。用一台电脑启动一个发送端和两到三个接收端，在相同的丢包条件下，比较普通重传和即时可解码网络编码（IDNC）。

想看定格画面？[查看静态首页图](results/xorcast.png)。仓库根目录的 [`results/`](results/) 保存演示截图与动图，实验图表和逐场数据位于 [`docs/results/`](docs/results/)。

## 第 65 个包，发什么？

前 64 个包发完了。甲缺山顶上方的第一行，乙缺紧挨着的第二行。甲想要 0 号图块，乙想要 8 号。

发送端把两个图块按字节异或，只组播一份 `P₀ ⊕ P₈`。甲用手里的 `P₈` 算回 `P₀`，乙用手里的 `P₀` 算回 `P₈`。**8 个补包，补回两端缺失的 16 个图块**。两个进程各自拼出整张图，SHA-256 都与源图一致。

[![同一次演示的三幅控制台截图。两端各缺 8 块，首个补包分别恢复 0 号和 8 号，普通重传与 IDNC 的补包数为 16 和 8。](results/console.png)](demo.md)

<details>
<summary><strong>换成三端，丙恰好同时缺 0 号和 8 号呢？</strong></summary>

丙手里没有这两个图块中的任何一个，收到异或值也解不出其中一块。严格 IDNC 会排除这个组合。只看所有人缺块的并集，就会漏掉这个冲突。

可以用三端预设验证。甲缺 0 号、乙缺 1 号，先让丙同时缺 0、1 号，再让丙只缺 2 号。

```sh
uv run --locked python -m xorcast run --strategy compare --scenario conflict
uv run --locked python -m xorcast run --strategy compare --scenario compatible
```

第一场两种策略都发两个原块。第二场普通重传发 3 包，IDNC 发 `0 ⊕ 1` 和原块 `2`，共 2 包。

</details>

## 快速开始

在装有 [uv](https://docs.astral.sh/uv/) 的电脑上，进入仓库根目录。项目使用 Python 3.12，首次同步会安装锁定的依赖。

```sh
uv sync --locked
uv run --locked python -m xorcast probe
uv run --locked python -m xorcast serve
```

1. **看预检。** 发送端发 100 包，甲乙的 `unique` 应各为 100。若有缺包，查看[组播排查](docs/run.md#组播排查)。
2. **打开控制台。** 浏览器访问 [127.0.0.1:8080](http://127.0.0.1:8080/)。WSL 同桌面也可在启动命令末尾添加 `--open`。
3. **跑对照。** 选择「成对对照」和「互补缺块」，点击「开始对照」。
4. **看回放。** 点表头的「IDNC」，切换「首轮」与「当前」，再打开「补发回放」。把场景换成「完全重合」重跑，两边都只需补 8 包。

也可以直接在终端复现首页的对照。命令会输出两次运行编号、发包数、字节数和耗时，逐包日志与接收图像保存在 `runs/`。

```sh
uv run --locked python -m xorcast run --strategy compare --scenario complement
```

## 少发 8 包，为什么反而慢了 47 ms？

在 30% 模拟丢包率下，**20 对实验里，IDNC 每次都少发了包，只有 14 次更快**。下面这对实验使用同一个随机种子 `4`。

| 发送端观测 | 普通重传 | IDNC |
| --- | ---: | ---: |
| 补发包数 | 29 | 21 |
| 补发轮次 | 3 | 5 |
| 累计等待反馈 | 131.31 ms | 193.90 ms |
| 全员完成时间 | 335.62 ms | 382.84 ms |

发包间隔为 2 ms，少发 8 包约省 16 ms。多等两轮反馈却多用了 62.59 ms。看完整个 30% 档，IDNC 平均每场仍快 50.08 ms。

```sh
uv run --locked python -m xorcast run --strategy compare --scenario random --rate 0.30 --seed 4
```

同一个种子可以重现丢弃清单，耗时取决于本机运行状况。[全部 214 场记录](docs/results/runs.csv)来自 WSL2 回环组播，接收进程在数据报抵达后模拟丢弃。**214 场全部通过整图校验。**

### E1 · 缺块越不重合，越有编码空间

固定每端各缺 8 块，只改变共同缺块数。完全互补时补包 **16 → 8**，含首发的总包数 **80 → 72**；完全重合时两种策略都补 8 包。

![E1：每种策略在共同缺块数 k 为 0 至 8 时的理论线与实测值。每档三个重复。](docs/results/E1.svg)

### E2 · 发包量与完成时间，合起来看

| 接收端丢包率 | 平均补发包数 | 平均总流量 | 平均节时 | IDNC 更快 |
| ---: | ---: | ---: | ---: | ---: |
| 0% | 0 → 0 | 52,608 → 52,608 B | 0.12 ms | 13 / 20 |
| 5% | 6.5 → 4.6 | 58,531 → 57,022 B | 4.02 ms | 16 / 20 |
| 15% | 18.8 → 13.0 | 68,936 → 64,204 B | 16.59 ms | 15 / 20 |
| 30% | 48.7 → 32.5 | 94,269 → 81,098 B | 50.08 ms | 14 / 20 |

![E2：不同模拟丢包率下的 160 次全员完成时间。空心点是单场，短横线是中位数。](docs/results/E2.svg)

[查看完整分析、P95 与反馈轮次反例 →](docs/results.md)

## 沿着一个包读代码

| 在哪里看 | 可以追到什么 |
| --- | --- |
| [发送端](xorcast/sender.py) · [报文和调度](xorcast/protocol.py) | 收齐各端的 TCP 缺块位图，选出下一批原块与异或对，每包只组播一次 |
| [接收端](xorcast/receiver.py) · [图块](xorcast/tiles.py) | 从 UDP 收包、模拟丢弃、立即解码，到按坐标重建和校验 |
| [成对运行](xorcast/comparison.py) · [历史回放](xorcast/history.py) | 对齐两场的源图、丢弃清单和首轮反馈，再核对每个补包实际帮到了谁 |

<details>
<summary><strong>运行测试与批量实验</strong></summary>

```sh
uv run --locked pytest -q
uv run --locked ruff check
uv run --locked ruff format --check
```

批量实验使用真实组播端口。结束当前传输后运行以下命令，串行执行 E1 的 54 场和 E2 的 160 场。

```sh
uv run --locked python -m xorcast batch
```

[复核日志并生成图表](docs/run.md#批量实验) · [验收用例](docs/experiments.md) · [LaTeX 源码与编译](docs/report/README.md)

</details>
