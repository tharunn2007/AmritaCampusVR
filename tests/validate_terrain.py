"""Check the saved asset independently of the draping formulas.

Run in background Blender after ./build-terrain.sh. No files are saved.
"""
from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import bpy
from mathutils.bvhtree import BVHTree
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "builds/terrain"
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import drape_campus as dc


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def open_copy(src):
    if not bpy.app.background:
        raise RuntimeError("Run this validation with blender --background.")
    with tempfile.TemporaryDirectory(dir=ROOT / "builds") as work:
        duplicate = Path(work) / src.name
        shutil.copyfile(src, duplicate)
        bpy.ops.wm.open_mainfile(filepath=str(duplicate), use_scripts=False)


def xyz(obj):
    data = np.empty(len(obj.data.vertices)*3, dtype=np.float32)
    obj.data.vertices.foreach_get("co", data)
    return data.reshape(-1, 3).astype(float)


def faces(obj):
    data = np.empty(len(obj.data.loops), dtype=np.int32)
    obj.data.loops.foreach_get("vertex_index", data)
    return data.reshape(-1, 3)


def test_math():
    # A synthetic 27 degree rotation, uniform scale, and nonzero translation.
    a = 1.013 * np.exp(1j * np.radians(27))
    xy = np.array([-302-80j, 189+34j, 31+180j])
    utm = 707610 + 1205950j + xy*a
    geo = subprocess.check_output(
        ["gdaltransform", "-s_srs", dc.UTM, "-t_srs", "EPSG:4326"],
        text=True, input="".join(f"{p.real} {p.imag}\n" for p in utm))
    controls = [dict(xy=[p.real, p.imag], lon=line.split()[0], lat=line.split()[1])
                for p, line in zip(xy, geo.splitlines())]
    for count in (2, 3):
        transform = dc.fit_transform(controls[:count], None, {})
        assert np.allclose(transform["origin_east_north_m"], [707610, 1205950], atol=1e-6, rtol=0)
        assert abs(transform["m_per_unit"]-1.013) < 1e-8
        assert abs(transform["rotation_ccw_deg"]-27) < 1e-6
    for invalid in [controls[:1], [controls[0], controls[0]]]:
        try:
            dc.fit_transform(invalid, None, {})
        except ValueError:
            continue
        raise AssertionError("Underdetermined controls accepted")
    ramp = np.array([[2., 6.], [5., 9.]])
    corner = [100., 5., 0., 200., 0., -5.]
    assert dc.bilinear(ramp, corner, 102.5, 197.5) == 2
    assert dc.bilinear(ramp, corner, 105., 195.) == 5.5
    assert np.isnan(dc.bilinear(ramp, corner, 99., 200.))
    constant = np.full((12, 12), 332.0)
    constant[:, 0] = np.nan
    smooth = dc.smooth_dem(constant, 2.5)
    assert np.allclose(smooth[:, 1:], 332) and np.isnan(smooth[:, 0]).all()
    print("PASS rotated two- and three-point fits, PixelIsPoint, no-data normalization")


def check_rasters(ground, report):
    data = report["dem"]
    reference = report["reference_egm2008_m"]
    assert abs(ground[:, 2].min()) < 1e-6
    assert report["terrain"]["vertices"] == len(ground)
    assert np.isfinite(ground).all()
    alignment = report["alignment"]
    sample = ground[::103]
    coords = sample[:, :2] @ np.array(alignment["xy_to_utm"]).T + alignment["origin_east_north_m"]
    raster = OUT / "campus_utm_smoothed.tif"
    info = json.loads(subprocess.check_output(["gdalinfo", "-json", raster], text=True))
    assert info["geoTransform"] == data["target_geotransform"]
    assert info["stac"]["proj:epsg"] == 32643
    assert info["bands"][0]["noDataValue"] == -9999
    # Compare with GDAL's own bilinear sampler, including points in the outer ring.
    values = subprocess.check_output(["gdallocationinfo", "-valonly", "-geoloc",
                                      "-r", "bilinear", raster], text=True,
                                     input="".join(f"{a} {b}\n" for a, b in coords))
    err = np.max(np.abs(np.fromstring(values, sep=" ") - reference - sample[:, 2]))
    assert err < 0.0001, err
    print(f"PASS GDAL bilinear cross-check at {len(sample)} terrain vertices, max error {err:.7f} m")
    if "heightmap" in report:
        meta = report["heightmap"]
        png = OUT / meta["file"]
        info = json.loads(subprocess.check_output(["gdalinfo", "-json", png], text=True))
        assert info["size"] == meta["size"] and info["bands"][0]["type"] == "UInt16"
        text = subprocess.check_output(["gdal_translate", "-q", "-of", "XYZ", png, "/vsistdout/"], text=True)
        pixels = np.fromstring(text, sep=" ").reshape(-1, 3)[:, 2].reshape(*meta["size"][::-1])
        x0, z0 = meta["godot_first_xz_m"]
        col = np.rint((ground[:, 0] - x0) / meta["pixel_spacing_m"]).astype(int)
        row = np.rint((-ground[:, 1] - z0) / meta["pixel_spacing_m"]).astype(int)
        quant = meta["vertical_quantization_m"]
        restored = pixels[row, col] * quant + meta["min_local_m"]
        err = np.max(np.abs(restored - ground[:, 2]))
        assert err <= quant * 0.5 + 2e-5, err
        print(f"PASS 16-bit heightmap round trip at every terrain vertex, max error {err:.6f} m")


