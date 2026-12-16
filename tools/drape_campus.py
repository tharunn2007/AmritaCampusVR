"""Generate the editable campus, Godot GLB and elevation reports on a copy.

Run ./build-terrain.sh from the project, or run this saved script in Blender.
Blender supplies bpy and NumPy. GDAL's command-line programs must be on PATH.
"""
import argparse
import base64
from collections import Counter
import csv
import hashlib
import html
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

import bpy
from mathutils import Matrix, Vector, geometry
import numpy as np

# -------------------------- Editable settings (metres) -----------------------
editor_text = getattr(bpy.context.space_data, "text", None) if not bpy.app.background else None
SCRIPT = Path(bpy.path.abspath(editor_text.filepath) if editor_text and editor_text.filepath
              else __file__).resolve()
ROOT = SCRIPT.parents[1]
SOURCE = ROOT / "source/campus.blend"
DEM = ROOT / "source/output_hh.tif"  # Archived copy from ~/Downloads.
if not DEM.is_file():
    DEM = Path.home() / "Downloads/output_hh.tif"
OUTPUT = ROOT / "builds/terrain"
GAME_ASSET = ROOT / "assets/campus_terrain.glb"

# The approved *approximation* for this campus only. To replace it, supply at
# least two surveyed points, e.g. {"object": "bld_Shrine", "vertex": 0,
# "lat": ..., "lon": ...}. Use zero-based vertex indices or "xy": [x,y].
# A third independent point makes the residuals meaningful. See TERRAIN.md.
CONTROL_POINTS = []
DEM_PIXEL_M = 5.0
SMOOTH_SIGMA_M = 12.5          # Gaussian, truncated at 3 sigma. Zero disables.
GRID_M = 5.0
MARGIN_M = 300.0              # Per side, reduced where the DSM ends.
OUTER_STEP_M = 20.0           # Multiple of GRID_M. Faces share the same seams.
FEATURE_SPACING_M = 2.0
OFFSETS_M = {"area": 0.025, "road": 0.055, "path": 0.080, "restricted": 0.11}
OVERLAY_SMOOTH = 0.20         # One 4-neighbour blend, bounded by the next value.
OVERLAY_MAX_CHANGE_M = 0.010
WALKWAY_SEPARATION_M = 0.008  # All paths grounded, including Elevated_Walkway_*.
FLAG_TOLERANCE_M = 0.25       # Report the actual gaps even below this threshold.
EXPORT_RESTRICTED = False     # Retained in the .blend, hidden by the game.
WRITE_HEIGHTMAP = True
# -----------------------------------------------------------------------------

UTM = "EPSG:32643"
NODATA = -9999.0
TIFF = ["-co", "COMPRESS=DEFLATE", "-co", "PREDICTOR=3"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def gdal(*args, stdin=None):
    """Use system GDAL, without installing a binary extension into Blender."""
    env = dict(os.environ, GTIFF_POINT_GEO_IGNORE="FALSE", GDAL_PAM_ENABLED="NO")
    try:
        result = subprocess.run(list(map(str, args)), input=stdin, text=True,
                                capture_output=True, env=env, check=True)
    except FileNotFoundError as exc:
        raise RuntimeError(f"Install GDAL command-line tools. Missing {args[0]}") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"{args[0]} failed\n{exc.stderr}") from exc
    if result.stderr:
        print(result.stderr.strip())
    return result.stdout


def smooth_dem(values, sigma):
    """Normalized convolution. Keep holes and edge pixels out of both sums."""
    if sigma == 0:
        return values.copy()
    radius = math.ceil(3 * sigma)
    weights = np.exp(-0.5 * (np.arange(-radius, radius + 1) / sigma) ** 2)
    weights /= weights.sum()
    valid = np.isfinite(values)

    def blur(data):
        for axis in (0, 1):
            data = np.apply_along_axis(
                lambda v: np.convolve(np.pad(v, radius), weights, "valid"), axis, data)
        return data

    denom = blur(valid.astype(float))
    filtered = blur(np.where(valid, values, 0.0)) / np.maximum(denom, 1e-12)
    return np.where(valid, filtered, np.nan)


