# GeoFVBridge | Reproducing the manuscript examples

[中文教程](tutorial.zh-CN.md) · [FluidFlower replay](../examples/eg_Ff006/4_comparison/README.md) · [FORGE data guide](forge/README.md)

The examples target [GeoFVBridge v1.1.2](https://github.com/ZetangLi/GeoFVBridge/tree/v1.1.2). Use a checkout **containing this guide** for the extra scripts and records. The historical tag alone predates these additions. The seven Table 5 meshes were timed together using ASCII MSH 2.2. New timings vary with hardware and system load.

## Start with the published numbers

Run from the repository root with Python 3.12. This check uses the standard library and the archived CSV files. It needs neither large solver outputs nor TOUGH.

```powershell
python reproducibility/check_tables.py
```

The last line should read `PASS`. For Table 9 the columns are this study, median, minimum, maximum and signed difference in grams. For example, the dissolved mass in Box A is 2.610 g and the difference is +0.042 g, calculated before rounding.

| Manuscript | Inputs or records | What can be checked |
|---|---|---|
| Tables 2 and 4 | [Three-prism mesh and geometry](geometry/) | Nodes, cells, face pairs, exterior labels and archived geometry errors. Select generation revision and stage native for Table 4. |
| Section 3.3 and Table 5 | [Timing records](bench/) | Three accepted runs for each of seven meshes. All 28 attempts and the selection criteria are available. |
| Section 4.3 and Table 9 | [FluidFlower workflow](../examples/eg_Ff006/4_comparison/) | Phase inventories, six comparison plots, 72 h interpolation and validation report. |
| Sections 5.1–5.5 | [Three-fracture example](../examples/eg_3d004/) | Input, converted model and historical solver files. |
| Section 5.6 and Table 12 | [FORGE selection and summaries](forge/) | Fracture counts, intersections, conversion statistics and dissolved CO₂ time series. |
| Appendix C | [Mesh trials](aperture/mesh_trials.csv) | Percentages with q < 0.1. Table C.1 uses h20_b1m, h20_b100mm, h20_b10mm, h20_b1mm, a20 and a11. The f085 row belongs to FORGE. |
| Appendix A.9 | [Two-prism example](../examples/synthetic/) | CLI, Python API and batch conversion. This mesh is distinct from the three-prism geometry test. |

## Install the software and run Appendix A.9

Use a fresh Python 3.12 environment. Install the fixed release and keep this checkout available for its examples.

```powershell
python -m pip install "geofvbridge[visualization] @ https://github.com/ZetangLi/GeoFVBridge/archive/refs/tags/v1.1.2.zip"
python -m geofvbridge --version
cd examples/synthetic
python generate.py
python -m geofvbridge convert generated/two_prisms.msh --output grid.geofv.h5
python -m geofvbridge validate grid.geofv.h5
python -m geofvbridge export eco2m grid.geofv.h5 --config eco2m.json --output run
```

The generator extrudes two triangles into two wedges before writing the mesh. Expect 2 cells, 9 faces, 1 internal connection and total volume 1 m³. Stop after validation for mesh conversion alone. Export produces MESH, INCON and flow.inp under `run`. TOUGH2/ECO2M runs separately.

For Listing A.2, run `python example.py` after generation in a fresh copy of the example directory. It writes the same output names as the CLI. For Listing A.3, place your Gmsh files in `meshes`. This example uses a single test file.

```powershell
New-Item -ItemType Directory -Path meshes
Copy-Item generated/two_prisms.msh meshes/demo.msh
python batch.py
cd ../..
```

Each line reports the mesh name, errors and warnings. Expect `demo.msh 0 0`. Batch conversion does not require TOUGH parameters.

## Follow the GUI workflow

Start `python -m geofvbridge`. Import a mesh from `1_msh`, check its physical groups and dimensions, and save the FV dataset to a fresh folder. Review validation messages. For the two application meshes, inspect any unnamed exterior faces before assigning boundary conditions. Choose TOUGH2/ECO2M, configure MESH, set material and flow inputs, then set initial conditions. Run the solver separately. Return to Results to load flow.out. The archived stages are described in [the examples index](../examples/README.md). Retrieve the large files with Git LFS before opening historical results.

## Measure conversion time on Windows

For the [seven Table 5 cases](bench/README.md), use Python 3.12 and the source in this checkout. Check input hashes before starting a new run.

```powershell
python -m pip install numpy==2.3.3 meshio==5.3.5 h5py==3.14.0 psutil==7.0.0
python reproducibility/bench/time_conversion.py --verify-inputs
python reproducibility/bench/time_conversion.py --core 6 --runs 3 --output new_timings.csv
```

Select a performance core available on your computer. The paper used logical CPU 6 on its test machine. The driver records every attempt in a new file. Compare the [accepted measurements](bench/raw.csv) with the [complete attempt log](bench/attempts.csv) and the [reported values](bench/table5.csv). The Utah FORGE timing mesh is bundled in compressed form. Timings exclude input preparation and independent readback.