def check_scene():
    report = json.loads((OUT / "report.json").read_text())
    assert report["source_sha256"] == checksum(dc.SOURCE)
    assert report["blend_sha256"] == checksum(OUT / "campus_terrain.blend")
    assert report["game"]["sha256"] == checksum(OUT / "campus_terrain.glb")
    open_copy(dc.SOURCE)
    original = {o.name: (xyz(o), faces(o), [m.name for m in o.data.materials], o.get("osm_id"))
                for o in bpy.context.scene.objects}
    open_copy(OUT / "campus_terrain.blend")
    scene = bpy.context.scene
    assert set(scene.objects.keys()) == set(original.keys()) and len(original) == 267
    ground = scene.objects["ground_plane"]
    assert ground.data.materials[0].name == "Ground"
    check_rasters(xyz(ground), report)
    bvh = BVHTree.FromObject(ground, bpy.context.evaluated_depsgraph_get())
    top = report["terrain"]["max_local_z_m"] + 5

    def terrain_z(x, y):
        result, _, _, _ = bvh.ray_cast((x, y, top), (0., 0., -1.))
        assert result is not None, (x, y)
        return result.z

    with (OUT / "buildings.csv").open() as stream:
        buildings = {row["building"]: row for row in csv.DictReader(stream)}
    assert len(buildings) == 118
    assert Counter(r["flags"] for r in buildings.values()) == report["buildings"]["flags"]
    layers = report["overlays"]["layers"]
    total_centers = 0
    for obj in scene.objects:
        name = obj.name
        original_xyz, original_faces, materials, osm_id = original[name]
        assert [m.name for m in obj.data.materials] == materials and obj.get("osm_id") == osm_id
        assert not obj.data.validate(verbose=False), name
        vertices = xyz(obj)
        assert np.isfinite(vertices).all()
        if name in buildings:
            record = buildings[name]
            assert np.array_equal(original_xyz, vertices) and np.array_equal(original_faces, faces(obj)), name
            matrix = np.array(obj.matrix_world)
            base = float(record["base_z_m"])
            matrix[2, 3] -= base - vertices[:, 2].min()
            assert np.allclose(matrix, np.eye(4), atol=0.0001), name
            assert abs(base + report["reference_egm2008_m"] - float(record["mean_m"])) < 0.00011
            for field in ("gap", "burial"):
                spot = terrain_z(float(record[field+"_x"]), float(record[field+"_y"]))
                assert abs(abs(spot - base) - float(record["max_"+field+"_m"])) < 0.0003, name
        elif obj != ground:
            kind = name.split("_")[0]
            assert len(vertices) >= len(original_xyz)
            tris = vertices[faces(obj)]
            a = tris[:, 1, :2] - tris[:, 0, :2]
            b = tris[:, 2, :2] - tris[:, 0, :2]
            assert np.all(a[:, 0]*b[:, 1] > a[:, 1]*b[:, 0]), name
            limit = math.sqrt(2) * report["overlays"]["step_m"] + 0.0002
            assert np.max(np.linalg.norm(tris[:, :, :2] - tris[:, [1, 2, 0], :2], axis=2)) < limit, name
            centers = tris.mean(axis=1)
            below = np.fromiter((terrain_z(x, y) for x, y in centers[:, :2]), dtype=float)
            clear = centers[:, 2] - below
            offset = layers[kind]["offset_m"]
            if name.startswith("path_Elevated_Walkway_"):
                offset += report["overlays"]["walkway_separation_m"]
            assert clear.min() > 0 and np.max(np.abs(clear - offset)) < report["overlays"]["max_change_m"] + 0.0002, name
            total_centers += len(centers)
    print("PASS all 267 mesh names, materials, OSM IDs and mesh validation")
    print("PASS 118 unchanged building meshes, vertical translation only, all 236 extreme locations")
    print(f"PASS {total_centers} draped triangle centroids against Blender terrain ray casts")


if __name__ == "__main__":
    test_math()
    check_scene()
    print("BLENDER_TERRAIN_TESTS_OK")
