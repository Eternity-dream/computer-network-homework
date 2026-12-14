# XORCast 实验报告

[阅读 PDF](../../XORCast.pdf) · [LaTeX 主文件](main.tex)

本目录包含编译所需的全部项目文件，可整目录复制到其他机器。报告采用 A4 纸张，正文、公式、拓扑图、曲线与散点图均由 XeLaTeX 排版。

## 编译

在本目录运行以下命令。

```sh
mise run build
```

构建任务检查系统 PATH 中的 `latexmk` 和 `xelatex`，并使用 ctex、xeCJK、PGFPlots 1.18、TikZ、Fandol 与 TeX Gyre 字体。已在 TeX Live 2026 上验证。首次在新目录运行时，按 mise 的配置检查提示确认本目录的构建任务。

在本项目中编译会更新仓库根目录的 [XORCast.pdf](../../XORCast.pdf)。单独复制本目录时，PDF 会生成在 `main.tex` 旁边，中间文件写入 `build/`。使用 LaTeX 编辑器时，将 `main.tex` 设为主文件，选择 XeLaTeX 并编译至交叉引用稳定。

## 源文件

| 文件 | 内容 |
|---|---|
| `layout.tex` | 页面、字体、表格与图形样式 |
| `principle.tex` | 摘要、接收端快照与双端理论推导 |
| `method.tex` | 协议、调度、实验设计与功能验收 |
| `findings.tex` | E1、E2 图表与统计结果 |
| `discussion.tex` | 反例、结论与参考文献 |
| `figures/` | 离线演练会话 `20261214-214008-ed43cc15363cda30` 的首轮和最终接收图像 |

## 数据

性能数据来自采集版本 `e96ea0f` 的批次 `20261214-212553-f41cb7940ce408db`。图 1 的演示会话只用于展示缺块位置。图 3 和图 4 分别读取两份 CSV，均为每对实验一行。

- `data/E1.csv` 包含 27 对。列 `k` 为共同缺块数，`repeat` 为重复编号，`ordinary`、`idnc` 分别为普通重传和编码重传的补发包数。
- `data/E2.csv` 包含 80 对。列 `rate`、`seed` 为模拟丢包率和种子，`level` 为四个丢包档位的横轴编号。`ordinary`、`idnc` 为全员完成时间，`baseRounds`、`idncRounds` 为补发轮次，`baseWait`、`idncWait` 为包含首轮在内的累计反馈等待。时间单位均为毫秒。
- 表格、正文及图 4 的中位线采用本批次的固定数值。更换实验批次时应同步更新这些值与绘图数据。
