# Amrita Campus VR terrain

From `~/Documents/AmritaCampusVR`, run **`./play-desktop.sh`**. Use WASD and the mouse, hold T and release to teleport, or press R to reset. The standalone Linux folder starts with `./builds/AmritaCampusVR-Linux/Play.sh`. [README.md](README.md) covers Quest and the other controls.

## Edit or rebuild

1. Open [campus_terrain.blend](builds/terrain/campus_terrain.blend). Use **Save As** for hand edits. The [review map](builds/terrain/building_review.html) lets you search and zoom to each building. Its marked XY locations are also in [buildings.csv](builds/terrain/buildings.csv) and Blender custom properties.
2. Export your edits with `./build-terrain.sh --export-edited builds/terrain/my_edits.blend`, using your filename. This skips the drape and preserves all your cuts. The reports still describe the initial drape.
3. Run `./play-desktop.sh` to play the new export. Run `./build-desktop.sh` to refresh the portable package.

For a fresh drape, change the settings at the top of [drape_campus.py](tools/drape_campus.py), save and run **`./build-terrain.sh`**. It opens a temporary copy of `source/campus.blend`. You can also open the saved script in Blender's Text Editor and choose **Run Script**, which starts a separate Blender process. Add `--no-install` on the command line to leave the game asset alone. Check the generated copy with `./build-terrain.sh --validate`.

This run used Blender 5.3.1 and GDAL 3.13.3. For a separate native 4.5 build, put an official Blender 4.5 Linux x64 archive in `~/Downloads` and run `./test-compatibility.sh`. It checks the supplied copy and separately rebuilds from the original. See the [compatibility report](COMPATIBILITY.md) for the results and limits. Blender provides NumPy. The system needs `gdalwarp`, `gdalinfo`, `gdal_translate`, `gdaltransform`, and `gdallocationinfo` for validation.

## Alignment and elevation

**Approximate fit.** Blender (0, 0) is the source DEM center at 10.90375001° N, 76.90027777° E. One unit is one metre and +Y is true north. The +0.359586° rotation accounts for UTM grid north. The default transform in EPSG:32643 is

```text
E =  707696.296185 + 0.999980306 X − 0.006275912 Y
N = 1205988.749392 + 0.006275912 X + 0.999980306 Y
Z = EGM2008 height − 298.737261 m
```

For a surveyed fit, use `./build-terrain.sh --controls points.json`. Each entry in the JSON array needs `object`, zero-based `vertex`, `lat` and `lon`. You can substitute `xy` (a two-number array) for the first two fields. Two distinct points solve rotation, translation and uniform scale. Three or more let you check residuals in [report.json](builds/terrain/report.json).

- **DEM.** [GDAL](https://gdal.org/en/stable/programs/gdalwarp.html) warps the archived copy of `~/Downloads/output_hh.tif` to 5 m with cubic interpolation. [PixelIsPoint](https://gdal.org/en/stable/development/rfc/rfc33_gtiff_pixelispoint.html) is handled by GDAL. Sampling uses pixel centers once. Gaussian smoothing with σ = 12.5 m excludes missing cells. The original roughly 30 m DSM retains some roof and tree effects.
- **Ground.** Bilinear samples drive a 2,160 × 1,770 m mesh with 5 m spacing on campus and up to 20 m around the edge. It retains Ground. The minimum sampled height supplies the Z offset above.
- **Buildings.** Each moves vertically to the area-weighted mean over its actual bottom faces. At a 0.25 m tolerance, 112 of 118 have local gaps or burial. These stay visible for editing. Academic Block 2 has the largest gap (5.88 m) and burial (9.14 m).
- **Surfaces.** Fine triangles have 1.67 m sides and 2.36 m diagonals. A 20% neighbour blend is capped at ±1 cm. Lifts are 2.5 cm for areas, 5.5 cm for roads, 8 cm for paths and 11 cm for restrictions. The three former elevated paths sit at grade with 8 mm extra separation. One road and four self-crossing restriction outlines were retriangulated.

## Godot settings

Use binary glTF, +Y up, metres, normals and materials. Disable cameras, lights and animation. Blender (X, Y, Z) becomes Godot (X, Z, −Y). Keep [import scale](https://docs.godotengine.org/en/stable/tutorials/assets_pipeline/importing_3d_scenes/import_configuration.html) at 1, mesh compression disabled and automatic LODs off to preserve road alignment. The generated game GLB drops hidden restrictions and redundant coplanar cuts, leaving 268,365 triangles. The ground and 118 buildings supply collision.

The optional [16-bit heightmap](builds/terrain/heightmap_16.png) has 433 × 355 linear grayscale samples. Pixel (0, 0) maps to Godot X = −1080, Z = −885 m. Columns advance +X and rows +Z in 5 m steps. Decode `Y = uint16 / 65535 × 310.984896` metres. Use only one terrain collider. [Terrain credits](third_party/terrain-notices.txt)