def prepare_dem(source, out):
    info = json.loads(gdal("gdalinfo", "-json", source))
    if (info.get("stac", {}).get("proj:epsg") != 4326 or len(info["bands"]) != 1
            or info["geoTransform"][2] != 0 or info["geoTransform"][4] != 0):
        raise ValueError("Expected one WGS84 (EPSG:4326) elevation band in metres.")
    w, h = info["size"]
    left, dx, _, top, _, dy = info["geoTransform"]
    # GDAL has already converted PixelIsPoint tie points to a corner transform.
    # The extent midpoint is at (width/2, height/2), with no extra half pixel.
    center = (left + w * dx / 2, top + h * dy / 2)
    warped = out / f"campus_utm_{DEM_PIXEL_M:g}m.tif"
    gdal("gdalwarp", "-q", "-overwrite", "-t_srs", UTM, "-tr", DEM_PIXEL_M, DEM_PIXEL_M,
         "-tap", "-r", "cubic", "-et", "0", "-ovr", "NONE", "-ot", "Float32",
         "-dstnodata", NODATA, *TIFF, source, warped)
    meta = json.loads(gdal("gdalinfo", "-json", warped))
    width, height = meta["size"]
    # ENVI is an uncompressed float array. Its header preserves the UTM grid.
    with tempfile.TemporaryDirectory(dir=out) as work:
        raw = Path(work) / "elev.bin"
        gdal("gdal_translate", "-q", "-of", "ENVI", warped, raw)
        order = ">f4" if "byte order = 1" in raw.with_suffix(".hdr").read_text() else "<f4"
        z = np.fromfile(raw, dtype=order).reshape(height, width).astype(float)
        z[z == NODATA] = np.nan
        z = smooth_dem(z, SMOOTH_SIGMA_M / DEM_PIXEL_M).astype(np.float32)
        np.where(np.isfinite(z), z, NODATA).astype(order).tofile(raw)
        gdal("gdal_translate", "-q", "-of", "GTiff", "-a_srs", UTM, "-a_nodata", NODATA,
             "-mo", "AREA_OR_POINT=Point", *TIFF, raw, out / "campus_utm_smoothed.tif")
    details = dict(file=source.name, sha256=digest(source), crs="EPSG:4326",
                   size=info["size"], source_geotransform=info["geoTransform"],
                   area_or_point=info["metadata"][""].get("AREA_OR_POINT"),
                   center_lon_lat=center, target_crs=UTM, target_size=meta["size"],
                   target_geotransform=meta["geoTransform"], method="cubic",
                   sigma_m=SMOOTH_SIGMA_M, nodata=NODATA,
                   invalid_pixels=int(np.count_nonzero(~np.isfinite(z))))
    return z, details


def to_utm(lonlat):
    lines = "".join(f"{lon:.14f} {lat:.14f}\n" for lon, lat in lonlat)
    result = gdal("gdaltransform", "-s_srs", "EPSG:4326", "-t_srs", UTM, stdin=lines)
    return np.array([list(map(float, line.split()[:2])) for line in result.splitlines()])


def fit_transform(controls, center, objects):
    """Use E + iN = origin + (a + ib) * (x + iy). No mirroring or shear."""
    if not controls:
        lon, lat = center
        base, south, north = to_utm([(lon, lat), (lon, lat - 0.001), (lon, lat + 0.001)])
        # The projected local meridian points along +Y. Normalize to 1 m/unit.
        de, dn = north - south
        coefficient = complex(dn, -de) / math.hypot(de, dn)
        origin = complex(*base)
        mode = "approximate_dem_center_true_north"
        residuals = []
    else:
        if len(controls) < 2:
            raise ValueError("Supply at least two different control points.")
        local, geographic = [], []
        for c in controls:
            if "xy" in c:
                xy = c["xy"]
            else:
                obj = objects[c["object"]]
                vertex = obj.data.vertices[c["vertex"]]
                xy = (obj.matrix_world @ vertex.co)[:2]
            local.append(complex(*xy))
            geographic.append((float(c["lon"]), float(c["lat"])))
        src = np.array(local)
        dst = np.array([complex(*point) for point in to_utm(geographic)])
        delta = src - src.mean()
        denom = np.vdot(delta, delta).real
        if not np.isfinite(denom) or denom < 1e-8:
            raise ValueError("Control points must be at different XY locations.")
        coefficient = np.vdot(delta, dst - dst.mean()) / denom
        origin = dst.mean() - coefficient * src.mean()
        if not np.isfinite(origin + coefficient) or abs(coefficient) < 1e-8:
            raise ValueError("Invalid geographic control coordinates.")
        residuals = np.abs(origin + coefficient * src - dst).tolist()
        mode = "control_point_similarity"
    a, b = float(coefficient.real), float(coefficient.imag)
    return dict(mode=mode, origin_east_north_m=[float(origin.real), float(origin.imag)],
                xy_to_utm=[[a, -b], [b, a]], rotation_ccw_deg=math.degrees(math.atan2(b, a)),
                m_per_unit=abs(complex(a, b)), controls=controls, residuals_m=residuals,
                rms_m=math.sqrt(np.mean(np.square(residuals))) if len(controls) > 2 else None)


