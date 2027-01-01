"""Check archived manuscript tables using only the Python standard library."""
import argparse
import csv
import gzip
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median

BASE = Path(__file__).resolve().parent
DEFAULT = BASE.parent / "examples/eg_Ff006/4_comparison/data/comparison_plot_data_long.csv"

def read(file):
    with file.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))

def check(actual, expected, name):
    if actual != expected:
        raise ValueError(f"{name}: obtained {actual}, expected {expected}")

def value_at_72(points):
    points = sorted(points)
    if len(set(x for x, _ in points)) != len(points):
        raise ValueError("Duplicate times")
    for (left, a), (right, b) in zip(points, points[1:]):
        if left <= 72 <= right:
            return a + (b-a)*(72-left)/(right-left)
    raise ValueError("72 h is outside the curve")

def inventories(file):
    panels = {
        "bench_domain_total_vs_fig13": "8.568 8.441 5.113 9.438 +0.127",
        "bench_boxa_free_vs_fig16_total_gas": "1.394 0.637 0.000 2.290 +0.757",
        "bench_boxa_dissolved_vs_fig16": "2.610 2.569 0.072 5.641 +0.042",
        "bench_boxa_esf_total_vs_fig16_seal": "0.952 0.469 0.007 1.563 +0.483",
    }
    rows = read(file)
    check(len(rows), 4161, "comparison data")
    for panel, expected in panels.items():
        curves = defaultdict(list)
        sim = []
        for row in rows:
            if row["figure_id"] != panel:
                continue
            t, mass = float(row["time_h"]), float(row["mass_g"])
            if row["role"] == "reference":
                curves[row["series"]].append((t, mass))
            elif row["role"] == "simulation" and t == 72:
                sim.append(mass)
        check((len(curves),len(sim)), (9,1), panel)
        ref = [value_at_72(pts) for pts in curves.values()]
        m = median(ref)
        result = f"{sim[0]:.3f} {m:.3f} {min(ref):.3f} {max(ref):.3f} {sim[0]-m:+.3f}"
        check(result, expected, panel)
        print("Table 9", panel, result)

