"""Fit wall foundations to an existing draped campus and save a new .blend.

blender -b -noaudio builds/terrain/campus_terrain.blend --python-exit-code 1 \
    -P tools/fit_foundations.py -- builds/terrain/campus_terrain_foundations.blend
Add --grade after the output path to blend local building pads into the slope.
"""
import argparse
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import drape_campus as dc


FLOOR_CLEARANCE = 0.15  # Above the highest point, including room for the map layers.
PAD_HALF_RANGE = 0.35   # Target variation on either side of the pad elevation.
TRANSITION_GRADE = 0.16


def coordinates(mesh):
    data = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", data)
    return data.reshape(-1, 3)


def ground_grid(ground):
    """Use the saved elevations and check the grid assumed by dc.on_surface."""
    xyz = coordinates(ground.data)
    x, y = (np.unique(axis).astype(float) for axis in xyz[:, :2].T)
    faces = np.empty(len(ground.data.loops), dtype=np.int32)
    ground.data.loops.foreach_get("vertex_index", faces)
    if (len(x) * len(y) != len(xyz)
            or not np.array_equal(xyz[:, 0], np.tile(x, len(y)))
            or not np.array_equal(xyz[:, 1], np.repeat(y, len(x)))
            or not np.array_equal(faces, dc.terrain_faces(len(x), len(y)).ravel())):
        raise ValueError("Expected the ground grid from drape_campus.py.")
    return x, y, xyz[:, 2].astype(float).reshape(len(y), len(x))


def footprint(obj, grid):
    """Clip floor triangles at every ground edge, including cell diagonals."""
    points = dc.world_vertices(obj)
    tris = dc.triangles_of(obj, points)
    base = points[:, 2].min()
    bottom = tris[np.all(tris[:, :, 2] == base, axis=1), :, :2]
    xy, faces, _ = dc.subdivide(bottom, dc.GRID_M)
    # Each clipped triangle lies on one terrain face. Collect its three support
    # vertices even if all three fall outside the building outline.
    x, y, _ = grid
    cx, cy = xy[faces].mean(axis=1).T
    i, j = np.searchsorted(x, cx) - 1, np.searchsorted(y, cy) - 1
    if (np.any(x[i + 1] - x[i] != dc.GRID_M) or np.any(y[j + 1] - y[j] != dc.GRID_M)):
        raise ValueError(f"{obj.name} extends outside the fine terrain grid.")
    sw = j * len(x) + i
    third = np.where(cx - x[i] > cy - y[j], 1, len(x))
    support = np.unique(np.concatenate((sw, sw + len(x) + 1, sw + third)))
    return xy, bottom, support


def wall_profile(bottom):
    """Split only original perimeter edges, independent of interior triangulation."""
    downward = dc.signed_area(bottom) < 0
    bottom[downward] = bottom[downward, ::-1]
    edges = {(tuple(a), tuple(b)) for tri in bottom.tolist()
             for a, b in zip(tri, tri[1:] + tri[:1])}
    pieces = []
    for (ax, ay), (bx, by) in sorted(edges):
        if ((bx, by), (ax, ay)) in edges:
            continue
        # Grid edges lie on x = k, y = k and y - x = k in grid coordinates.
        cuts = {0.0, 1.0}
        for a, b in ((ax, bx), (ay, by), (ay - ax, by - bx)):
            start = math.floor(min(a, b) / dc.GRID_M) + 1
            stop = math.ceil(max(a, b) / dc.GRID_M)
            cuts.update((k * dc.GRID_M - a) / (b - a) for k in range(start, stop))
        points = [(ax + t * (bx - ax), ay + t * (by - ay)) for t in sorted(cuts)]
        pieces.extend(zip(points, points[1:]))
    ends = np.asarray(pieces, dtype=np.float32).reshape(-1, 2)
    corners, indices = np.unique(ends, axis=0, return_inverse=True)
    segments = indices.reshape(-1, 2)
    return corners.astype(float), segments[segments[:, 0] != segments[:, 1]]