def bilinear(dem, transform, east, north):
    """Sample cell centres. Missing neighbours never become zero-height terrain."""
    left, dx, _, top, _, dy = transform
    col, row = (east - left) / dx - 0.5, (north - top) / dy - 0.5
    h, w = dem.shape
    inside = (col >= 0) & (row >= 0) & (col <= w - 1) & (row <= h - 1)
    i = np.clip(np.floor(col).astype(int), 0, w - 2)
    j = np.clip(np.floor(row).astype(int), 0, h - 2)
    u, v = col - i, row - j
    z0 = dem[j, i] * (1 - u) + dem[j, i+1] * u
    z1 = dem[j+1, i] * (1 - u) + dem[j+1, i+1] * u
    return np.where(inside, z0 * (1 - v) + z1 * v, np.nan)


def make_grid(bounds, dem, details, fit):
    """Fine core and coarser strips sharing every boundary vertex."""
    origin = fit["origin_east_north_m"]
    (a, neg_b), (b, _) = fit["xy_to_utm"]

    def sample(x, y):
        xx, yy = np.meshgrid(x, y)
        return bilinear(dem, details["target_geotransform"],
                        origin[0] + a * xx + neg_b * yy, origin[1] + b * xx + a * yy)

    lo = np.floor(bounds[0] / GRID_M).astype(int) - 1
    hi = np.ceil(bounds[1] / GRID_M).astype(int) + 1
    axes = [np.arange(low, high + 1) * GRID_M for low, high in zip(lo, hi)]
    if not np.all(np.isfinite(sample(*axes))):
        raise ValueError("The aligned campus exceeds valid DEM coverage. Check controls "
                         "or supply a larger DEM. No extrapolation was performed.")
    for dim in range(2):
        for direction in (-1, 1):
            edge = 0 if direction < 0 else -1
            requested = bounds[edge, dim] + direction * MARGIN_M
            while direction * (requested - axes[dim][edge]) >= GRID_M:
                step = min(OUTER_STEP_M, abs(requested - axes[dim][edge]))
                step = math.floor(step / GRID_M) * GRID_M
                while step >= GRID_M:
                    strip = axes.copy()
                    value = axes[dim][edge] + direction * step
                    strip[dim] = [value]
                    if np.all(np.isfinite(sample(*strip))):
                        break
                    step -= GRID_M
                if step < GRID_M:
                    break
                axes[dim] = np.sort(np.append(axes[dim], value))
    x, y = axes
    z = sample(x, y)
    if not np.all(np.isfinite(z)):
        raise ValueError("An invalid elevation lies inside the terrain.")
    return x, y, z


def terrain_faces(width, height):
    sw = np.arange(width * height).reshape(height, width)[:-1, :-1].ravel()
    ne = sw + width + 1
    return np.vstack((np.column_stack((sw, sw+1, ne)), np.column_stack((sw, ne, sw+width))))


def on_surface(xy, grid):
    """Vertical intersection with the *actual* SW-to-NE ground triangles."""
    x, y, z = grid
    xx, yy = xy.T
    i = np.clip(np.searchsorted(x, xx) - 1, 0, len(x) - 2)
    j = np.clip(np.searchsorted(y, yy) - 1, 0, len(y) - 2)
    u = (xx - x[i]) / (x[i+1] - x[i])
    v = (yy - y[j]) / (y[j+1] - y[j])
    if np.any((u < -1e-6) | (u > 1.000001) | (v < -1e-6) | (v > 1.000001)):
        raise ValueError("A feature extends past the terrain.")
    return ((1 - np.maximum(u, v)) * z[j, i] + np.minimum(u, v) * z[j+1, i+1]
            + np.maximum(u - v, 0) * z[j, i+1] + np.maximum(v - u, 0) * z[j+1, i])


def overlay_grid(grid):
    x, y, z = grid
    four = (z[:-2, 1:-1] + z[2:, 1:-1] + z[1:-1, :-2] + z[1:-1, 2:]) * 0.25
    result = z.copy()
    delta = OVERLAY_SMOOTH * (four - z[1:-1, 1:-1])
    result[1:-1, 1:-1] += np.clip(delta, -OVERLAY_MAX_CHANGE_M, OVERLAY_MAX_CHANGE_M)
    return x, y, result


# Subdivide long, narrow source triangles by clipping at lattice lines, instead
# of applying the same number of Blender cuts to their long and short edges.
def split(poly, dx, dy, border):
    """Cut a convex polygon by dx*x + dy*y = border, returning both halves."""
    lower, upper = [], []
    x0, y0 = poly[-1]
    d0 = dx * x0 + dy * y0 - border
    for point in poly:
        x1, y1 = point
        d1 = dx * x1 + dy * y1 - border
        if d0 * d1 < 0:
            t = d0 / (d0 - d1)
            cross = (x0 + t * (x1 - x0), y0 + t * (y1 - y0))
            lower.append(cross)
            upper.append(cross)
        if d1 <= 0:
            lower.append(point)
        if d1 >= 0:
            upper.append(point)
        x0, y0, d0 = x1, y1, d1
    return lower, upper