def table5():
    """Reconstruct Table 5, including the predeclared screening of all attempts."""
    folder = BASE / "bench"
    inputs = json.loads((folder/"inputs.json").read_text(encoding="utf-8"))
    env = json.loads((folder/"environment.json").read_text(encoding="utf-8"))
    attempts = read(folder/"attempts.csv")
    runs = read(folder/"raw.csv")
    summaries = read(folder/"summary.csv")
    printed = read(folder/"table5.csv")
    check((len(attempts),len(runs),len(summaries),len(printed)), (28,21,7,7), "Table 5 counts")
    kept = []
    counters = defaultdict(int)
    for r in attempts:
        i = int(r["sequence"])
        counters[i] += 1
        case = r["case"]
        check((int(r["attempt"]), int(r["round"]), case),
              (counters[i], (i-1)//7+1, sum(env["order"],[])[i-1]), "attempt order")
        check(int(r["core"]),env["core"],"CPU affinity")
        check(r["sha"],inputs[case]["sha"],"MSH 2.2 hash")
        for key in ["points","cells","faces","connections","boundaries","sources","dimension","warnings"]:
            check(int(r[key]),inputs[case]["reference"][key],case+" "+key)
        check((r["valid"],r["readback_ok"],int(r["errors"])),("True","True",0),"validation")
        total = float(r["total_s"])
        check(math.isclose(float(r["read_convert_s"])+float(r["write_s"]),total),True,"elapsed time")
        fraction = float(r["process_cpu_s"])/total
        check(math.isclose(fraction,float(r["cpu_fraction"])),True,"CPU fraction")
        check(float(r["pre_cpu_pct"])<=env["pre_max"] and
              float(r["pre_pair_pct"])<=env["pre_pair_max"] and
              float(r["pre_mem_MiB"])>=env["pre_mem_min_MiB"],True,"launch conditions")
        ok = (fraction>=env["min_cpu"] and float(r["system_busy_pct"])<=env["max_busy"]
              and r["plugged"]=="True")
        check(r["accepted"],str(ok),"load criteria")
        if ok:
            kept.append(r)
    check([int(r["sequence"]) for r in kept],list(range(1,22)),"one accepted attempt per slot")
    check(runs,kept,"accepted records")
    expected = {
        "Ff006": ("FluidFlower","0.98 (0.95–1.28)","76.7"),
        "eg3d004": ("Three zones","7.65 (7.64–9.86)","143.7"),
        "cube10": ("Cube 10","2.08 (2.01–3.01)","79.0"),
        "cube16": ("Cube 16","8.52 (8.47–11.50)","152.0"),
        "cube24": ("Cube 24","29.74 (28.96–33.16)","367.4"),
        "cube32": ("Cube 32","69.13 (68.56–72.38)","803.2"),
        "FORGE": ("FORGE","141.99 (141.83–147.57)","1606.9"),
    }
    for case, summary, row in zip(expected,summaries,printed):
        sub = [r for r in runs if r["case"]==case]
        check((len(sub),int(summary["n"]),summary["case"]),(3,3,case),"case")
        for key in ("cells","faces","connections","points","boundaries","errors","warnings"):
            check(summary[key],sub[0][key],case+" "+key)
        for col,key in [("Cells","cells"),("Faces","faces"),("Pairs","connections")]:
            check(row[col],summary[key],col)
        for key in ("read_convert_s","write_s","total_s","peak_MiB","readback_s"):
            values = [float(v[key]) for v in sub]
            for fn in (median,min,max):
                check(fn(values),float(summary[key+"_"+fn.__name__]),case+" "+key)
        times = [float(r["total_s"]) for r in sub]
        peak = median(float(r["peak_MiB"]) for r in sub)
        cell = f"{median(times):.2f} ({min(times):.2f}–{max(times):.2f})"
        check((row["Mesh"],cell,f"{peak:.1f}"),expected[case],case+" printed values")
        check((row["Total (s)"],row["Peak (MiB)"]),(cell,f"{peak:.1f}"),"table5.csv")
        print("Table 5",row["Mesh"],row["Cells"],cell,f"{peak:,.1f} MiB")
    print("Table 5: 28 attempts, 21 accepted, 7 meshes, all readbacks passed")


def archived():
    metrics = {"cell_measure", "cell_centroid", "face_measure"}
    errors = [r for r in read(BASE/"geometry/errors.csv") if r["generation"]=="revision"
              and r["stage"]=="native" and r["metric"] in metrics]
    check(len(errors), 9, "Table 4")
    for r in errors:
        check(int(r["failed"]), 0, r["case"]+" "+r["metric"])
        print("Table 4", r["case"], r["metric"], r["N"], r["max_abs"], r["max_rel"])
    table5()
    meshes = {r["case"]:r for r in read(BASE/"aperture/mesh_trials.csv")}
    published = {"h20_b1m":"95479 3.09 1.15", "h20_b100mm":"95611 50.94 18.92",
                 "h20_b10mm":"95636 69.40 25.80", "h20_b1mm":"95812 73.44 27.29",
                 "a20":"95736 77.82 28.95", "a11":"307845 79.58 29.50",
                 "f085":"404156 34.63 13.63"}
    for key, expected in published.items():
        r = meshes[key]
        pct = [100*int(r[p+"_q_low"])/int(r[p+"_count"]) for p in ("fracture_internal","all")]
        value = f"{r['input_tets']} {pct[0]:.2f} {pct[1]:.2f}"
        check(value,expected,key)
        print("Section 5.6" if key=="f085" else "Table C.1",key,value)
    forge = BASE/"forge"
    check([len(read(forge/("FORGE_"+k+".csv"))) for k in ("fractures","pairs","triples")],
          [15,32,22], "FORGE counts")
    timing = read(forge/"timing.csv")
    forge_runs = [r for r in read(BASE/"bench/raw.csv") if r["case"] == "FORGE"]
    check(len(timing), 3, "FORGE timings")
    with gzip.open(forge/"f085-2.2.msh.gz", "rb") as file:
        msh_hash = hashlib.file_digest(file, "sha256").hexdigest()
    for r, raw in zip(timing, forge_runs):
        check(r["source_MSH_SHA256"], meshes["f085"]["input_sha256"], "FORGE source mesh")
        check(r["MSH_SHA256"], msh_hash, "FORGE ASCII mesh")
        check(msh_hash, raw["sha"], "timed input hash")
        for col, source in [("run","round"), ("read_and_convert_s","read_convert_s"),
                            ("total_s","total_s"), ("write_s","write_s"),
                            ("peak_working_set_MiB","peak_MiB"),
                            ("independent_read_s","readback_s"), ("valid","readback_ok")]:
            check(r[col], raw[source], "FORGE " + col)
    series = {float(r["time_h"]): r for r in read(forge/"timeline.csv")}
    check(int(series[72]["step"]),29,"FORGE step")
    for h,ref in [(6,13.57),(24,48.73),(72,91.17)]:
        check(round(float(series[h]["fracture_volume_pct_ge_0p1wt"]),2),ref,"FORGE")
    print("FORGE counts, timing and transport summaries OK")

if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--curves", type=Path, default=DEFAULT)
    args = p.parse_args()
    archived()
    inventories(args.curves)
    print("PASS")
