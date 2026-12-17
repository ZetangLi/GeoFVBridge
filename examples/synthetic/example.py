import geofvbridge as g

# Convert the mesh and save the finite-volume dataset
model = g.convert_source("generated/two_prisms.msh")
files = g.save_fv_dataset(model, "grid.geofv.h5")

# Check the dataset and stop if validation reports errors or warnings
report = g.validate_model(files.hdf5)
if not report.valid or report.warnings:
    raise RuntimeError(report.as_dict())

# Export the TOUGH2/ECO2M input files
g.export_model(files.hdf5, "eco2m", "eco2m.json", "run")
