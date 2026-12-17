"""Windows benchmark. Fresh process per run. The results depend on the computer."""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
CASES = ["Ff006", "eg3d004", "cube10", "cube16", "cube24", "cube32"]

def worker(mesh, out):
    import geofvbridge as g
    import psutil

    proc = psutil.Process()
    opts = g.ConversionOptions(tolerance=1e-12)
    start = perf_counter()
    model = g.convert_source(mesh, gmsh_options=opts)
    middle = perf_counter()
    files = g.save_fv_dataset(model, out / "native.geofv.h5")
    stop = perf_counter()
    peak = proc.memory_info().peak_wset / 2**20
    stats = json.loads(files.summary.read_text(encoding="utf-8-sig"))
    if not model.report.valid:
        raise RuntimeError(model.report.as_dict())
    result = {k: stats[k] for k in ("cells", "faces", "connections")}
    result.update(version=g.__version__, core_s=middle-start, write_s=stop-middle,
                  total_s=stop-start, peak_MiB=peak, warnings=len(model.report.warnings))
    (out/"result.json").write_text(json.dumps(result), encoding="utf-8")

def main():
    from cube_mesh import cube
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cases", nargs="+", choices=CASES, default=["cube10"])
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if sys.platform != "win32" or args.runs < 1:
        p.error("Run on Windows with a positive run count.")
    writer = None
    with args.output.open("x", encoding="utf-8", newline="") as f:
        for case in args.cases:
            for n in range(1, args.runs+1):
                with tempfile.TemporaryDirectory() as temp:
                    wd = Path(temp)
                    if case.startswith("cube"):
                        mesh = wd/"input.msh"
                        cube(int(case[4:]), mesh)
                    else:
                        folder = "eg_Ff006" if case=="Ff006" else "eg_3d004"
                        mesh = ROOT/"examples"/folder/"1_msh"/(case+".msh")
                    subprocess.run([sys.executable, __file__, "_worker", mesh, wd], check=True)
                    r = json.loads((wd/"result.json").read_text(encoding="utf-8"))
                    subprocess.run([sys.executable, "-m", "geofvbridge", "validate",
                                    wd/"native.geofv.h5"], check=True, stdout=subprocess.DEVNULL)
                    row = dict(case=case, run=n, **r)
                    if writer is None:
                        writer=csv.DictWriter(f, fieldnames=list(row))
                        writer.writeheader()
                    writer.writerow(row)
                    f.flush()
                    print(case, n, r["cells"], r["total_s"])

if __name__ == "__main__":
    if sys.argv[1:2] == ["_worker"]:
        worker(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        main()
