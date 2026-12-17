"""
绘制 Box A 上部低渗透封盖层（ESF / RoESF）中的 CO2 质量随时间变化。

区域筛选：
  1. Box A: x in [1.1, 2.8] m, z in [0.0, 0.6] m
  2. MESH material == "ROESF"

本脚本复用 plot_mass_evolution.py 的数据解析、ECO2M 质量计算、
flow.out 全域质量平衡校准及 SCI 绘图样式。输出 PDF、PNG（600 dpi）和 CSV。

命令行用法：
  python plot_boxA_upper_ESF_mass_evolution.py FLOW_DAT [MESH] [FLOW_INP] [FLOW_OUT] [OUTPUT_DIR]

不提供参数时，将弹出文件选择窗口选择 flow_all_times.dat，其余文件自动定位。
"""

import csv
import json
import sys
from pathlib import Path
from tkinter import Tk, filedialog

import matplotlib.pyplot as plt
import numpy as np

import plot_mass_evolution as base


BOX_A_BOUNDS = (1.1, 2.8, 0.0, 0.6)
ESF_MATERIAL = "ROESF"
REGION_NAME = "BoxA_upper_ESF"
FIGURE_REGION = "the Upper ESF of Box A"


def locate_existing(flow_path, supplied_path, candidate_names):
    """返回显式路径，或在 flow 文件目录及其上一级目录中自动定位文件。"""
    if supplied_path:
        path = Path(supplied_path)
        if not path.is_file():
            raise FileNotFoundError(f"文件不存在: {path}")
        return path

    for directory in (flow_path.parent, flow_path.parent.parent):
        for name in candidate_names:
            path = directory / name
            if path.is_file():
                return path
    return None


def resolve_input_paths():
    """读取命令行参数；无参数时选择 Tecplot 文件，并自动定位配套文件。"""
    if len(sys.argv) > 1:
        flow_path = Path(sys.argv[1])
        mesh_arg = sys.argv[2] if len(sys.argv) > 2 else None
        inp_arg = sys.argv[3] if len(sys.argv) > 3 else None
        flowout_arg = sys.argv[4] if len(sys.argv) > 4 else None
    else:
        root = Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askopenfilename(
            title="Select Tecplot flow data (flow_all_times.dat)",
            filetypes=[("Tecplot Data Files", "*.dat"), ("All Files", "*.*")],
        )
        root.destroy()
        if not selected:
            raise SystemExit("未选择 flow 数据文件，程序结束。")
        flow_path = Path(selected)
        mesh_arg = inp_arg = flowout_arg = None

    if not flow_path.is_file():
        raise FileNotFoundError(f"flow 数据文件不存在: {flow_path}")

    mesh_path = locate_existing(flow_path, mesh_arg, ("MESH",))
    if mesh_path is None:
        raise FileNotFoundError("未找到 MESH；请将其作为第二个命令行参数传入。")

    inp_path = locate_existing(flow_path, inp_arg, ("flow.inp",))
    if inp_path is None and not inp_arg:
        for directory in (flow_path.parent, flow_path.parent.parent):
            matches = sorted(directory.glob("*.inp"))
            if matches:
                inp_path = matches[0]
                break

    flowout_path = locate_existing(flow_path, flowout_arg, ("flow.out",))
    return flow_path, mesh_path, inp_path, flowout_path


def plot_total_mass(times_h, dissolved_g, free_g, output_dir):
    """按原脚本的总质量图样式绘制 ESF 中的总量和两个组成部分。"""
    total_g = dissolved_g + free_g
    fig, ax = plt.subplots(figsize=(5.5, 4.0))
    ax.plot(
        times_h, total_g, color="#D6604D", linewidth=1.8,
        marker="s", markersize=4, markerfacecolor="white",
        markeredgewidth=1.2, markeredgecolor="#D6604D", zorder=3,
        label="Total CO$_2$",
    )
    ax.plot(
        times_h, dissolved_g, color="#2166AC", linewidth=1.4,
        linestyle="--", marker="s", markersize=4,
        markerfacecolor="white", markeredgewidth=1.2,
        markeredgecolor="#2166AC", zorder=2,
        label="Dissolved CO$_2$",
    )
    ax.plot(
        times_h, free_g, color="#1B7837", linewidth=1.4,
        linestyle="-.", marker="s", markersize=4,
        markerfacecolor="white", markeredgewidth=1.2,
        markeredgecolor="#1B7837", zorder=2,
        label="Free-phase CO$_2$",
    )
    ax.set_xlabel("Time (h)", fontsize=11, fontweight="bold")
    ax.set_ylabel(r"CO$_2$ Mass (g)", fontsize=11, fontweight="bold")
    ax.set_title(
        f"CO$_2$ in {FIGURE_REGION}",
        fontsize=12, fontweight="bold", pad=8,
    )
    base.add_square_legend(ax, loc="best")
    ax.set_xlim(left=0)
    ax.tick_params(axis="both", which="major", labelsize=10)
    base.set_y_axis_with_top_tick(ax, total_g, dissolved_g, free_g)
    base.save_fig(fig, output_dir, f"{REGION_NAME}_total_CO2_mass")


def write_csv(output_dir, times_h, dissolved_g, free_g):
    """保存该区域各时间步的质量结果。"""
    csv_path = output_dir / f"{REGION_NAME}_mass_evolution.csv"
    total_g = dissolved_g + free_g
    with csv_path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["time_h", "dissolved_CO2_g", "free_phase_CO2_g", "total_CO2_g"])
        for values in zip(times_h, dissolved_g, free_g, total_g):
            writer.writerow([f"{value:.10g}" for value in values])
    print(f"  已保存: {csv_path}")


