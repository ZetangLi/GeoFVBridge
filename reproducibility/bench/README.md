# Conversion time and peak memory | Table 5

All seven meshes use ASCII MSH 2.2. The measured operation starts at the call to `convert_source` and ends when `save_fv_dataset` has returned after writing HDF5, JSON and VTU. Conversion includes internal validation. Each readback runs in a separate process outside the timer. The reported peak is the Windows peak working set of the conversion process through saving, including startup and imports.

## Verify the archived results

Run `python reproducibility/check_tables.py` from the repository root with Python 3.12. The check needs only the standard library. It reconstructs the selection from [all attempts](attempts.csv), matches the [21 accepted runs](raw.csv), recomputes [summary statistics](summary.csv), verifies the rounded [Table 5](table5.csv) and cross-checks the [FORGE records](../forge/timing.csv).

| Mesh | Cells | Faces | Pairs | Median time (range), s | Median peak, MiB |
|---|---:|---:|---:|---:|---:|
| FluidFlower | 6,600 | 10,011 | 9,789 | 0.98 (0.95–1.28) | 76.7 |
| Three zones | 22,111 | 46,122 | 42,322 | 7.65 (7.64–9.86) | 143.7 |
| Cube 10 | 6,000 | 12,600 | 11,400 | 2.08 (2.01–3.01) | 79.0 |
| Cube 16 | 24,576 | 50,688 | 47,616 | 8.52 (8.47–11.50) | 152.0 |
| Cube 24 | 82,944 | 169,344 | 162,432 | 29.74 (28.96–33.16) | 367.4 |
| Cube 32 | 196,608 | 399,360 | 387,072 | 69.13 (68.56–72.38) | 803.2 |
| FORGE | 404,156 | 818,629 | 797,995 | 141.99 (141.83–147.57) | 1,606.9 |

The four cube meshes share the same geometry. From Cube 10 to Cube 32, cell count increased by a factor of 32.77, median total time by 33.25 and median peak working set by 10.17. FORGE and Cube 32 have different geometries. Their respective median times were 141.99 and 69.13 s. All attempts passed readback. The two original application cases each had one unnamed-boundary warning per attempt. The FORGE mesh had 108,762 low-orthogonality warnings. No cube had a warning.

## Recreate the timed inputs

Use this checkout, including its source tree, with the Python and library versions in [environment.json](environment.json). Install the packages listed in the [English guide](../README.md#measure-conversion-time-on-windows). The following command checks all input hashes without running a conversion.

```powershell
python reproducibility/bench/time_conversion.py --verify-inputs
```

The four cubes come from [cube_mesh.py](cube_mesh.py). The two application meshes are converted from the repository examples with meshio 5.3.5 and 17 significant digits. For Utah FORGE the driver decompresses the [attributed benchmark mesh](../forge/README.md#mesh-for-table-5). This file contains the selected 5 m cube. Preparing inputs and computing SHA-256 digests take place before timing and therefore warm the file cache.

[inputs.json](inputs.json) separates the original file digest (`original_sha`) from the timed MSH 2.2 digest (`sha`). The conversion preserves point coordinates, connectivity within each element type, physical names and tags, and elementary tags. Reproducing these timings does not require a flow simulator or Git LFS files.

## Measure new runs

Run on Windows with AC power. Use an available performance core on your own machine. The reported run used logical processor 6 on an i9-14900HX, with sibling 7. The driver only pins the benchmark workers. It limits BLAS and OpenMP to one thread and uses a geometric tolerance of 1e-12. It uses fresh Python processes and rotates the order of the seven cases over three rounds. The exact sequences are in [environment.json](environment.json).

```powershell
python reproducibility/bench/time_conversion.py --core 6 --runs 3 --output new_timings.csv
```

For a short test, add `--cases cube10 --runs 1` in place of `--runs 3`. Choose a fresh output filename. Keep the output on a local SSD and close CPU-intensive applications before measuring. The script checks the following conditions.

1. Before launch, average system CPU utilization over 3 s must be at most 12.5%. The sum for the selected core's logical processors must be at most 15 percentage points. At least 3,400 MiB of available RAM and an external power supply are required.
2. During conversion the mean system CPU load must be at most 17%. The ratio of process CPU time to elapsed time must be at least 0.94. External power is checked at both ends. These rules were fixed before collecting data.
3. Check cell, face and connection counts, material assignments by count, volume or area, warnings and validation. Reopen each HDF5 file and validate it in a fresh process. A failed validation stops the run. A load-related exclusion stays in the output and triggers a repeat. The driver stops after five unsuccessful attempts for a slot or after 20 minutes waiting for a launch window.

The CSV records every attempt. Use the three `accepted=True` rows per mesh and calculate medians separately for each stage, total time and peak working set. The limits apply to load and CPU availability, with no cutoff on elapsed time. Seven of the 28 archived attempts fell below the CPU-time threshold. The FORGE/Cube 32 ratio of median times is 2.054 for the accepted runs and 2.094 using every attempt. New timings depend on the machine and load. The archived results do not establish a universal scaling law.
