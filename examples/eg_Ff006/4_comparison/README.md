# FluidFlower | Comparison and validation

[Manuscript guide](../../../reproducibility/README.md) · [中文教程](../../../reproducibility/tutorial.zh-CN.md)

Run from the repository root in Windows PowerShell. Each command uses a fresh output folder. The original solver files and archived plots remain untouched.

## Rebuild plots from the two bundled mass series

```powershell
python examples/eg_Ff006/4_comparison/replay.py check_csv
python reproducibility/check_tables.py --curves check_csv/4_comparison/data/comparison_plot_data_long.csv
```

## Recalculate masses from archived output

Use Git LFS for 3_run/flow.out and 3_run/GeoFVBridge_Extract/flow_all_times.dat. The scripts also read MESH and flow.inp. No solver executable is required.

```powershell
git lfs pull
python -m pip install -r examples/eg_Ff006/4_comparison/requirements.txt
python examples/eg_Ff006/4_comparison/replay.py check_flow --from-flow
python reproducibility/check_tables.py --curves check_flow/4_comparison/data/comparison_plot_data_long.csv
```

Use Python 3.12 with Tk available for the full replay. The tested plotting environment used NumPy 2.3.3, SciPy 1.17.1 and Matplotlib 3.10.6. Rendering uses Windows GDI. The archived table check runs with the Python standard library.

## Interpret the files

- [validation_report.json](validation_report.json) records data and rendered file checks. A fresh run writes a new report in the output folder under 4_comparison. Expect status pass, 4,161 plotted rows and six PDF/PNG pairs in [figures/benchmark](figures/benchmark/). The six individual plots supply four domain/Box A comparisons and two Box B comparisons. They do not reproduce the exact typesetting of the manuscript panels.
- [data/comparison_plot_data_long.csv](data/comparison_plot_data_long.csv) contains the plotted time series. The plotting script combines mobile and immobile benchmark gas on common time support. The Table 9 check interpolates nine reference curves per panel to 72 h, reads the simulation at 72 h and computes differences before rounding.
- [Mass calculation](scripts/mass_evolution/plot_mass_evolution.py) uses active cells. At each paired time it infers an effective aqueous density from the domain aqueous CO₂ mass and a shared free-phase factor from gas plus liquid CO₂. The script applies these to each region. At 72 h the density is approximately 1005.516 kg/m³ and the factor is 1.052697. Matching domain totals follows from this normalization.
- The material code ROESF corresponds to RockESF in the manuscript. The seal proxy selects 310 active RockESF cells in Box A. Team definitions need not have identical boundaries.

## Data attribution

The benchmark inputs in reference_data/Fig13, Fig16 and Fig17 (directory prefixes) are numerical paths extracted from the corresponding published figures in [Flemisch et al. (2024)](https://doi.org/10.1007/s11242-023-01977-7). Figure numbers in file names refer to the source publication. The experiment inputs with prefixes Fig4, Fig5 and Fig6 relate to [Fernø et al. (2024)](https://doi.org/10.1007/s11242-023-02013-4). Source-table, extraction and uncertainty fields are retained where available. These external data retain their source attribution and applicable terms.
