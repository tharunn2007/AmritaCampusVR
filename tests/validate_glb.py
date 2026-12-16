"""Reimport the distributed GLB into a clean scene and check the world geometry.

Run via ./test-compatibility.sh. The .blend is only opened as a temporary copy.
"""
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

import bpy
from mathutils.bvhtree import BVHTree
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_terrain import OUT, ROOT, checksum, faces, open_copy, xyz


def points(obj):
    matrix = np.asarray(obj.matrix_world, dtype=float)
    return xyz(obj) @ matrix[:3, :3].T + matrix[:3, 3]


def check():
    if not bpy.app.background:
        raise RuntimeError("Use background mode for the clean import.")
    report = json.loads((OUT / "report.json").read_text())
    game = report["game"]
    glb = ROOT / "assets/campus_terrain.glb"
    assert checksum(glb) == game["sha256"] == checksum(OUT / "campus_terrain.glb")
    print(f"Testing {glb.name} in Blender {bpy.app.version_string}")
    open_copy(OUT / "campus_terrain.blend")
    expected = {}
    materials = {}
    for obj in bpy.context.scene.objects:
        if obj.name.startswith("restricted_") and not game["restricted_included"]:
            continue
        materials[obj.name] = [m.name for m in obj.data.materials]
        if obj.name.startswith(("bld_", "ground")):
            # A discontinuous normal can split one vertex into several in glTF.
            expected[obj.name] = np.unique(points(obj), axis=0)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    result = bpy.ops.import_scene.gltf(filepath=str(glb))
    assert "FINISHED" in result
    bpy.context.view_layer.update()
    scene = bpy.context.scene
    objects = {obj.name: obj for obj in scene.objects if obj.type == "MESH"}
    assert materials.keys() == objects.keys() and len(objects) == game["meshes"]
    tri_count = sum(len(obj.data.polygons) for obj in objects.values())
    assert tri_count == game["triangles"]
    print(f"PASS GLB names, {len(objects)} meshes and {tri_count} triangles")
    ground = objects["ground_plane"]
    bvh = BVHTree.FromPolygons(points(ground).tolist(), faces(ground).tolist(), all_triangles=True)
    above = report["terrain"]["max_local_z_m"] + 10.0
    layers = report["overlays"]
    highest_error = 0.0
    samples = Counter()
    ranges = defaultdict(lambda: [float("inf"), -float("inf")])
    for name, obj in objects.items():
        assert materials[name] == [m.name for m in obj.data.materials], name
        verts = points(obj)
        assert np.isfinite(verts).all(), name
        if name in expected:
            unique = np.unique(verts, axis=0)
            assert unique.shape == expected[name].shape, name
            error = np.max(np.abs(unique - expected[name]))
            assert error < 0.0001, (name, error)
            highest_error = max(highest_error, error)
            continue
        kind = name.split("_")[0]
        offset = layers["layers"][kind]["offset_m"]
        if name.startswith("path_Elevated_Walkway_"):
            offset += layers["walkway_separation_m"]
        centers = verts[faces(obj)].mean(axis=1)
        for x, y, z in centers:
            hit, _, _, _ = bvh.ray_cast((x, y, above), (0.0, 0.0, -1.0))
            assert hit is not None, (name, x, y)
            gap = z - hit.z
            assert 0 < gap and abs(gap - offset) < layers["max_change_m"] + 0.00025, (name, gap)
            samples[kind] += 1
            ranges[kind][0] = min(ranges[kind][0], gap)
            ranges[kind][1] = max(ranges[kind][1], gap)
    print(f"PASS materials and positions of ground and {len(expected)-1} buildings, "
          f"maximum coordinate error {highest_error:.7f} m")
    for kind in sorted(samples):
        lo, high = ranges[kind]
        print(f"PASS {kind} clearances at {samples[kind]} triangle centers, {lo:.5f} to {high:.5f} m")
    print("BLENDER_GLB_ROUNDTRIP_OK")


if __name__ == "__main__":
    check()
