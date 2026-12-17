"""
plot_mass_evolution.py
=====================
从 TOUGH/ECO2M 模拟输出计算并绘制 CO2 质量随时间演化图。

ECO2M CO2 质量计算:
  溶解CO2质量 = V_cell × φ × S_aq × ρ_aq × X_CO2aq  (kg → g)
  自由相CO2质量 = V_cell × φ × (S_liq × ρ_liq + S_gas × ρ_gas)  (kg → g)

说明:
  DLIQ/DGAS 是 ECO2M 输出中的 CO2-rich liquid/gas phase 密度，
  不能把 DLIQ 当作 aqueous phase 密度来计算溶解 CO2。
  本脚本优先读取 flow.out 的 ECO2M 系统质量平衡来校准 ρ_aq，
  使全域 CO2 总量与 BALANCES FOR ENTIRE SYSTEM 保持一致。

Box 定义:
  BoxA: x ∈ [1.1, 2.8] m, z ∈ [0.0, 0.6] m
  BoxB: x ∈ [0.0, 1.1] m, z ∈ [0.6, 1.2] m
  BoxC: x ∈ [1.1, 2.6] m, z ∈ [0.1, 0.4] m
"""

import csv
import re
import os
import sys
from pathlib import Path
from tkinter import Tk, filedialog

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib as mpl
from matplotlib.lines import Line2D

# ============================================================
# 0. 路径配置 (将在 main() 中通过交互式对话框或命令行参数指定)
# ============================================================
FLOW_FILE = ""
MESH_FILE = ""
OUTPUT_DIR = ""

# 默认材料孔隙度 (若未提供/解析到 inp 文件，则作为备用)
DEFAULT_POROSITY_MAP = {
    "Water": 0.44,
    "RockG": 0.46,
    "RockF": 0.43,
    "RockE": 0.45,
    "RockD": 0.44,
    "RockC": 0.43,
    "RoESF": 0.44,
    "ROESF": 0.44,
    "BARRI": 0.44,
}

POROSITY_MAP = DEFAULT_POROSITY_MAP.copy()

# Box 定义 (x_min, x_max, z_min, z_max)
BOXES = {
    "BoxA": (1.1, 2.8, 0.0, 0.6),
    "BoxB": (0.0, 1.1, 0.6, 1.2),
    "BoxC": (1.1, 2.6, 0.1, 0.4),
}

BOX_DISPLAY_NAMES = {
    "BoxA": "Box A",
    "BoxB": "Box B",
    "BoxC": "Box C",
}


# ============================================================
# 1. SCI 期刊样式 (Computers & Geosciences)
# ============================================================
def configure_sci_style():
    mpl.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
        "font.size": 10,
        "axes.titlesize": 11,
        "axes.labelsize": 11,
        "xtick.labelsize": 10,
        "ytick.labelsize": 10,
        "legend.fontsize": 9,
        "figure.dpi": 150,
        "savefig.dpi": 600,
        "savefig.bbox": "tight",
        "axes.linewidth": 1.0,
        "axes.grid": False,
        "axes.spines.top": True,
        "axes.spines.right": True,
        "xtick.direction": "in",
        "ytick.direction": "in",
        "xtick.top": True,
        "ytick.right": True,
        "xtick.major.width": 0.8,
        "ytick.major.width": 0.8,
        "xtick.major.size": 4,
        "ytick.major.size": 4,
        "xtick.minor.visible": True,
        "ytick.minor.visible": True,
        "xtick.minor.width": 0.5,
        "ytick.minor.width": 0.5,
        "xtick.minor.size": 2,
        "ytick.minor.size": 2,
        "text.usetex": False,
        "mathtext.default": "regular",
        "mathtext.fontset": "dejavusans",
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    })


