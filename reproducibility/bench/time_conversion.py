"""Table 5. Check inputs anywhere or measure serial conversions on Windows."""

import argparse
import csv
import ctypes
import datetime
import gzip
import hashlib
import json
import math
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import psutil
from cube_mesh import cube

limits = [
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "BLIS_NUM_THREADS",
]
for k in limits:
    os.environ[k] = "1"

wd = Path(__file__).resolve().parent
ROOT = wd.parents[1]
pkg = ROOT / "src"
sys.path.insert(0, str(pkg))
inputs = json.loads((wd / "inputs.json").read_text("utf8"))
CORE = int(os.environ.get("GEO_BENCH_CORE", "6"))
PRE = 12.5
MAXAVG = 17.0
MINCPU = 0.94
MINMEM = 3400
orders = [
    ["cube10", "Ff006", "eg3d004", "cube16", "cube24", "cube32", "FORGE"],
    ["FORGE", "cube32", "cube24", "cube16", "eg3d004", "Ff006", "cube10"],
    ["eg3d004", "cube24", "cube32", "FORGE", "cube10", "cube16", "Ff006"],
]
assert all(set(o) == set(inputs) for o in orders)


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write(p, d):
    p.write_text(json.dumps(d, indent=2, ensure_ascii=False), "utf-8")


def get(p):
    return json.loads(p.read_text("utf8"))


def available():
    return psutil.virtual_memory().available / 2**20


def power():
    s = psutil.sensors_battery()
    return s is None or s.power_plugged


def coreinfo():
    buf = ctypes.create_string_buffer(16384)
    n = ctypes.c_ulong()
    assert ctypes.windll.kernel32.GetSystemCpuSetInformation(
        buf, len(buf), ctypes.byref(n), None, 0
    )
    i = 0
    v = {}
    while i < n.value:
        b = struct.unpack_from("IIIHBBBBBB", buf, i)
        v[b[4]] = [b[5], b[8]]
        i += b[0]
    return v


def bind():
    p = psutil.Process()
    p.cpu_affinity([CORE])
    assert p.cpu_affinity() == [CORE] and ctypes.windll.kernel32.GetCurrentProcessorNumber() == CORE
    return p


def gate(SIBLINGS):
    started = time.monotonic()
    count = 0
    while True:
        p = psutil.cpu_percent(3, percpu=True)
        idle = sum(p) / len(p)
        pair = sum(p[i] for i in SIBLINGS)
        mem = available()
        seconds = time.monotonic() - started
        if idle <= PRE and pair <= 15 and mem >= MINMEM and power():
            return {
                "pre_cpu_pct": round(idle, 2),
                "pre_pair_pct": round(pair, 2),
                "wait_s": round(seconds, 1),
                "pre_mem_MiB": round(mem),
            }
        count += 1
        if count == 1 or count % 20 == 0:
            print(
                now(),
                "waiting",
                round(seconds),
                round(idle, 1),
                "% pair",
                round(pair, 1),
                "available",
                round(mem),
                flush=True,
            )
        if seconds > 1200:
            raise RuntimeError("no low-load window in 20 min")


def work(key, out, path):
    proc = bind()
    import geofvbridge as g

    assert Path(g.__file__).is_relative_to(pkg) and g.__version__ == "1.1.2"
    mesh = out / (key + ".msh")
    if sha(mesh) != inputs[key]["sha"]:
        raise ValueError(f"{key}: input checksum mismatch")
    target = out / "native.geofv.h5"
    opt = g.ConversionOptions(tolerance=1e-12)
    av = available()
    ac = power()
    psutil.cpu_percent(None)
    dt = now()
    pc = time.process_time()
    t0 = time.perf_counter()
    m = g.convert_source(mesh, gmsh_options=opt)
    t1 = time.perf_counter()
    arts = g.save_fv_dataset(m, target)
    t2 = time.perf_counter()
    cpu = time.process_time() - pc
    dt2 = now()
    busy = psutil.cpu_percent(None)
    peak = proc.memory_info().peak_wset / (2**20)
    assert ctypes.windll.kernel32.GetCurrentProcessorNumber() == CORE
    expected = inputs[key]["reference"]
    values = dict(
        points=len(m.points),
        cells=len(m.cells),
        faces=len(m.faces),
        connections=len(m.connections),
        boundaries=len(m.boundaries),
        sources=len(m.sources),
        dimension=m.dimension,
        materials=dict(Counter(c.material for c in m.cells)),
        warnings=len(m.report.warnings),
    )
    assert m.report.valid and not m.report.errors
    for k, v in values.items():
        assert expected[k] == v, (key, k, expected[k], v)
    volume = math.fsum(c.measure for c in m.cells)
    assert math.isclose(volume, expected["measure_total"], rel_tol=1e-11, abs_tol=1e-13), (
        volume,
        expected["measure_total"],
    )
    kinds = dict(Counter(c.code for c in m.report.warnings))
    if key == "FORGE":
        assert kinds == {"poor_orthogonality": 108762}
    assert all(x.exists() and x.stat().st_size > 0 for x in (arts.hdf5, arts.summary, arts.vtu))
    result = dict(
        case=key,
        start=dt,
        end=dt2,
        core=CORE,
        total_s=t2 - t0,
        read_convert_s=t1 - t0,
        write_s=t2 - t1,
        process_cpu_s=cpu,
        cpu_fraction=cpu / (t2 - t0),
        system_busy_pct=busy,
        peak_MiB=peak,
        available_MiB=av,
        plugged=ac and power(),
        errors=len(m.report.errors),
        valid=m.report.valid,
        warning_types=kinds,
        measure=volume,
        boundary_counts=dict(Counter(b.name for b in m.boundaries)),
        sha=inputs[key]["sha"],
        **values,
    )
    write(path, result)
    print(
        now(),
        key,
        round(t2 - t0, 3),
        "s",
        round(peak, 1),
        "MiB",
        busy,
        "busy%",
        round(result["cpu_fraction"], 3),
        "cpu/wall",
        flush=True,
    )