def strips(poly, axis):
    values = [p[axis] for p in poly]
    start, stop = math.floor(min(values)), math.ceil(max(values))
    for n in range(start, stop - 1):
        piece, poly = split(poly, 1 - axis, axis, n + 1)
        if len(piece) >= 3:
            yield n, piece
    if len(poly) >= 3:
        yield stop - 1, poly


def subdivide(triangles, step):
    """Clip to a triangular lattice. Each piece lies on one ground face."""
    vertices, faces = {}, []
    for tri in (triangles / step).tolist():
        for col, strip in strips(tri, 0):
            for row, square in strips(strip, 1):
                for poly in split(square, -1, 1, row - col):
                    if len(poly) < 3:
                        continue
                    indices = [vertices.setdefault((round(x * step, 6), round(y * step, 6)),
                                                   len(vertices)) for x, y in poly]
                    for k in range(1, len(indices) - 1):
                        faces.append((indices[0], indices[k], indices[k+1]))
    if not faces:
        raise ValueError("No usable surface triangles in source mesh.")
    # Work at Blender's stored precision. Remove slivers collapsed by rounding
    # and repair the reversed triangles in some source restriction annotations.
    xy = np.array(list(vertices), dtype=np.float32).astype(float)
    f = np.asarray(faces, dtype=np.int32)
    areas = signed_area(xy[f])
    reverse = areas < 0
    f[reverse] = f[reverse, ::-1]
    kept = np.abs(areas) > 1e-8
    f = f[kept]
    area = np.abs(areas[kept])
    original_area = np.abs(signed_area(triangles)).sum()
    if not np.isclose(area.sum(), original_area, rtol=0.0001, atol=0.002):
        raise ValueError(f"Subdivision changed plan area from {original_area} to {area.sum()}.")
    return xy, f, area


def signed_area(triangles):
    ab = triangles[:, 1] - triangles[:, 0]
    ac = triangles[:, 2] - triangles[:, 0]
    return (ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]) / 2.0


def world_vertices(obj):
    return np.array([tuple(obj.matrix_world @ v.co) for v in obj.data.vertices])


def triangles_of(obj, points):
    obj.data.calc_loop_triangles()
    return points[[tuple(t.vertices) for t in obj.data.loop_triangles]]


def feature_triangles(obj, points):
    """Reconstruct folded faces from their directed outer edges."""
    triangles = triangles_of(obj, points)[:, :, :2]
    area = signed_area(triangles)
    if not (np.any(area < 0) and np.any(area > 0)):
        return triangles
    # Five outlines in the source cross themselves. Reversing their inverted
    # triangles would double-cover the fold and fill the centre of a road loop.
    counts = Counter(edge for poly in obj.data.polygons for edge in poly.edge_keys)
    edges = []
    for poly in obj.data.polygons:
        ring = list(poly.vertices)
        for a, b in zip(ring, ring[1:] + ring[:1]):
            if counts[min(a, b), max(a, b)] == 1:
                edges.append((a, b))
    verts, _, faces, *_ = geometry.delaunay_2d_cdt(
        [Vector(p[:2]) for p in points], edges, [], 1, 1e-6)
    candidates = np.array(verts)[faces]
    x, y = candidates.mean(axis=1).T
    winding = np.zeros(len(x), dtype=int)
    for a, b in edges:
        (ax, ay), (bx, by) = points[[a, b], :2]
        if ay != by:
            crosses = ((ay > y) != (by > y)) & (x < ax + (y - ay) * (bx - ax) / (by - ay))
            winding[crosses] += 1 if by > ay else -1
    print("RETRIANGULATED", obj.name, "from its original XY boundary")
    return candidates[winding != 0]


def replace_mesh(obj, xyz, faces):
    """Retain the original object, collection, names, materials and osm_id."""
    old = obj.data
    name = old.name
    new = bpy.data.meshes.new(name + "_terrain")
    new.from_pydata(xyz.tolist(), [], faces.tolist())
    for mat in old.materials:
        new.materials.append(mat)
    new.polygons.foreach_set("use_smooth", np.ones(len(faces), dtype=bool))
    new.update()
    if new.validate(verbose=False):
        raise ValueError(f"Invalid triangles in {obj.name}. Check the source boundaries.")
    obj.data = new
    obj.matrix_world = Matrix.Identity(4)
    if old.users == 0:
        bpy.data.meshes.remove(old)
        new.name = name