def main():
    flow_path, mesh_path, inp_path, flowout_path = resolve_input_paths()
    output_dir = (
        Path(sys.argv[5])
        if len(sys.argv) > 5
        else flow_path.parent / "mass_evolution_SCI"
    )

    print("=" * 68)
    print("Box A 上部低渗透封盖层 ESF：CO2 质量随时间变化")
    print(f"  flow : {flow_path}")
    print(f"  MESH : {mesh_path}")
    print(f"  inp  : {inp_path if inp_path else '未找到（使用默认孔隙度）'}")
    print(f"  out  : {flowout_path if flowout_path else '未找到（不进行质量平衡校准）'}")

    porosity_map = base.DEFAULT_POROSITY_MAP.copy()
    if inp_path:
        parsed = base.parse_inp_porosities(inp_path)
        if parsed:
            porosity_map.update(parsed)

    base.configure_sci_style()
    output_dir.mkdir(parents=True, exist_ok=True)

    mesh_names, mesh_materials, mesh_volumes, mesh_x, _, mesh_z = base.parse_mesh(mesh_path)
    mesh_porosity = base.assign_porosity(mesh_materials, porosity_map)
    data_list = base.parse_tecplot_alltimes(flow_path)

    flow_x = data_list[0]["data"]["X"]
    flow_z = data_list[0]["data"]["Z"]
    idx_map = base.match_mesh_to_flow(mesh_names, mesh_x, mesh_z, flow_x, flow_z)

    volumes = mesh_volumes[idx_map]
    porosities = mesh_porosity[idx_map]
    materials = np.asarray(mesh_materials, dtype=str)[idx_map]
    active_mask = volumes <= 1.0e10
    box_mask = base.make_box_mask(flow_x, flow_z, BOX_A_BOUNDS)
    esf_mask = np.char.strip(materials) == ESF_MATERIAL
    region_mask = active_mask & box_mask & esf_mask

    n_region = int(region_mask.sum())
    if n_region == 0:
        available = ", ".join(sorted(set(materials[box_mask])))
        raise RuntimeError(
            f"Box A 中未找到材料 {ESF_MATERIAL!r} 的有效网格；"
            f"Box A 中现有材料: {available}"
        )

    print(
        f"  区域 : Box A x=[{BOX_A_BOUNDS[0]}, {BOX_A_BOUNDS[1]}] m, "
        f"z=[{BOX_A_BOUNDS[2]}, {BOX_A_BOUNDS[3]}] m"
    )
    print(f"  材料 : {ESF_MATERIAL}")
    print(f"  网格 : {n_region} 个")
    print(f"  总体积: {volumes[region_mask].sum():.6e} m3")

    selection_report = {
        "material_label": ESF_MATERIAL,
        "matching_mesh_cells_all_domain": int(esf_mask.sum()),
        "selected_active_cells_in_box_a": n_region,
        "selected_volume_m3": float(volumes[region_mask].sum()),
        "box_a_bounds_m": {
            "x_min": BOX_A_BOUNDS[0],
            "x_max": BOX_A_BOUNDS[1],
            "z_min": BOX_A_BOUNDS[2],
            "z_max": BOX_A_BOUNDS[3],
        },
        "selection_rule": "active cell AND Box A bounds AND exact MESH material label ROESF",
    }
    selection_path = output_dir / "BoxA_upper_ESF_selection_report.json"
    with selection_path.open("w", encoding="utf-8") as stream:
        json.dump(selection_report, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(f"  selection report: {selection_path}")

    flowout_balance = (
        base.parse_flowout_co2_balance(flowout_path) if flowout_path else {}
    )
    aqueous_density_by_time, free_phase_factor_by_time = (
        base.build_mass_balance_corrections(
            data_list, volumes, porosities, active_mask, flowout_balance
        )
    )
    times_h, dissolved_g, free_g = base.compute_co2_mass(
        data_list,
        volumes,
        porosities,
        region_mask,
        aqueous_density_by_time,
        free_phase_factor_by_time,
    )

    plot_total_mass(times_h, dissolved_g, free_g, output_dir)
    base.plot_single(
        times_h,
        dissolved_g,
        ylabel=r"Dissolved CO$_2$ Mass (g)",
        title=f"Dissolved CO$_2$ in {FIGURE_REGION}",
        output_dir=output_dir,
        basename=f"{REGION_NAME}_dissolved_CO2",
        color="#2166AC",
        marker="s",
    )
    base.plot_single(
        times_h,
        free_g,
        ylabel=r"Free-phase CO$_2$ Mass (g)",
        title=f"Gaseous CO$_2$ in {FIGURE_REGION}",
        output_dir=output_dir,
        basename=f"{REGION_NAME}_freephase_CO2",
        color="#1B7837",
        marker="s",
    )
    write_csv(output_dir, times_h, dissolved_g, free_g)

    total_g = dissolved_g + free_g
    print(f"  最终时间: {times_h[-1]:.4g} h")
    print(f"  最终溶解相 CO2: {dissolved_g[-1]:.6g} g")
    print(f"  最终自由相 CO2: {free_g[-1]:.6g} g")
    print(f"  最终总 CO2    : {total_g[-1]:.6g} g")
    print(f"完成，结果保存在: {output_dir}")
    print("=" * 68)


if __name__ == "__main__":
    main()