def transition_limit(shape, indices, levels):
    """Allow progressively more relief with distance from each pad."""
    limit = np.full(shape, np.inf)
    np.minimum.at(limit.ravel(), indices, levels + PAD_HALF_RANGE)
    step = dc.GRID_M * TRANSITION_GRADE
    # Restrict grading to the neighbourhood of the pads (18 fine cells).
    for _ in range(18):
        a = np.pad(limit, 1, constant_values=np.inf)
        east_west = np.minimum(a[1:-1, :-2], a[1:-1, 2:])
        north_south = np.minimum(a[2:, 1:-1], a[:-2, 1:-1])
        diagonal = np.minimum(np.minimum(a[2:, :-2], a[:-2, 2:]),
                              np.minimum(a[2:, 2:], a[:-2, :-2]))
        limit = np.minimum(limit, np.minimum(east_west, north_south) + step)
        limit = np.minimum(limit, diagonal + step * np.sqrt(2))
    return limit


def grade_pads(grid, footprints):
    """Balance cut and fill and reconcile pads sharing terrain vertices."""
    heights = grid[2]
    indices = np.concatenate([support for _, _, support in footprints])
    owner = np.repeat(np.arange(len(footprints)), [len(s) for _, _, s in footprints])
    targets = []
    for xy, _, support in footprints:
        z = dc.on_surface(xy, grid)
        midpoint = (z.min() + z.max()) / 2
        targets.append((heights.ravel()[support].mean() + midpoint) / 2)
    levels = np.array(targets)
    # A neighbouring building can limit a pad's high or low side. Share the
    # adjustment between neighbours before fitting the final transitions.
    def limits(elevations):
        lower = -transition_limit(heights.shape, indices, -elevations[owner])
        upper = transition_limit(heights.shape, indices, elevations[owner])
        return lower, upper

    low, high = limits(levels)
    for _ in range(3):
        raised, lowered = levels.copy(), levels.copy()
        np.maximum.at(raised, owner, low.ravel()[indices] - PAD_HALF_RANGE)
        np.minimum.at(lowered, owner, high.ravel()[indices] + PAD_HALF_RANGE)
        levels = (raised + lowered) / 2
        low, high = limits(levels)
    result = np.clip(heights, low, high)
    shared = low > high
    result[shared] = (low[shared] + high[shared]) / 2
    # Smooth the displacement so undisturbed hills keep their original relief.
    delta = result - heights
    for _ in range(2):
        neighbours = delta[2:, 1:-1] + delta[:-2, 1:-1] + delta[1:-1, 2:] + delta[1:-1, :-2]
        delta[1:-1, 1:-1] = 0.5 * delta[1:-1, 1:-1] + 0.125 * neighbours
    return (heights + delta).astype(np.float32).astype(float)


def regrade(scene, ground, grid, footprints):
    x, y, heights = grid
    graded = grade_pads(grid, footprints)
    displacement = x, y, graded - heights
    for obj in scene.objects:
        if obj == ground or obj.name.split("_")[0] in dc.OFFSETS_M:
            points = coordinates(obj.data)
            if obj == ground:
                points[:, 2] = graded.ravel()
            else:
                # Preserve the individual clearances of roads, paths and areas.
                points[:, 2] += dc.on_surface(points[:, :2], displacement)
            obj.data.vertices.foreach_set("co", points.ravel())
            obj.data.update()
    return x, y, graded


