from pathlib import Path

import geofvbridge as g

for mesh in sorted(Path("meshes").glob("*.msh")):
    model = g.convert_source(mesh)
    files = g.save_fv_dataset(model, mesh.with_suffix(".geofv.h5"))
    report = g.validate_model(files.hdf5)
    print(mesh.name, len(report.errors), len(report.warnings))