def place_building(obj, points, grid, reference):
    """Integrate height over bottom faces, including intersections and interiors."""
    bottom = float(points[:, 2].min())
    tris = triangles_of(obj, points)
    footprint = tris[np.all(np.abs(tris[:, :, 2] - bottom) < 1e-4, axis=1), :, :2]
    if len(footprint) == 0:
        raise ValueError(f"{obj.name} has no horizontal bottom faces.")
    xy, faces, area = subdivide(footprint, GRID_M)
    h = on_surface(xy, grid)[faces]
    # On each clipped triangle a linear height field has mean (h0+h1+h2)/3.
    base = float(np.average(h.mean(axis=1), weights=area))
    low, high = float(h.min()), float(h.max())
    gap_xy = xy[faces.ravel()[np.argmin(h)]].round(4).tolist()
    burial_xy = xy[faces.ravel()[np.argmax(h)]].round(4).tolist()
    obj.location.z += base - bottom
    obj["terrain_base_egm2008_m"] = base + reference
    gap, depth = base - low, high - base
    flags = []
    if gap > FLAG_TOLERANCE_M:
        flags.append("FLOATING")
    if depth > FLAG_TOLERANCE_M:
        flags.append("BURIED")
    status = "|".join(flags) or "OK"
    obj["terrain_review"] = status
    obj["terrain_max_gap_m"] = gap
    obj["terrain_max_burial_m"] = depth
    obj["terrain_gap_xy_m"] = gap_xy
    obj["terrain_burial_xy_m"] = burial_xy
    print(f"{obj.name:54s} min={low+reference:8.3f} max={high+reference:8.3f} "
          f"mean={base+reference:8.3f} gap={gap:6.3f} burial={depth:6.3f} {status}")
    return dict(building=obj.name, footprint_m2=round(float(area.sum()), 3),
                min_m=round(low+reference, 4), max_m=round(high+reference, 4),
                mean_m=round(base+reference, 4), base_z_m=round(base, 4),
                max_gap_m=round(gap, 4), max_burial_m=round(depth, 4), flags=status,
                gap_x=gap_xy[0], gap_y=gap_xy[1], burial_x=burial_xy[0], burial_y=burial_xy[1])


def drape_feature(obj, triangles, grid, overlays, step):
    kind = obj.name.split("_")[0]
    xy, faces, area = subdivide(triangles, step)
    offset = OFFSETS_M[kind]
    if obj.name.startswith("path_Elevated_Walkway_"):
        offset += WALKWAY_SEPARATION_M
    # Discard the old map-layer Z, even for the formerly elevated paths.
    z = on_surface(xy, overlays) + offset
    above = z - on_surface(xy, grid)
    if above.min() <= 0:
        raise ValueError(f"{obj.name} would intersect the ground. Check offsets.")
    replace_mesh(obj, np.column_stack((xy, z)), faces)
    return dict(name=obj.name, kind=kind, triangles=len(faces), area_m2=round(float(area.sum()), 3),
                min_clearance_m=round(float(above.min()), 5),
                max_clearance_m=round(float(above.max()), 5))


def png(pixels):
    """Encode a raw RGB8 map or grayscale uint16 terrain without colour correction."""
    data = b"".join(b"\x00" + row.tobytes() for row in pixels)

    def chunk(tag, contents):
        return (struct.pack(">I", len(contents)) + tag + contents +
                struct.pack(">I", zlib.crc32(tag + contents)))

    h, w = pixels.shape[:2]
    bits, mode = (16, 0) if pixels.ndim == 2 else (8, 2)
    header = struct.pack(">2I5B", w, h, bits, mode, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(data)) + chunk(b"IEND", b""))


def regular_heights(grid):
    """Sample the fine and coarse triangles on a uniform raster, +Y at the top."""
    x, y, _ = grid
    xx, yy = np.meshgrid(np.arange(x[0], x[-1] + GRID_M/2, GRID_M),
                         np.arange(y[-1], y[0] - GRID_M/2, -GRID_M))
    return on_surface(np.column_stack((xx.ravel(), yy.ravel())), grid).reshape(xx.shape)