def fit_building(obj, footprint_data, grid, reference, collection, material):
    xy, original_floor, _ = footprint_data
    corners, edges = wall_profile(original_floor)
    heights = dc.on_surface(corners, grid)
    highest = float(max(heights.max(), dc.on_surface(xy, grid).max()))
    floor = min(v.co.z for v in obj.data.vertices)
    obj.location.z = highest + FLOOR_CLEARANCE - floor
    base = obj.location.z + floor

    # A wall ends exactly on each ground triangle. The existing floor closes
    # the top of the foundation, and the terrain closes the bottom.
    local_xy = corners - np.array(obj.location[:2])
    bottom = np.column_stack((local_xy, heights - obj.location.z))
    top = np.column_stack((local_xy, np.full(len(corners), floor)))
    n = len(corners)
    quads = np.column_stack((edges, edges[:, ::-1] + n))
    name = "foundation_" + obj.name.removeprefix("bld_")
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(np.vstack((bottom, top)).tolist(), [], quads.tolist())
    mesh.update()
    if mesh.validate() or len(mesh.edges) != 3 * n:
        raise ValueError(f"Invalid foundation perimeter on {obj.name}")
    mesh.materials.append(material)
    wall = bpy.data.objects.new(name, mesh)
    collection.objects.link(wall)
    wall.parent = obj

    for key in ("terrain_gap_xy_m", "terrain_burial_xy_m", "terrain_max_gap_m", "terrain_max_burial_m"):
        if key in obj:
            del obj[key]
    obj["terrain_review"] = "FITTED"
    obj["terrain_base_egm2008_m"] = base + reference
    obj["terrain_min_clearance_m"] = base - highest
    obj["foundation_max_height_m"] = base - float(heights.min())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--grade", action="store_true")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    destination = args.output.expanduser().resolve()
    if destination.suffix != ".blend" or destination == Path(bpy.data.filepath).resolve():
        raise ValueError("Choose a separate .blend for the fitted campus.")
    scene = bpy.context.scene
    ground = scene.objects["ground_plane"]
    buildings = [o for o in scene.objects if o.name.startswith("bld_")]
    if "Foundations" in bpy.data.collections or not buildings:
        raise ValueError("Start from the draped campus before fitting foundations.")
    surfaces = [ground]
    if args.grade:
        surfaces.extend(o for o in scene.objects if o.name.split("_")[0] in dc.OFFSETS_M)
    for obj in surfaces:
        if obj.location.length:
            raise ValueError(f"Expected world coordinates on {obj.name}.")
    for obj in surfaces + buildings:
        if obj.parent or obj.modifiers or not np.array_equal(np.array(obj.matrix_world)[:3, :3], np.eye(3)):
            raise ValueError(f"Expected original campus transforms on {obj.name}.")
    if scene.unit_settings.scale_length != 1:
        raise ValueError("Expected metre-scale terrain.")
    grid = ground_grid(ground)
    footprints = [footprint(obj, grid) for obj in buildings]
    if args.grade:
        grid = regrade(scene, ground, grid, footprints)
    scene["terrain_locally_graded"] = args.grade
    walls = bpy.data.collections.new("Foundations")
    bpy.data.collections["Campus"].children.link(walls)
    material = buildings[0].data.materials[0].copy()
    material.name = "Foundation concrete"
    material.diffuse_color = (0.36, 0.34, 0.31, 1)
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = material.diffuse_color
    shader.inputs["Roughness"].default_value = 0.9
    for obj, data in zip(buildings, footprints):
        fit_building(obj, data, grid, scene["terrain_reference_egm2008_m"], walls, material)
    bpy.context.view_layer.update()
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            space = area.spaces.active
            view = space.region_3d
            view.view_perspective = "PERSP"
            view.view_rotation = Vector((-0.55, 1, -0.65)).to_track_quat("-Z", "Y")
            view.view_location = (-50, 10, 32)
            view.view_distance = 390
            space.overlay.show_relationship_lines = False
            space.shading.color_type = "MATERIAL"
    result = bpy.ops.wm.save_as_mainfile(filepath=str(destination), copy=True, compress=True)
    if "FINISHED" not in result:
        raise RuntimeError(f"Could not save {destination}.")
    maximum = max(o["foundation_max_height_m"] for o in buildings)
    print(f"Fitted {len(buildings)} buildings. Tallest wall {maximum:.3f} m. Saved {destination}")


if __name__ == "__main__":
    main()
