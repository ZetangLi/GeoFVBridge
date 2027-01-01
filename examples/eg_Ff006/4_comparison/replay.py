"""Rebuild six FluidFlower comparisons in a new directory. No solver invocation."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New working directory outside the case")
    parser.add_argument("--from-flow", action="store_true", help="Recalculate mass from the two LFS outputs")
    args = parser.parse_args()
    src = Path(__file__).resolve().parent
    case = src.parent
    dest = args.output.resolve()
    if dest.is_relative_to(case):
        parser.error("Choose a new directory outside eg_Ff006")
    if os.name != "nt":
        parser.error("This replay uses the Windows GDI renderer. Use check_tables.py for portable checks.")
    names = ["mass_evolution_summary.csv", "BoxA_upper_ESF_mass_evolution.csv"]
    inputs = [case / "3_run" / name for name in
              ("GeoFVBridge_Extract/flow_all_times.dat", "MESH", "flow.inp", "flow.out")]
    for p in (inputs if args.from_flow else [src/"simulation_data"/n for n in names]):
        if not p.is_file() or p.stat().st_size < 150:
            parser.error(f"Missing or unexpanded input {p}. For LFS pointers run git lfs pull.")
    dest.mkdir(parents=True, exist_ok=False)
    cmp = dest / "4_comparison"
    for d in ("config", "reference_data", "scripts"):
        shutil.copytree(src/d, cmp/d, ignore=shutil.ignore_patterns("__pycache__"))
    sim = cmp / "simulation_data"
    sim.mkdir()
    env = dict(os.environ, MPLBACKEND="Agg", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    def run(script, *args):
        subprocess.run([sys.executable, str(cmp/"scripts"/script), *map(str, args)],
                       check=True, env=env, cwd=dest)
    if args.from_flow:
        for f in ("plot_mass_evolution.py", "plot_boxA_upper_ESF_mass_evolution.py"):
            run("mass_evolution/"+f, *inputs, sim)
    else:
        for n in names:
            shutil.copyfile(src/"simulation_data"/n, sim/n)
    run("comparison/plot_comparisons.py", "--config", cmp/"config/comparison_config.json",
        "--project-root", dest, "--renderer", "native")
    report = json.loads((cmp/"validation_report.json").read_text(encoding="utf-8"))
    for key, value in {"status":"pass", "png_count":6, "pdf_count":6, "comparison_plot_rows":4161}.items():
        if report.get(key) != value:
            raise ValueError(f"{key} differs from archived report: {report.get(key)}")
    print("PASS", cmp/"validation_report.json")

if __name__ == "__main__":
    main()