# ============================================================
# 1.5 动态解析 INP 中的材料孔隙度
# ============================================================
def parse_inp_porosities(inp_filepath):
    """
    解析 TOUGH 输入文件 (*.inp) 中的 ROCKS 块，动态提取材料名称和孔隙度。
    """
    porosity_map = {}
    try:
        with open(inp_filepath, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
    except Exception as e:
        print(f"  [警告] 读取 inp 文件时出错: {e}")
        return porosity_map

    in_rocks = False
    for line in lines:
        if line.startswith("ROCKS"):
            in_rocks = True
            continue
        if not in_rocks:
            continue
        # ROCKS 块结束标识：以其他大写 5 字符命令块加 ---- 开头，或者空白行
        if re.match(r"^[A-Z]{5}----", line) or line.strip() == "":
            break
        
        # 提取材料名称 (前 5 个字符)
        name = line[0:5].strip()
        # TOUGH 格式中，如果前 5 个字符非空，则为新材料的定义行
        if name and not line.startswith(" "):
            try:
                # 孔隙度位于第 20-30 列
                poro_str = line[20:30].strip()
                poro = float(poro_str)
                porosity_map[name] = poro
            except (ValueError, IndexError):
                pass
    return porosity_map


# ============================================================
# 2. 解析 MESH 文件 → 体积, 材料, 坐标
# ============================================================
def parse_mesh(filepath):
    """
    解析 TOUGH MESH ELEME 块 (固定格式 80 列).
    col 0-4:   网格名
    col 15-19: 材料名
    col 20-29: 体积 (m³)
    col 50-59: X 坐标
    col 60-69: Y 坐标
    col 70-79: Z 坐标

    返回 names, materials, volumes, x_coords, y_coords, z_coords
    """
    names = []
    materials = []
    volumes = []
    x_coords = []
    y_coords = []
    z_coords = []

    with open(filepath, "r") as f:
        lines = f.readlines()

    in_eleme = False
    for line in lines:
        raw = line.rstrip("\r\n")
        if raw.startswith("ELEME"):
            in_eleme = True
            continue
        if not in_eleme:
            continue
        if len(raw.strip()) == 0 or raw.startswith("CONNE"):
            break

        if len(raw) < 30:
            continue

        name = raw[0:5].strip()
        mat = raw[15:20].strip()

        try:
            vol = float(raw[20:30].strip())
        except (ValueError, IndexError):
            continue

        # 坐标
        try:
            xc = float(raw[50:60].strip())
            yc = float(raw[60:70].strip())
            zc = float(raw[70:80].strip())
        except (ValueError, IndexError):
            xc, yc, zc = 0.0, 0.0, 0.0

        names.append(name)
        materials.append(mat)
        volumes.append(vol)
        x_coords.append(xc)
        y_coords.append(yc)
        z_coords.append(zc)

    return (names,
            materials,
            np.array(volumes),
            np.array(x_coords),
            np.array(y_coords),
            np.array(z_coords))


def assign_porosity(materials, porosity_map):
    """根据材料名分配孔隙度."""
    porosities = np.zeros(len(materials))
    for i, mat in enumerate(materials):
        porosities[i] = porosity_map.get(mat, 0.44)
    return porosities


# ============================================================
# 3. 解析 Tecplot 数据
# ============================================================
def parse_tecplot_alltimes(filepath):
    print(f"  正在读取: {filepath}")
    with open(filepath, "r") as f:
        lines = f.readlines()

    var_line = lines[1].strip()
    var_names = var_line.replace("VARIABLES", "").replace("=", "").strip()
    var_names = var_names.strip('"')
    var_names = [v.strip().strip('"') for v in var_names.split('" "')]
    var_names = [v.strip('"') for v in var_names]

    zone_indices = [i for i, line in enumerate(lines)
                    if line.strip().startswith("ZONE")]

    results = []
    for zi in zone_indices:
        zone_line = lines[zi].strip()
        time_match = re.search(r"Time=([\d.]+)s", zone_line)
        time_seconds = float(time_match.group(1)) if time_match else 0.0
        n_match = re.search(r"I\s*=\s*(\d+)", zone_line)
        n_nodes = int(n_match.group(1)) if n_match else 0

        data_start = zi + 1
        raw = np.loadtxt(lines[data_start:data_start + n_nodes],
                         max_rows=n_nodes)
        data = {}
        for j, name in enumerate(var_names):
            if j < raw.shape[1]:
                data[name] = raw[:, j]

        results.append({
            "time_seconds": time_seconds,
            "time_hours": time_seconds / 3600.0,
            "data": data,
            "n_nodes": n_nodes,
        })

    print(f"  共解析 {len(results)} 个时间步, 每步 {results[0]['n_nodes']} 节点")
    return results


# ============================================================
# 4. 匹配 MESH 与 flow 数据
# ============================================================
def match_mesh_to_flow(mesh_names, mesh_x, mesh_z, flow_x, flow_z):
    """
    MESH 中可能包含边界网格 (INC) 等不在 flow 数据中的网格。
    通过坐标匹配找到 flow 数据中每个节点对应的 MESH 索引。
    """
    n_flow = len(flow_x)
    n_mesh = len(mesh_x)

    # 构建 MESH 坐标 KD-tree 用于快速匹配
    from scipy.spatial import cKDTree
    mesh_coords = np.column_stack([mesh_x, mesh_z])
    flow_coords = np.column_stack([flow_x, flow_z])

    tree = cKDTree(mesh_coords)
    distances, indices = tree.query(flow_coords)

    # 检查匹配质量
    max_dist = distances.max()
    mean_dist = distances.mean()
    print(f"  坐标匹配: max_dist={max_dist:.6e}, mean_dist={mean_dist:.6e}")

    return indices


# ============================================================
# 5. 计算 CO2 质量
# ============================================================
def _time_key(time_hours):
    """Return a stable key for matching output times."""
    return round(float(time_hours), 6)


def parse_flowout_co2_balance(flowout_filepath):
    """Parse ECO2M system CO2 balance from flow.out, in grams."""
    balance = {}
    if not flowout_filepath or not Path(flowout_filepath).is_file():
        return balance

    with open(flowout_filepath, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    number_re = re.compile(r"[-+]?\d+\.\d+E[-+]?\d+")

    def co2_from_marker(line, marker):
        if marker not in line:
            return None
        part = line.split(marker, 1)[1]
        nums = number_re.findall(part)
        if len(nums) < 3:
            return None
        return float(nums[2]) * 1000.0

    for i, line in enumerate(lines):
        if "BALANCES FOR ENTIRE SYSTEM" not in line:
            continue

        row = {"aqueous_g": 0.0, "liquid_g": 0.0, "gas_g": 0.0, "total_g": 0.0}
        for j in range(i, min(i + 30, len(lines))):
            current = lines[j]
            value = co2_from_marker(current, "AQ. PHASE")
            if value is not None:
                row["aqueous_g"] = value
                continue
            value = co2_from_marker(current, "LIQUID")
            if value is not None:
                row["liquid_g"] = value
                continue
            value = co2_from_marker(current, "GAS        *")
            if value is not None:
                row["gas_g"] = value
                continue
            value = co2_from_marker(current, "TOTAL")
            if value is not None:
                row["total_g"] = value

        time_seconds = None
        for j in range(i, min(i + 90, len(lines))):
            match = re.search(r"THE TIME IS\s+([0-9.E+-]+)\s+DAYS", lines[j])
            if match:
                time_seconds = float(match.group(1)) * 86400.0
                break
            match = re.search(r"THE TIME IS\s+([0-9.E+-]+)\s+SECONDS", lines[j])
            if match:
                time_seconds = float(match.group(1))
                break

        if time_seconds is not None:
            balance[_time_key(time_seconds / 3600.0)] = row

    return balance



def _lookup_flowout_balance(flowout_balance, time_hours, tolerance_hours=1.0e-2):
    """Match flow.out balances to Tecplot output times with a small tolerance."""
    key = _time_key(time_hours)
    if key in flowout_balance:
        return flowout_balance[key]
    if not flowout_balance:
        return None
    nearest_key = min(flowout_balance, key=lambda candidate: abs(candidate - time_hours))
    if abs(nearest_key - time_hours) <= tolerance_hours:
        return flowout_balance[nearest_key]
    return None

def build_mass_balance_corrections(data_list, volumes, porosities, active_mask,
                                   flowout_balance, default_aqueous_density=1000.0):
    """Infer time-dependent ECO2M aqueous density/free-phase correction from flow.out."""
    active_mask = np.asarray(active_mask, dtype=bool)
    vol = volumes[active_mask]
    phi = porosities[active_mask]
    aqueous_density_by_time = {}
    free_phase_factor_by_time = {}

    for ts in data_list:
        data = ts["data"]
        key = _time_key(ts["time_hours"])
        sgas = data["SGAS"][active_mask]
        sliq = data["SLIQ"][active_mask] if "SLIQ" in data else np.zeros_like(sgas)
        saq = data["SAQ"][active_mask] if "SAQ" in data else (1.0 - sgas - sliq)
        xco2aq = data["XCO2AQ"][active_mask]
        dliq = data["DLIQ"][active_mask]
        dgas = data["DGAS"][active_mask]

        rho_aq = default_aqueous_density
        free_factor = 1.0
        balance = _lookup_flowout_balance(flowout_balance, ts["time_hours"])
        if balance:
            aqueous_denominator = np.sum(vol * phi * saq * xco2aq)
            if aqueous_denominator > 0.0:
                inferred_rho = (balance["aqueous_g"] / 1000.0) / aqueous_denominator
                if 500.0 <= inferred_rho <= 1500.0:
                    rho_aq = inferred_rho

            free_denominator = np.sum(vol * phi * (sliq * dliq + sgas * dgas))
            free_target_kg = (balance["liquid_g"] + balance["gas_g"]) / 1000.0
            if free_denominator > 0.0 and free_target_kg >= 0.0:
                free_factor = free_target_kg / free_denominator

        aqueous_density_by_time[key] = rho_aq
        free_phase_factor_by_time[key] = free_factor

    return aqueous_density_by_time, free_phase_factor_by_time


def compute_co2_mass(data_list, volumes, porosities, mask=None,
                     aqueous_density_by_time=None, free_phase_factor_by_time=None,
                     default_aqueous_density=1000.0, return_details=False):
    """
    Compute dissolved and free-phase CO2 mass for each time step (g).

    ECO2M mass form:
      dissolved CO2 = V * phi * SAQ * rho_aq * XCO2AQ
      free CO2      = V * phi * (SLIQ * rho_liq + SGAS * rho_gas)

    DLIQ/DGAS are CO2-rich liquid/gas densities. They are not aqueous density.
    """
    if mask is None:
        mask = np.ones(len(volumes), dtype=bool)
    else:
        mask = np.asarray(mask, dtype=bool)
    if aqueous_density_by_time is None:
        aqueous_density_by_time = {}
    if free_phase_factor_by_time is None:
        free_phase_factor_by_time = {}

    vol = volumes[mask]
    phi = porosities[mask]

    times_h = []
    dissolved_mass_g = []
    gas_mass_g = []
    aqueous_density_used = []
    free_phase_factor_used = []

    for ts in data_list:
        data = ts["data"]
        key = _time_key(ts["time_hours"])
        sgas = data["SGAS"][mask]
        sliq = data["SLIQ"][mask] if "SLIQ" in data else np.zeros_like(sgas)
        saq = data["SAQ"][mask] if "SAQ" in data else (1.0 - sgas - sliq)
        xco2aq = data["XCO2AQ"][mask]
        dliq = data["DLIQ"][mask]
        dgas = data["DGAS"][mask]
        rho_aq = aqueous_density_by_time.get(key, default_aqueous_density)
        free_factor = free_phase_factor_by_time.get(key, 1.0)

        m_dis = np.sum(vol * phi * saq * rho_aq * xco2aq)
        m_free = np.sum(vol * phi * free_factor * (sliq * dliq + sgas * dgas))

        times_h.append(ts["time_hours"])
        dissolved_mass_g.append(m_dis * 1000.0)
        gas_mass_g.append(m_free * 1000.0)
        aqueous_density_used.append(rho_aq)
        free_phase_factor_used.append(free_factor)

    result = (np.array(times_h), np.array(dissolved_mass_g), np.array(gas_mass_g))
    if return_details:
        return result + (np.array(aqueous_density_used), np.array(free_phase_factor_used))
    return result
# ============================================================
# 6. 空间 mask
# ============================================================
def make_box_mask(x, z, box_bounds):
    xmin, xmax, zmin, zmax = box_bounds
    return (x >= xmin) & (x <= xmax) & (z >= zmin) & (z <= zmax)


# ============================================================
# 7. 绘图函数
# ============================================================
def save_fig(fig, output_dir, basename):
    os.makedirs(output_dir, exist_ok=True)
    for ext in ("pdf", "png"):
        path = os.path.join(output_dir, f"{basename}.{ext}")
        fig.savefig(path, format=ext, dpi=600, bbox_inches="tight")
    plt.close(fig)
    print(f"  已保存: {basename}.pdf + {basename}.png")


def nice_axis_upper(value, target_ticks=5):
    """Return a rounded y-axis upper bound and ticks that include it."""
    if not np.isfinite(value) or value <= 0:
        upper = 0.1
        return upper, np.linspace(0.0, upper, target_ticks + 1)

    raw_step = value / target_ticks
    magnitude = 10 ** np.floor(np.log10(raw_step))
    residual = raw_step / magnitude

    if residual <= 1:
        step = 1 * magnitude
    elif residual <= 2:
        step = 2 * magnitude
    elif residual <= 2.5:
        step = 2.5 * magnitude
    elif residual <= 5:
        step = 5 * magnitude
    else:
        step = 10 * magnitude

    upper = np.ceil(value / step) * step
    ticks = np.arange(0.0, upper + 0.5 * step, step)
    return upper, ticks


def set_y_axis_with_top_tick(ax, *series):
    """Set y-axis from zero to a rounded top value shown as the last tick."""
    finite_values = []
    for values in series:
        arr = np.asarray(values, dtype=float)
        if arr.size:
            finite_values.extend(arr[np.isfinite(arr)])

    max_value = max(finite_values) if finite_values else 0.0
    upper, ticks = nice_axis_upper(max_value)
    ax.set_ylim(0.0, upper)
    ax.set_yticks(ticks)


def add_square_legend(ax, **legend_kwargs):
    """Draw compact hollow-square legend keys matching the data markers."""
    handles, labels = ax.get_legend_handles_labels()
    square_handles = []
    for handle in handles:
        color = handle.get_color() if hasattr(handle, "get_color") else "black"
        square_handles.append(
            Line2D(
                [0], [0],
                linestyle="None",
                marker="s",
                markersize=5.0,
                markerfacecolor="white",
                markeredgecolor=color,
                markeredgewidth=1.2,
            )
        )

    defaults = {
        "frameon": False,
        "fontsize": 9,
        "handlelength": 0.8,
        "handletextpad": 0.45,
    }
    defaults.update(legend_kwargs)
    return ax.legend(square_handles, labels, **defaults)

def plot_single(times_h, values_g, ylabel, title, output_dir, basename,
                color="#2166AC", marker="s"):
    fig, ax = plt.subplots(figsize=(5.5, 4.0))
    ax.plot(times_h, values_g, color=color, linewidth=1.8,
            marker=marker, markersize=4, markerfacecolor="white",
            markeredgewidth=1.2, markeredgecolor=color, zorder=3)
    ax.set_xlabel(r"Time (h)", fontsize=11, fontweight="bold")
    ax.set_ylabel(ylabel, fontsize=11, fontweight="bold")
    ax.set_title(title, fontsize=12, fontweight="bold", pad=8)
    ax.tick_params(axis="both", which="major", labelsize=10)
    ax.set_xlim(left=0)
    set_y_axis_with_top_tick(ax, values_g)
    save_fig(fig, output_dir, basename)


def plot_total(times_h, dissolved_g, gas_g, output_dir):
    """绘制全域总CO2质量 (溶解+气相)."""
    total = dissolved_g + gas_g
    fig, ax = plt.subplots(figsize=(5.5, 4.0))
    ax.plot(times_h, total, color="#D6604D", linewidth=1.8,
            marker="s", markersize=4, markerfacecolor="white",
            markeredgewidth=1.2, markeredgecolor="#D6604D", zorder=3,
            label="Total CO$_2$")
    ax.plot(times_h, dissolved_g, color="#2166AC", linewidth=1.4,
            linestyle="--", marker="s", markersize=4,
            markerfacecolor="white", markeredgewidth=1.2,
            markeredgecolor="#2166AC", zorder=2,
            label="Dissolved CO$_2$")
    ax.plot(times_h, gas_g, color="#1B7837", linewidth=1.4,
            linestyle="-.", marker="s", markersize=4,
            markerfacecolor="white", markeredgewidth=1.2,
            markeredgecolor="#1B7837", zorder=2,
            label="Gas-phase CO$_2$")
    ax.set_xlabel(r"Time (h)", fontsize=11, fontweight="bold")
    ax.set_ylabel(r"CO$_2$ Mass (g)", fontsize=11, fontweight="bold")
    ax.set_title("Total CO$_2$ in the Entire Domain",
                 fontsize=12, fontweight="bold", pad=8)
    add_square_legend(ax, loc="best")
    ax.set_xlim(left=0)
    set_y_axis_with_top_tick(ax, total, dissolved_g, gas_g)
    ax.tick_params(axis="both", which="major", labelsize=10)
    save_fig(fig, output_dir, "total_CO2_mass")


def plot_box_pair(times_h, dissolved_g, gas_g, box_name, output_dir):
    """绘制某个 Box 的溶解和气相 CO2 质量."""
    display_name = BOX_DISPLAY_NAMES.get(box_name, box_name)
    plot_single(
        times_h, dissolved_g,
        ylabel=r"Dissolved CO$_2$ Mass (g)",
        title=f"Dissolved CO$_2$ in {display_name}",
        output_dir=output_dir,
        basename=f"{box_name}_dissolved_CO2",
        color="#2166AC", marker="s",
    )
    plot_single(
        times_h, gas_g,
        ylabel=r"Gas-phase CO$_2$ Mass (g)",
        title=f"Gaseous CO$_2$ in {display_name}",
        output_dir=output_dir,
        basename=f"{box_name}_gasphase_CO2",
        color="#1B7837", marker="s",
    )




def print_region_summary(region_name, times_h, dissolved_g, gas_g):
    """Print peak dissolved CO2 mass and final mass for a region."""
    total_g = dissolved_g + gas_g
    dis_peak_idx = int(np.argmax(dissolved_g))
    total_peak_idx = int(np.argmax(total_g))
    print(f"    溶解峰值: {dissolved_g[dis_peak_idx]:.4f} g @ {times_h[dis_peak_idx]:.1f} h; "
          f"最终溶解: {dissolved_g[-1]:.4f} g")
    print(f"    总量峰值: {total_g[total_peak_idx]:.4f} g @ {times_h[total_peak_idx]:.1f} h; "
          f"最终总量: {total_g[-1]:.4f} g")


def write_mass_summary_csv(output_dir, region_results):
    """Write regional CO2 mass time series and increments to CSV."""
    os.makedirs(output_dir, exist_ok=True)
    csv_path = os.path.join(output_dir, "mass_evolution_summary.csv")
    header = [
        "region", "time_h", "dissolved_g", "gas_g", "total_g",
        "delta_dissolved_g", "delta_total_g",
        "aqueous_density_kg_m3", "free_phase_factor",
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        for result in region_results:
            region = result["region"]
            times_h = result["times_h"]
            dissolved_g = result["dissolved_g"]
            gas_g = result["gas_g"]
            total_g = dissolved_g + gas_g
            delta_dissolved_g = np.concatenate(([0.0], np.diff(dissolved_g)))
            delta_total_g = np.concatenate(([0.0], np.diff(total_g)))
            aqueous_density = result.get("aqueous_density_kg_m3", np.full(len(times_h), np.nan))
            free_phase_factor = result.get("free_phase_factor", np.full(len(times_h), np.nan))
            for i in range(len(times_h)):
                writer.writerow([
                    region,
                    f"{times_h[i]:.10g}",
                    f"{dissolved_g[i]:.10g}",
                    f"{gas_g[i]:.10g}",
                    f"{total_g[i]:.10g}",
                    f"{delta_dissolved_g[i]:.10g}",
                    f"{delta_total_g[i]:.10g}",
                    f"{aqueous_density[i]:.10g}",
                    f"{free_phase_factor[i]:.10g}",
                ])
    print(f"  已保存: {csv_path}")
# ============================================================
# 8. 主程序
# ============================================================
def main():
    global FLOW_FILE, MESH_FILE, OUTPUT_DIR

    # --- 文件选择与路径自动定位 ---
    flow_file_path = None
    mesh_file_path = None
    inp_file_path = None
    flowout_file_path = None
    output_dir_path = None

    if len(sys.argv) > 1:
        flow_file_path = Path(sys.argv[1])
        if len(sys.argv) > 2:
            mesh_file_path = Path(sys.argv[2])
        if len(sys.argv) > 3:
            inp_file_path = Path(sys.argv[3])
        if len(sys.argv) > 4:
            flowout_file_path = Path(sys.argv[4])
        if len(sys.argv) > 5:
            output_dir_path = Path(sys.argv[5])
    else:
        root = Tk()
        root.withdraw()
        root.attributes("-topmost", True)

        flow_file_path = filedialog.askopenfilename(
            title="Select Tecplot flow .dat file (e.g., flow_all_times.dat)",
            filetypes=[("Tecplot Data Files", "*.dat"), ("All Files", "*.*")],
        )
        if not flow_file_path:
            print("No flow data file selected. Exiting.")
            root.destroy()
            sys.exit(0)
        flow_file_path = Path(flow_file_path)

        # 自动定位 MESH 文件 (先找当前文件夹，再找上一级文件夹)
        possible_mesh_paths = [
            flow_file_path.parent / "MESH",
            flow_file_path.parent.parent / "MESH"
        ]
        for path in possible_mesh_paths:
            if path.is_file():
                mesh_file_path = path
                print(f"Auto-located MESH file at: {mesh_file_path}")
                break

        if not mesh_file_path:
            mesh_file_path = filedialog.askopenfilename(
                title="MESH file not auto-located. Please select MESH file manually",
                filetypes=[("MESH Files", "MESH*"), ("All Files", "*.*")],
            )
            if not mesh_file_path:
                print("No MESH file selected. Exiting.")
                root.destroy()
                sys.exit(0)
            mesh_file_path = Path(mesh_file_path)

        root.destroy()

    # 如果是通过命令行传参但未提供 MESH，则尝试自动寻找
    if flow_file_path and not mesh_file_path:
        possible_mesh_paths = [
            flow_file_path.parent / "MESH",
            flow_file_path.parent.parent / "MESH"
        ]
        for path in possible_mesh_paths:
            if path.is_file():
                mesh_file_path = path
                print(f"Auto-located MESH file at: {mesh_file_path}")
                break
        if not mesh_file_path:
            print("Error: MESH file could not be auto-located. Please provide it as the second argument.")
            sys.exit(1)

    FLOW_FILE = str(flow_file_path)
    MESH_FILE = str(mesh_file_path)
    OUTPUT_DIR = str(
        output_dir_path
        if output_dir_path is not None
        else flow_file_path.parent / "mass_evolution_SCI"
    )

    # Auto-locate ECO2M flow.out for mass-balance calibration.
    if not flowout_file_path:
        possible_flowout_paths = [
            flow_file_path.parent / "flow.out",
            flow_file_path.parent.parent / "flow.out",
        ]
        for path in possible_flowout_paths:
            if path.is_file():
                flowout_file_path = path
                print(f"Auto-located ECO2M output file at: {flowout_file_path}")
                break

    # --- 自动定位或提示选择 TOUGH 输入文件 (*.inp) 并提取动态孔隙度 ---
    if not inp_file_path:
        possible_inp_dirs = [flow_file_path.parent, flow_file_path.parent.parent]
        for d in possible_inp_dirs:
            if (d / "flow.inp").is_file():
                inp_file_path = d / "flow.inp"
                print(f"Auto-located TOUGH input file at: {inp_file_path}")
                break
            
            # 寻找任意 .inp 结尾的文件
            inp_files = list(d.glob("*.inp"))
            if inp_files:
                inp_file_path = inp_files[0]
                print(f"Auto-located TOUGH input file at: {inp_file_path}")
                break

    # 如果自动定位不到，且未提供命令行参数，则提示用户选择（可选）
    if not inp_file_path and len(sys.argv) == 1:
        root = Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected_inp = filedialog.askopenfilename(
            title="Select TOUGH input file (.inp) to load dynamic porosities (Optional)",
            filetypes=[("TOUGH Input Files", "*.inp"), ("All Files", "*.*")],
        )
        root.destroy()
        if selected_inp:
            inp_file_path = Path(selected_inp)

    # 动态解析并更新 POROSITY_MAP
    global POROSITY_MAP
    if inp_file_path and inp_file_path.is_file():
        parsed_poro = parse_inp_porosities(inp_file_path)
        if parsed_poro:
            POROSITY_MAP = parsed_poro
            print("  成功从 .inp 文件中加载动态材料孔隙度:")
            for mat, poro in sorted(POROSITY_MAP.items()):
                print(f"    {mat:6s}: φ = {poro}")
        else:
            print("  [提示] 未在 .inp 文件中解析到有效的 ROCKS 块，将使用默认孔隙度配置。")
    else:
        print("  [提示] 未提供或找到 .inp 文件，将使用默认孔隙度配置。")

    configure_sci_style()
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # --- 解析 MESH ---
    print("=" * 60)
    print("[1] 解析 MESH 文件...")
    mesh_names, mesh_mats, mesh_vols, mesh_x, mesh_y, mesh_z = \
        parse_mesh(MESH_FILE)
    mesh_poro = assign_porosity(mesh_mats, POROSITY_MAP)
    print(f"  MESH 网格总数: {len(mesh_names)}")

    # 材料统计
    from collections import Counter
    mat_counts = Counter(mesh_mats)
    for mat, cnt in sorted(mat_counts.items()):
        poro = POROSITY_MAP.get(mat, 0.44)
        print(f"    {mat:6s}: {cnt:5d} 个网格, φ = {poro}")

    # --- 解析 flow 数据 ---
    print("\n[2] 解析 Tecplot 流场数据...")
    data_list = parse_tecplot_alltimes(FLOW_FILE)
    n_flow = data_list[0]["n_nodes"]

    # --- 匹配 MESH → flow ---
    print("\n[3] 匹配 MESH 与 flow 数据...")
    flow_x = data_list[0]["data"]["X"]
    flow_z = data_list[0]["data"]["Z"]

    idx_map = match_mesh_to_flow(mesh_names, mesh_x, mesh_z, flow_x, flow_z)

    # 按 flow 顺序重排 MESH 属性
    volumes = mesh_vols[idx_map]
    porosities = mesh_poro[idx_map]

    # 排除边界网格 (TOUGH2 中体积 1e+50 的无限大边界)
    boundary_mask = volumes > 1e10
    active_mask = ~boundary_mask
    n_boundary = int(boundary_mask.sum())
    if n_boundary > 0:
        print(f"  排除 {n_boundary} 个边界网格 (vol > 1e10)")
    print(f"  flow 节点数: {n_flow}")
    print(f"  有效体积范围: [{volumes[active_mask].min():.6e}, "
          f"{volumes[active_mask].max():.6e}] m^3")
    print(f"  孔隙度范围: [{porosities[active_mask].min():.4f}, "
          f"{porosities[active_mask].max():.4f}]")

    # 使用 flow 数据中的坐标做空间筛选
    x = flow_x
    z = flow_z

    flowout_balance = {}
    if flowout_file_path and flowout_file_path.is_file():
        flowout_balance = parse_flowout_co2_balance(flowout_file_path)
        print(f"  ECO2M flow.out mass-balance rows: {len(flowout_balance)}")
    else:
        print("  [提示] 未找到 flow.out; aqueous density will use the default 1000 kg/m3.")
    aqueous_density_by_time, free_phase_factor_by_time = build_mass_balance_corrections(
        data_list, volumes, porosities, active_mask, flowout_balance)

    # --- 计算全域 CO2 质量 ---
    region_results = []
    print("\n[4] 计算全域 CO2 质量...")
    t_h, dis_all, gas_all, aq_rho_all, free_factor_all = compute_co2_mass(
        data_list, volumes, porosities, active_mask,
        aqueous_density_by_time, free_phase_factor_by_time, return_details=True)
    total_all = dis_all + gas_all
    region_results.append({
        "region": "All",
        "times_h": t_h,
        "dissolved_g": dis_all,
        "gas_g": gas_all,
        "aqueous_density_kg_m3": aq_rho_all,
        "free_phase_factor": free_factor_all,
    })
    print(f"  最终时间步 (t={t_h[-1]:.1f} h):")
    print(f"    溶解CO2 = {dis_all[-1]:.4f} g")
    print(f"    气相CO2 = {gas_all[-1]:.4f} g")
    print(f"    总CO2   = {total_all[-1]:.4f} g")
    print_region_summary("All", t_h, dis_all, gas_all)

    # --- 绘图 ---
    print(f"\n[5] 绘图 → {OUTPUT_DIR}")

    print("\n  全域总 CO2 质量...")
    plot_total(t_h, dis_all, gas_all, OUTPUT_DIR)

    for box_name, bounds in BOXES.items():
        box_mask = make_box_mask(x, z, bounds)
        mask = active_mask & box_mask
        n_in = mask.sum()
        print(f"\n  {box_name} (x=[{bounds[0]},{bounds[1]}], "
              f"z=[{bounds[2]},{bounds[3]}]): {n_in} 个网格")

        t_h, dis_box, gas_box, aq_rho_box, free_factor_box = compute_co2_mass(
            data_list, volumes, porosities, mask,
            aqueous_density_by_time, free_phase_factor_by_time, return_details=True)
        print(f"    最终: 溶解={dis_box[-1]:.4f} g, 气相={gas_box[-1]:.4f} g")
        print_region_summary(box_name, t_h, dis_box, gas_box)
        region_results.append({
            "region": box_name,
            "times_h": t_h,
            "dissolved_g": dis_box,
            "gas_g": gas_box,
            "aqueous_density_kg_m3": aq_rho_box,
            "free_phase_factor": free_factor_box,
        })

        plot_box_pair(t_h, dis_box, gas_box, box_name, OUTPUT_DIR)


    write_mass_summary_csv(OUTPUT_DIR, region_results)
    print(f"\n{'=' * 60}")
    print(f"全部完成! 图片保存至: {OUTPUT_DIR}")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()
