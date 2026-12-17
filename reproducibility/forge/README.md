# Utah FORGE | Selection and reported checks

The source is the [Utah FORGE DFN dataset, Finnila and Podgorney (2020)](https://doi.org/10.15121/1776595). Obtain Filtered_800m_20.ts and Filtered_800m_20.csv from that record. The tables here document the selected geometry and numerical results. A full field-model rebuild requires the original data, meshing procedure and external solver.

1. Use realization 20 of the filtered 800 m network. Select fractures intersecting a 10 m cube centered at (335831, 4263137, −988) m in the source coordinates. This gives 28 fractures. The concentric 5 m cube retains 15, including 11 interconnected and four isolated fractures.
2. [Fractures](FORGE_fractures.csv) maps local IDs to source rows. Use half the aperture on either side of each midsurface. The aperture range is 2.049–5.200 mm. The [pairs](FORGE_pairs.csv) and [triples](FORGE_triples.csv) tables contain 32 and 22 records. Preserve separate matrix, fracture and intersection groups. Overlap-inclusive per-fracture counts must not be added to obtain unique cells.
3. The target mesh sizes are 0.085 m near fractures and 0.65 m away. Compare the f085 row in [mesh trials](../aperture/mesh_trials.csv) with [timing](timing.csv) using the mesh hash. The mesh has 404,156 cells and 797,995 interior connections. Of 187,933 fracture cells, 1,743 have fixed conditions, leaving 186,190 active fracture cells.
4. Matrix/fracture porosities are 0.03/0.50. Use matrix permeability 1.00 × 10⁻¹⁸ m² and the source fracture values. Assign the largest incident fracture permeability at each intersection. Initially the water contains no CO₂ at 10 MPa and 40 °C. Set the bottom 1,143 fracture cells to 11 MPa and 1 wt% dissolved CO₂ and the top 600 to 10 MPa and zero CO₂. Other boundaries are closed. Use isothermal, gravity-free transport.
5. [Timeline](timeline.csv) contains selected outputs. The 72 h run took 29 steps. At 6, 24 and 72 h the fractions of active fracture volume at or above 0.1 wt% are 13.57%, 48.73% and 91.17%. The initial step was 5 s and the maximum was 6 h.

These are records for Section 5.6. No raw DFN, solver binary, full mesh or spatial concentration fields are bundled here.
