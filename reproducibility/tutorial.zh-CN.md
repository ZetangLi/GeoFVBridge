# GeoFVBridge v1.1.2 论文配套教程

[English](README.md) · [FluidFlower 复现说明](../examples/eg_Ff006/4_comparison/README.md) · [FORGE 数据说明](forge/README.md)

## 1　选择复现方式

已有论文配套文件时，可先在仓库根目录运行 `python reproducibility/check_tables.py`。这个脚本只需要 Python 标准库。最后出现 `PASS` 表示归档数据通过了脚本列出的检查。它会重算表 9 的 20 个数值、表 5 的统计量和表 C.1 的百分比，并读取表 4 的几何误差记录及 FORGE 汇总。

要操作软件，请准备 Python 3.12 环境和包含本教程的仓库副本。论文配套材料是在 v1.1.2 发布后追加的。单独安装软件不会把这些材料复制到当前目录。下列命令在 Windows PowerShell 中运行。

```powershell
python -m pip install "geofvbridge[visualization] @ https://github.com/ZetangLi/GeoFVBridge/archive/refs/tags/v1.1.2.zip"
python -m geofvbridge --version
python -m geofvbridge
```

确认版本为 1.1.2。以下流程使用公开版界面。需要读取历史 flow.out 和 .dat 文件时，在启用 Git LFS 的仓库副本中运行 `git lfs pull`。

## 2　按附录 A 操作图形界面

| 步骤 | 操作和核对内容 |
|---|---|
| 1 | 在 Import 中打开 `examples/eg_Ff006/1_msh/Ff006.msh` 或 `examples/eg_3d004/1_msh/eg3d004.msh`，检查模型维度、边界及材料组。 |
| 2 | 在 FV dataset 页面转换并保存到空文件夹。检查 .geofv.h5、.summary.json 和 .vtu。两个案例分别应为 6,600 和 22,111 个单元。若出现未命名外边界警告，在设置边界条件前核对对应面。 |
| 3 | 选择 TOUGH2/ECO2M。只需有限体积数据时，可在上一步结束。 |
| 4 | 在 MESH 页面检查二维模型挤出方向、厚度和边界处理。三维网格直接使用原有体单元。 |
| 5 | 设置材料、模拟时间和源汇项，生成 flow.inp。 |
| 6 | 设置初始压力、温度和组成，生成 INCON。MESH、flow.inp 和 INCON 应来自同一套模型。 |
| 7 | 在外部运行求解器，或使用案例中已有结果。在 Results 中读取 flow.out，按岩性筛选并检查结果。 |

程序包不含 TOUGH2/ECO2M 求解器。建议使用空的练习目录，保留案例中的原始输入输出。

## 3　按附录 A.9 练习

在仓库根目录执行以下命令。生成器先将两个三角形挤出成两个三棱柱，本例与表 2 的三个三棱柱算例不同。

```powershell
cd examples/synthetic
python generate.py
python -m geofvbridge convert generated/two_prisms.msh --output grid.geofv.h5
python -m geofvbridge validate grid.geofv.h5
python -m geofvbridge export eco2m grid.geofv.h5 --config eco2m.json --output run
```

- **A.1 命令行**　检查 2 个单元、9 个面、1 条内部连接和约 1 m³ 的总体积。最后一行按需执行，生成的三个求解器输入文件位于 run。
- **A.2 单网格 API**　在一份新的 synthetic 副本中依次执行 `python generate.py` 和 `python example.py`。两种方式使用相同的输出文件名。
- **A.3 批处理**　在 synthetic 下新建 meshes 文件夹，将 generated/two_prisms.msh 复制进去，运行 `python batch.py`。输出依次为文件名、错误数、警告数。可放入多个 .msh，无需填写 TOUGH 参数。若没有输出，检查 meshes 中是否有 .msh。

## 4　核对 FluidFlower 和表 9

重新在仓库根目录打开 PowerShell。第一组命令使用现成的质量统计 CSV，第二组从归档求解结果重新计算。每次指定一个全新的输出目录。

```powershell
python examples/eg_Ff006/4_comparison/replay.py replay_csv
python reproducibility/check_tables.py --curves replay_csv/4_comparison/data/comparison_plot_data_long.csv

python -m pip install -r examples/eg_Ff006/4_comparison/requirements.txt
python examples/eg_Ff006/4_comparison/replay.py replay_flow --from-flow
python reproducibility/check_tables.py --curves replay_flow/4_comparison/data/comparison_plot_data_long.csv
```

完整方式需要下载 Git LFS 大文件。核对输出目录内的 4_comparison/validation_report.json，应为 pass、6 张 PNG、6 个 PDF 和 4,161 行对比数据。图 15 使用其中全域及 Box A 的四项指标，另两张涉及 Box B。表 9 使用 72 h 本文直接输出及 9 支团队曲线的线性插值，先相减再四舍五入。

## 5　查看性能、裂隙及 FORGE 材料

表 5 的七组网格采用 ASCII MSH 2.2 格式，在同一个性能核上轮换顺序、串行计时。每组取三次符合预设负载条件的结果，报告耗时中位数和范围，以及峰值工作集中位数。[全部 28 次记录](bench/attempts.csv)中有 7 次未达到进程 CPU 时间占比要求，补测后得到 [21 次入选记录](bench/raw.csv)。[统计汇总](bench/summary.csv)和[表 5 数值](bench/table5.csv)可用仓库根目录的 `python reproducibility/check_tables.py` 核对。

复测使用本次检出版本和 Python 3.12。先按[英文指南](README.md#measure-conversion-time-on-windows)安装依赖，运行 `python reproducibility/bench/time_conversion.py --verify-inputs` 校验七份网格。Windows 下使用 `python reproducibility/bench/time_conversion.py --core 6 --runs 3 --output new_timings.csv` 完整复测。请将 6 换成本机可用的性能核逻辑编号。输出文件必须为新文件。程序会等待空闲时段，详见[计时条件](bench/README.md)。本地实测速度会随机器和负载变化。

表 C.1 选择 aperture/mesh_trials.csv 的前六个指定案例，按低正交性连接数除以相应的连接总数。FORGE 使用 f085 行。第 5.6 节的网络选择、边界条件、三次计时和 6、24、72 h 的运移统计见 [forge](forge/README.md)。原始场地数据从论文所引 DOI 获取。
