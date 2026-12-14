# XORCast 运行指南

在项目根目录执行命令。单机启动一个发送进程和两个或三个接收进程。可单独运行普通重传、双块 IDNC，或在同一预设下先后运行两种策略。

## 首次启动

```sh
uv sync --locked
uv run --locked python -m xorcast probe
uv run --locked python -m xorcast serve --open
```

1. 首次同步安装项目指定的 Python 3.12 和锁定的依赖。
2. 预检发送 100 个 796 字节的探测包。通过时 `ok` 为 `true`，甲乙各有 100 个不同序号，`missing` 为空。接口或启动环境改变时重新预检。
3. 浏览器打开 [本机控制台](http://127.0.0.1:8080/)。若浏览器和服务运行在不同桌面环境，例如 Windows 和 WSL，可省略 `--open`，直接在浏览器访问该地址。

同步完成后，页面、字体、预置图片和脚本均可本机加载。离线启动使用 `uv run --offline --locked python -m xorcast serve --open`。

## 单窗口操作

[现场演示流程](demo.md)按三分钟安排操作与讲解。[实验报告](report/XORCast.pdf)涵盖原理、协议、实测结果与结论。

- 选择“成对对照”与“互补缺块”。对照完成后，点表头的策略名切换接收图像、详情和回放。每场都有独立进程和记录。只有两场均成功、图像摘要、丢弃清单和首轮反馈一致时才计算收益。
- “补发回放”按发送顺序显示每端缺块、可用原块和实际恢复结果。可播放、暂停或逐包查看。右上角的历史记录可重开旧会话，返回后恢复当前界面。
- 选择三个接收端，分别运行“三端冲突”和“三端互补”。在前者中，丙同时缺 0、1 号，调度器分开发送。在后者中，丙只缺 2 号，甲乙可共用一个异或包。

- 选择图像、丢包场景和发包间隔，点击“开始传输”。网页默认 20 ms，选 2 ms 可与命令行默认值对齐。
- 互补缺块时，两端各缺不同的 8 块。切换“首轮”和“当前”，观察各端缺口与补回结果。展开“缺块记录”可查看每轮反馈，展开“补发记录”可核对每包的目标和实际受益端。
- 点击“调整配置”，改为完全重合。补包无损时，两个场景分别补发 16 包和 8 包。选择“甲再次丢失补包”可看到同一块补发两次，甲在第二次才恢复。
- “详情”显示进程号、各端 SHA-256、组播地址和流量统计。关闭页面后传输继续，重新访问可查看当前会话。
- “停止传输”取消本场实验。“再次传输”沿用配置，分配新会话和空缓存。“调整配置”清空当前视图，保留磁盘记录。
- 右上角电源按钮或服务终端的 Ctrl+C 退出控制台，回收子进程并释放端口。

## 命令行复现

```sh
uv run python -m xorcast run --strategy compare --scenario complement
uv run python -m xorcast run --strategy idnc --scenario xor_retry
uv run python -m xorcast run --strategy compare --scenario conflict
uv run python -m xorcast run --scenario clean
uv run python -m xorcast run --scenario overlap --k 4
uv run python -m xorcast run --scenario random --rate 0.15 --seed 42
uv run python -m xorcast run --image spectrum --scenario retry
```

`--strategy` 可选 `baseline`（默认）、`idnc` 和 `compare`。场景默认双端，`conflict` 和 `compatible` 自动启用三端。`random` 和 `clean` 也可指定 `--receivers 3`。

| 场景 | 首发丢弃 | 补发丢弃 |
|---|---|---|
| `clean` | 无 | 无 |
| `complement`（默认） | 甲 0–7，乙 8–15 | 无 |
| `identical` | 两端均为 0–7 | 无 |
| `overlap` | 各缺 8 块，共同缺 `--k` 块，取 0–8 | 无 |
| `single` | 甲缺 0 | 无 |
| `retry` | 甲缺 0 | 甲丢弃第一份补包 |
| `xor_retry` | 甲缺 0，乙缺 1 | 甲丢弃第一份补包 |
| `conflict` | 甲缺 0，乙缺 1，丙缺 0、1 | 无 |
| `compatible` | 甲缺 0，乙缺 1，丙缺 2 | 无 |
| `blackout` | 甲丢弃全部 64 块 | 无 |
| `random` | 各端独立随机丢弃 | 继续独立随机丢弃 |

`--image` 支持 `alpine`、`spectrum` 或本地图片路径。发送端按图像方向校正，居中裁剪并缩放到 128 × 128 RGB。接收端只通过组播接收图块。随机场景的 `--rate` 取 0 到 1，页面使用百分数。按种子、接收端和阶段生成丢弃清单。

## 运行记录

默认保存在 `runs/<日期>-<时间>-<会话 ID>/`，使用 `--output` 更改根目录。命令行传输和预检成功返回 0，失败返回非零。

| 文件 | 用途 |
|---|---|
| `config.json` | 网络参数、时序、场景、种子和各端丢弃清单 |
| `S.jsonl`、`A.jsonl`、`B.jsonl` | 发送端、甲、乙分别记录的事件，可按会话、轮次、数据报序号关联 |
| `S.png`、`A.png`、`B.png` | 标准图和各端最近一次重建图 |
| `A-0.png`、`B-0.png` 等 | 各端第 0 轮及后续轮次的独立快照 |
| `C.jsonl`、`C.png`、`C-0.png` 等 | 三端场景中丙的日志与图像 |
| `comparison.json` | 成对运行的两个编号、统计、补发降幅及字节和耗时差值，两场各存一份 |
| `summary.json` | 退出状态、失败原因、反馈、补包记录和统计 |

预检只记录探测包和进程信息。图像传输中，每个组播包按发送端的发送次数计数，接收端依次记录抵达、模拟丢弃或写入图块。成功要求所有接收端的整图 RGB 字节摘要都与发送端一致。

## 组播排查

| 现象 | 处理 |
|---|---|
| 两端均未收齐 | 核对 `config.json` 中的本机接口。默认 `127.0.0.1`、TTL 0。可用 `--interface` 指定另一个支持组播的本机 IPv4 接口，预检和正式运行使用同一配置 |
| 只有一端收齐或两端分摊 | 查两份接收日志中的 `ready`、进程号和端口，确认分别入组且使用同一接口 |
| 平台无法以 TTL 0 回送 | 在隔离的本机虚拟网络中用 `--interface` 和 `--ttl 1` 重试预检。TTL 1 可能到达直连网络 |
| 端口占用 | 退出上一场服务，或用 `--port`、`--tcp-port`、`--http-port` 分别指定组播、反馈和网页端口，默认值为 42000、42001、8080 |
| 实际补包多于预设 | 对照三份日志中的 `sent`、`arrive`、`drop`、`invalid` 和 `REPORT`，核对额外丢失、迟到与校验错误 |

## 验证

```sh
uv run --locked pytest -q
uv run --locked ruff check
uv run --locked ruff format --check
```

测试会创建短时本机套接字和独立进程，使用临时目录保存记录。验收条件和实测值见[验收与实验](experiments.md)。

## 批量实验

先运行组播预检。停止其他占用同一组播和控制端口的实验，执行以下命令。

```sh
uv run --offline --locked python -m xorcast batch
```

命令启动时打印批次目录。E1 有 27 对，E2 有 80 对，共 214 场，逐场串行执行。默认使用 2 ms 发包间隔，关闭逐包预览，保留最终图像与日志。每完成一对就将统计行写入批次目录的 `runs.csv`。异常退出的样本保留在数据中。

把以下命令的目录替换为本次打印的目录，复核全部原始日志并生成成对差值、分组统计和两张 SVG 图。

```sh
uv run --offline --locked python -m xorcast.report runs/batches/20261214-212553-f41cb7940ce408db
```

在控制台的“历史记录”中选择“E1 / E2 · 批量实验”，可查看 2026 年 12 月 14 日的 13 组归档结果。

[实测分析](results.md)列出了每档样本数量、完成时间、流量和实际收益。