def validate(key, out, path):
    bind()
    import geofvbridge as g

    r = get(path)
    t = time.perf_counter()
    report = g.validate_model(out / "native.geofv.h5")
    r["readback_s"] = time.perf_counter() - t
    assert (
        report.valid
        and not report.errors
        and dict(Counter(x.code for x in report.warnings)) == r["warning_types"]
    )
    r["readback_ok"] = True
    write(path, r)


def prepare(case, target):
    """Produce the exact bytes used for Table 5; never alter archived examples."""
    expected = inputs[case]
    if case.startswith("cube"):
        cube(int(case[4:]), target)
    elif case == "FORGE":
        with gzip.open(wd.parent / "forge/f085-2.2.msh.gz", "rb") as source:
            with target.open("xb") as out:
                shutil.copyfileobj(source, out)
    else:
        import meshio

        folder = "eg_Ff006" if case == "Ff006" else "eg_3d004"
        source = ROOT / "examples" / folder / "1_msh" / (case + ".msh")
        if sha(source) != expected["original_sha"]:
            raise ValueError(f"{case}: source checksum mismatch, check line endings")
        mesh = meshio.read(source)
        data = meshio.Mesh(
            mesh.points, mesh.cells, cell_data=mesh.cell_data, field_data=mesh.field_data
        )
        meshio.write(target, data, file_format="gmsh22", binary=False, float_fmt=".17g")
    if sha(target) != expected["sha"]:
        raise ValueError(f"{case}: timed input mismatch, check versions and line endings")
    return target


def repeat(args):
    import geofvbridge

    if geofvbridge.__version__ != "1.1.2":
        raise RuntimeError("Use the v1.1.2 source tree with the reproduction files.")
    core_map = coreinfo()
    if CORE not in core_map or CORE not in psutil.Process().cpu_affinity():
        raise ValueError("Choose an available logical CPU in the first processor group.")
    if core_map[CORE][1] != max(v[1] for v in core_map.values()):
        raise ValueError("Select a performance core with --core.")
    siblings = [k for k, v in core_map.items() if v[0] == core_map[CORE][0]]
    print(platform.platform(), "logical CPU", CORE, "siblings", siblings)
    print("Timings are specific to your system. The script may wait for lower load.")
    writer = None
    seq = 0
    with args.output.open("x", encoding="utf-8", newline="") as dest:
        for rnd in range(args.runs):
            for case in orders[rnd % len(orders)]:
                if case not in args.cases:
                    continue
                seq += 1
                for attempt in range(1, 6):
                    pre = gate(siblings)
                    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
                        folder = Path(tmp)
                        target = folder / (case + ".msh")
                        shutil.copyfile(args.prepared / target.name, target)
                        record = folder / "run.json"
                        for mode in ("work", "validate"):
                            if mode == "validate":
                                for _ in range(180):
                                    if available() > 2600:
                                        break
                                    time.sleep(2)
                                if available() < 2600:
                                    raise RuntimeError("Insufficient RAM for readback")
                            subprocess.run(
                                [
                                    sys.executable,
                                    "-B",
                                    "-X",
                                    "utf8",
                                    __file__,
                                    mode,
                                    case,
                                    tmp,
                                    str(record),
                                ],
                                check=True,
                            )
                        row = get(record)
                    ok = (
                        row["system_busy_pct"] <= MAXAVG
                        and row["cpu_fraction"] >= MINCPU
                        and row["plugged"]
                    )
                    row.update(sequence=seq, round=rnd + 1, attempt=attempt, accepted=ok, **pre)
                    if writer is None:
                        keys = ["sequence", "round", "attempt", "accepted"]
                        keys += [
                            k for k, v in row.items() if not isinstance(v, dict) and k not in keys
                        ]
                        writer = csv.DictWriter(dest, fieldnames=keys, extrasaction="ignore")
                        writer.writeheader()
                    writer.writerow(row)
                    dest.flush()
                    if ok:
                        break
                    time.sleep(8)
                else:
                    raise RuntimeError(f"{case}: five attempts outside the load window")


def main():
    if not __debug__:
        raise RuntimeError("Run without -O so that all validation checks remain enabled.")
    if sys.argv[1:2] in (["work"], ["validate"]):
        mode, key, out, path = sys.argv[1:]
        {"work": work, "validate": validate}[mode](key, Path(out), Path(path))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=int, default=6)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--cases", nargs="+", choices=list(inputs), default=list(inputs))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify-inputs", action="store_true")
    args = parser.parse_args()
    if not args.verify_inputs and (not args.output or sys.platform != "win32" or args.runs < 1):
        parser.error(
            "For live timing use Windows, --output with a new filename, and positive --runs."
        )
    global CORE
    CORE = args.core
    os.environ["GEO_BENCH_CORE"] = str(CORE)
    with tempfile.TemporaryDirectory() as tmp:
        args.prepared = Path(tmp)
        for key in args.cases:
            result = prepare(key, args.prepared / (key + ".msh"))
            print(key, sha(result), "OK")
        if not args.verify_inputs:
            repeat(args)


if __name__ == "__main__":
    main()