def review_map(out, xyz, rows, grid, relief, fit):
    """A self-contained local review map. The raw building rings are in vertex order."""
    template = SCRIPT.with_name("building_review.html")
    if not template.is_file():
        return  # Only the optional viewer depends on the companion HTML template.
    x, y, _ = grid
    dy, dx = np.gradient(relief, GRID_M)
    shade = np.clip((dx + dy) * 78, -35, 14) - np.clip(relief / 3, 0, 28)
    rgb = np.clip(np.array([236, 239, 225]) + shade[:, :, None], 0, 255).astype("u1")
    background = base64.b64encode(png(rgb)).decode("ascii")
    marks = [f'<image x="{x[0]-GRID_M/2}" y="{-y[-1]-GRID_M/2}" width="{relief.shape[1]*GRID_M}" '
             f'height="{relief.shape[0]*GRID_M}" href="data:image/png;base64,{background}"/>']
    index = {r["building"]: i for i, r in enumerate(rows)}
    for kind, color in [("area_", "#acc6a4"), ("road_", "#83918f"), ("path_", "#ae997c"), ("bld_", "")]:
        for name, points in xyz.items():
            if not name.startswith(kind):
                continue
            ring = points[points[:, 2] == points[:, 2].min()]
            coords = " ".join(f"{a:.3f},{-b:.3f}" for a, b in ring[:, :2])
            attrs = f'fill="{color}"'
            if name in index:
                i = index[name]
                row = rows[i]
                worst = max(row["max_gap_m"], row["max_burial_m"])
                fill = ("#287a69" if row["flags"] == "OK" else "#e6ae42" if worst <= 1
                        else "#d26d38" if worst <= 2 else "#a33840")
                attrs = f'id="b{i}" data-row="{i}" class="building" fill="{fill}"'
            marks.append(f'<polygon {attrs} points="{coords}"><title>{html.escape(name)}</title></polygon>')
    corners = np.concatenate([p[:, :2] for p in xyz.values()])
    left, bottom = corners.min(axis=0) - 42
    right, top = corners.max(axis=0) + 42
    box = f"{left} {-top} {right-left} {top-bottom}"
    align = ("Approximate alignment · DEM center, +Y true north"
             if not fit["controls"] else "Alignment from control points")
    page = (template.read_text(encoding="utf-8").replace("@@BOX@@", box)
            .replace("@@MAP@@", "\n".join(marks)).replace("@@FIT@@", align)
            .replace("@@TOL@@", f"{FLAG_TOLERANCE_M:g}")
            .replace("@@ROWS@@", json.dumps(rows).replace("<", "\\u003c")))
    (out / "building_review.html").write_text(page, encoding="utf-8")


def heightmap(path, grid, z, reference):
    """16-bit linear grayscale PNG. Row 0 is +Blender Y / -Godot Z."""
    x, y, _ = grid
    low, high = float(z.min()), float(z.max())
    scaled = np.rint((z - low) * (65535.0 / max(high - low, 1e-12))).astype(">u2")
    h, w = scaled.shape
    path.write_bytes(png(scaled))
    return dict(file=path.name, size=[w, h], godot_first_xz_m=[x[0], -y[-1]],
                pixel_spacing_m=GRID_M, godot_column_axis="+X", godot_row_axis="+Z",
                min_local_m=low, max_local_m=high, min_egm2008_m=low+reference,
                max_egm2008_m=high+reference, vertical_quantization_m=(high-low)/65535.0)


def save_csv(path, records):
    with path.open("w", newline="", encoding="utf-8") as stream:
        w = csv.DictWriter(stream, fieldnames=list(records[0]))
        w.writeheader()
        w.writerows(records)


def export_game(path):
    """Leave annotation geometry in Blender and keep its hidden game layer optional."""
    scene = bpy.context.scene
    bpy.context.view_layer.update()
    selected = []
    for obj in scene.objects:
        include = obj.type == "MESH" and (EXPORT_RESTRICTED or not obj.name.startswith("restricted_"))
        if include:
            obj.hide_set(False)
            obj.hide_viewport = False
            selected.append(obj)
        obj.select_set(include)
    if not any(o.name.startswith("ground") for o in selected):
        raise ValueError("Cannot export a game without the ground collision surface.")
    result = bpy.ops.export_scene.gltf(
        filepath=str(path), export_format="GLB", use_selection=True,
        export_yup=True, export_normals=True, export_materials="EXPORT",
        export_extras=False, export_animations=False, export_cameras=False,
        export_lights=False, export_apply=True)
    if "FINISHED" not in result:
        raise RuntimeError("Blender could not export the terrain GLB.")
    with path.open("rb") as stream:
        magic, version, length, json_length, tag = struct.unpack("<4sIII4s", stream.read(20))
        gltf = json.loads(stream.read(json_length))
    names = {node.get("name") for node in gltf["nodes"] if "mesh" in node}
    missing = {o.name for o in selected} - names
    if magic != b"glTF" or version != 2 or length != path.stat().st_size or tag != b"JSON" or missing:
        raise ValueError(f"GLB validation failed. Missing meshes: {sorted(missing)}")
    ntris = sum(gltf["accessors"][p["indices"]]["count"] // 3
                for mesh in gltf["meshes"] for p in mesh["primitives"])
    return dict(meshes=len(names), triangles=ntris, bytes=length, sha256=digest(path),
                restricted_included=EXPORT_RESTRICTED)


