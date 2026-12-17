"""Check archived manuscript tables using only the Python standard library."""
import argparse
import csv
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
    for (l, a), (r, b) in zip(points, points[1:]):
        if l <= 72 <= r:
            return a + (b-a)*(72-l)/(r-l)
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

def archived():
    metrics = {"cell_measure", "cell_centroid", "face_measure"}
    errors = [r for r in read(BASE/"geometry/errors.csv") if r["generation"]=="revision"
              and r["stage"]=="native" and r["metric"] in metrics]
    check(len(errors), 9, "Table 4")
    for r in errors:
        check(int(r["failed"]), 0, r["case"]+" "+r["metric"])
        print("Table 4", r["case"], r["metric"], r["N"], r["max_abs"], r["max_rel"])
    runs = read(BASE/"bench/raw.csv")
    sums = read(BASE/"bench/summary.csv")
    check((len(runs),len(sums)), (18,6), "Table 5")
    for r in sums:
        case = r["case"]
        sub = [v for v in runs if v["case"] == case]
        check(len(sub),3,case)
        for key in ("total_s","peak_MiB"):
            values = [float(v[key]) for v in sub]
            for fn in (median,min,max):
                check(fn(values),float(r[key+"_"+fn.__name__]),case)
        print("Table 5", case, r["cells"], round(float(r["total_s_median"]),2),
              round(float(r["peak_MiB_median"]),1))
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
    check(len(timing),3,"FORGE timings")
    for r in timing:
        check(r["MSH_SHA256"], meshes["f085"]["input_sha256"],"FORGE mesh")
    for key,digits,expected in [("total_s",2,137.20),("peak_working_set_MiB",1,1610.6)]:
        check(round(median(float(r[key]) for r in timing),digits),expected,key)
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