def prepare_view(scene, grid):
    # The source opens at Z=0 with an 18 m orbit radius, inside the new ground.
    for obj in scene.objects:
        obj.select_set(False)
        if obj.name.startswith("restricted_"):
            obj.hide_set(True)
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            space = area.spaces.active
            space.clip_end = 6000
            space.clip_start = 0.15
            space.region_3d.view_location = (0, 0, float(on_surface(np.zeros((1, 2)), grid)[0]))
            space.region_3d.view_distance = 1750
            space.shading.color_type = "MATERIAL"
            space.overlay.show_floor = False
            space.overlay.show_axis_x = False
            space.overlay.show_axis_y = False


def build(dem_path, controls, out):
    scene = bpy.context.scene
    meshes = [o for o in scene.objects if o.type == "MESH"]
    ground, = [o for o in meshes if o.name.startswith("ground")]
    buildings = [o for o in meshes if o.name.startswith("bld_")]
    features = [o for o in meshes if o.name.split("_")[0] in OFFSETS_M]
    if not buildings or not features or len(buildings)+len(features)+1 != len(meshes):
        raise ValueError("Unexpected campus mesh names. Check prefixes before draping.")
    if scene.unit_settings.scale_length != 1 or any(o.parent or o.modifiers for o in meshes):
        raise ValueError("Expected the original unparented, metre-scale campus meshes.")
    if "Ground" not in ground.data.materials:
        raise ValueError("Ground material is missing.")
    xyz = {o.name: world_vertices(o) for o in buildings + features}
    xy = np.concatenate(list(xyz.values()))[:, :2]
    bounds = np.array([xy.min(axis=0), xy.max(axis=0)])
    dem, details = prepare_dem(dem_path, out)
    fit = fit_transform(controls, details["center_lon_lat"], scene.objects)
    print("ALIGNMENT", json.dumps(fit))
    x, y, heights = make_grid(bounds, dem, details, fit)
    reference = float(heights.min())
    grid = x, y, heights - reference
    overlays = overlay_grid(grid)
    xx, yy = np.meshgrid(x, y)
    ground_xyz = np.column_stack((xx.ravel(), yy.ravel(), grid[2].ravel()))
    faces = terrain_faces(len(x), len(y))
    replace_mesh(ground, ground_xyz, faces)
    print(f"GROUND {len(ground_xyz)} vertices / {len(faces)} triangles, "
          f"subtract {reference:.6f} m EGM2008. Gaussian sigma {SMOOTH_SIGMA_M} m.")
    print(f"BUILDINGS (absolute EGM2008 metres, local differences, tolerance {FLAG_TOLERANCE_M} m)")
    rows = [place_building(o, xyz[o.name], grid, reference) for o in buildings]
    save_csv(out / "buildings.csv", rows)
    relief = regular_heights(grid)
    review_map(out, xyz, rows, grid, relief, fit)
    flags = dict(Counter(r["flags"] for r in rows))
    print("BUILDING REVIEW", flags)
    # With 5 m ground cells, three equal cuts give 1.67 m sides and 2.36 m
    # diagonals. All overlay faces follow the same diagonal as the terrain.
    step = GRID_M / max(1, math.ceil(GRID_M / FEATURE_SPACING_M))
    records = []
    # Keep just the original XY triangles for the game mesh simplification.
    originals = {}
    for obj in features:
        kind = obj.name.split("_")[0]
        triangles = feature_triangles(obj, xyz[obj.name])
        if kind != "restricted" or EXPORT_RESTRICTED:
            originals[obj.name] = triangles
        records.append(drape_feature(obj, triangles, grid, overlays, step))
    save_csv(out / "features.csv", records)
    counts = {}
    for kind in OFFSETS_M:
        layer = [r for r in records if r["kind"] == kind]
        counts[kind] = dict(objects=len(layer), triangles=sum(r["triangles"] for r in layer),
                            offset_m=OFFSETS_M[kind])
    report = dict(source_sha256=digest(SOURCE), blender=bpy.app.version_string,
                  dem=details, alignment=fit, reference_egm2008_m=reference,
                  reference_method="minimum of terrain vertices",
                  terrain=dict(local_xy_min_m=[x[0], y[0]], local_xy_max_m=[x[-1], y[-1]],
                               feature_bounds_m=bounds.tolist(), grid_m=GRID_M,
                               outer_step_m=OUTER_STEP_M, vertices=len(ground_xyz),
                               triangles=len(faces), max_local_z_m=float(grid[2].max())),
                  buildings=dict(count=len(rows), placement="area-weighted mean",
                                 tolerance_m=FLAG_TOLERANCE_M, flags=flags),
                  overlays=dict(layers=counts, step_m=step, smoothing=OVERLAY_SMOOTH,
                                max_change_m=OVERLAY_MAX_CHANGE_M,
                                walkway_separation_m=WALKWAY_SEPARATION_M))
    if WRITE_HEIGHTMAP:
        report["heightmap"] = heightmap(out / "heightmap_16.png", grid, relief, reference)
    scene["terrain_reference_egm2008_m"] = reference
    scene["terrain_alignment"] = json.dumps(fit)
    scene["terrain_crs"] = UTM
    scene["terrain_dsm_sigma_m"] = SMOOTH_SIGMA_M
    bpy.context.view_layer.update()
    prepare_view(scene, grid)
    blend = out / "campus_terrain.blend"
    result = bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True, copy=True)
    if "FINISHED" not in result:
        raise RuntimeError("Saving the new Blender file failed.")
    report["blend_sha256"] = digest(blend)
    # Remove only redundant in-plane cuts for play. Recut the original XY at
    # every ground triangle boundary. This has the same vertical projection,
    # clearances and outlines. The saved editable file keeps all fine cuts.
    for name, tris in originals.items():
        drape_feature(scene.objects[name], tris, grid, overlays, GRID_M)
    report["game"] = export_game(out / "campus_terrain.glb")
    (out / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print("TERRAIN_READY", json.dumps(report["game"]))


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dem", type=Path, default=DEM)
    parser.add_argument("--controls", type=Path, help="JSON array of surveyed control points")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--export-edited", type=Path, metavar="EDITED.blend",
                        help="Only export a copy of a hand-edited model, without any draping.")
    parser.add_argument("--no-install", action="store_true", help="Skip installing the game asset")
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])


def publish(src, target):
    """Do not expose partial GLBs to a running Godot importer."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False, suffix=".tmp") as stream:
        temp = Path(stream.name)
        with src.open("rb") as inp:
            shutil.copyfileobj(inp, stream)
    temp.chmod(0o644)
    temp.replace(target)


def main():
    if not bpy.app.background:
        # In the Text Editor, run a second Blender so unsaved scene data is safe.
        subprocess.run([bpy.app.binary_path, "--background", "--factory-startup",
                        "--disable-autoexec", "--python-exit-code", "1", "--python", str(SCRIPT)],
                       check=True)
        return
    opts = arguments()
    if (min(DEM_PIXEL_M, GRID_M, FEATURE_SPACING_M) <= 0 or OUTER_STEP_M < GRID_M
            or not math.isclose(OUTER_STEP_M / GRID_M, round(OUTER_STEP_M / GRID_M))
            or SMOOTH_SIGMA_M < 0 or OVERLAY_MAX_CHANGE_M >= min(OFFSETS_M.values())):
        raise ValueError("Check grid steps, sigma, offsets and overlay smoothing limits.")
    source = (opts.export_edited or SOURCE).expanduser().resolve()
    out = opts.output.expanduser().resolve()
    if opts.export_edited and source == SOURCE.resolve():
        raise ValueError("--export-edited expects the refined terrain copy.")
    if not opts.export_edited and out == SOURCE.parent.resolve():
        raise ValueError("Use a separate build directory for generated files.")
    if opts.export_edited and opts.controls is not None:
        raise ValueError("Control points are only used when draping from the original.")
    controls = json.loads(opts.controls.read_text()) if opts.controls else CONTROL_POINTS
    if opts.controls and not controls:
        raise ValueError("The supplied control file is empty.")
    (ROOT / "builds").mkdir(exist_ok=True)
    (ROOT / "builds/.gdignore").touch(exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    original_hash = digest(source)
    with tempfile.TemporaryDirectory(dir=ROOT / "builds", prefix=".drape-") as tmp:
        work = Path(tmp)
        copy = work / "input.blend"
        shutil.copyfile(source, copy)
        bpy.ops.wm.open_mainfile(filepath=str(copy), load_ui=True, use_scripts=False)
        stage = work / "output"
        stage.mkdir()
        if opts.export_edited:
            glb = stage / "campus_edited.glb"
            print("HAND_EDIT_EXPORT", export_game(glb))
        else:
            glb = stage / "campus_terrain.glb"
            build(opts.dem.expanduser().resolve(), controls, stage)
        if digest(source) != original_hash:
            raise RuntimeError("Source changed during processing. Generated files were not published.")
        # Protect any hand edits made directly to a previous generated .blend.
        previous = out / "campus_terrain.blend"
        if not opts.export_edited and previous.is_file():
            metadata = out / "report.json"
            old = json.loads(metadata.read_text()) if metadata.exists() else {}
            checksum = digest(previous)
            if checksum != old.get("blend_sha256"):
                backup = out / f"hand_edits_{checksum[:12]}.blend"
                if not backup.exists():
                    publish(previous, backup)
                print("Kept previous edited copy at", backup)
        for file in stage.iterdir():
            if file.is_file():
                publish(file, out / file.name)
        if not opts.no_install:
            publish(glb, GAME_ASSET)
            print("GODOT ASSET", GAME_ASSET)
    print("OUTPUT", out, "INPUT SHA256", original_hash)


if __name__ == "__main__":
    main()
