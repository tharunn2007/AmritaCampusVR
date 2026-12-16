# Campus compatibility tests

15 December 2026 · Linux x86-64 · Blender 5.3.1 · GDAL 3.13.3 · Godot 4.7.2

| Target | Result | Coverage |
| --- | --- | --- |
| Blender 4.5 LTS | Static checks passed | File version, Python 3.11 grammar, Blender operator arguments and triangulation call. No 4.5 executable was available. |
| Blender 5.3.1 | Passed | Opened the original 4.5 file on a copy, checked the supplied terrain and rebuilt it from the DSM. The regenerated GLB matched the installed GLB byte for byte. |
| glTF 2.0 | Passed | Reimported 216 meshes and 268,365 triangles. All ground and building positions matched. All 58,365 visible overlay triangle centers were above the ground. |
| Godot project and Linux pack | Passed headlessly | Fresh import, both maps, 119 colliders, slopes, walls, spawn, teleport and return to start. The extracted Linux game ran outside the project. |
| Simulated Touch controllers | Passed | Both maps at 60, 72, 90 and 120 physics ticks per second. These are simulated rates. No rendered frame rates were measured. |
| Quest game data | Passed on Linux | The Meta Quest preset exported an Android resource pack. Its scenes, navigation, terrain and simulated XR worked in a Linux host with the vendor extension loaded. |
| Android APK and headset | Blocked | Missing Godot Android templates, project Gradle template, JDK and Android SDK tools. OpenXR startup found no active runtime and fell back to desktop. No APK, headset, stereo display or GPU performance test was completed. |

## Two fixes included in the game

- A connected controller could lose tracking and leave the last destination active. Releasing the trigger then teleported the player 3.27 m. The player now checks [pose tracking](https://docs.godotengine.org/en/stable/classes/class_xrnode3d.html) and cancels the target when tracking fails. Displacement in this test fell below 1 mm.
- A collision adjustment lowered a simulated 1.70 m headset to 1.41 m on the flat map. The player now compensates only for horizontal room movement. The [XR regression test](tests/xr_compatibility.gd) checks standing height after walking, sidestepping, crouching and resting.

## Blender 4.5

The saved terrain declares a minimum reader of 405/85. The original uses 405/91 and [Blender 4.5.17](https://raw.githubusercontent.com/blender/blender/blender-v4.5-release/source/blender/blenkernel/BKE_blender_version.h) uses 405/92. These are internal file versions. The header clears the minimum version check. [Blender's compatibility guidance](https://docs.blender.org/manual/en/4.5/files/blend/compatibility.html) explains the remaining risk of data loss when opening newer files. The script arguments were checked against the 4.5 [file operators](https://docs.blender.org/api/4.5/bpy.ops.wm.html), [glTF export](https://docs.blender.org/api/4.5/bpy.ops.export_scene.html), [glTF import](https://docs.blender.org/api/4.5/bpy.ops.import_scene.html) and [triangulation implementation](https://raw.githubusercontent.com/blender/blender/blender-v4.5-release/source/blender/python/mathutils/mathutils_geometry.cc).

1. Put the [official 4.5.17 Linux x64 archive](https://download.blender.org/release/Blender4.5/blender-4.5.17-linux-x64.tar.xz) in `~/Downloads`. Alternatively set `BLENDER_BIN` to a trusted 4.5 binary or archive.
2. From the project folder run **`./test-compatibility.sh`**. It checks the supplied 5.3 file, independently rebuilds the original 4.5 campus, reopens the native result, reimports the GLB and runs the Godot tests. The terminal prints the log directory. A validated 4.5 copy stays under `builds/compatibility/blender-4.5.*/terrain/`. The installed game and original stay unchanged.

With `--installed`, the same process passed twice using the local 5.3.1 executable and a fresh extraction of its archive. The [terrain checks](builds/terrain/checks.txt) include the input and output hashes.

## Quest

The editor confirmed ARM64, Gradle, OpenXR and the Meta plugin during export. Quest 2, Quest 3 and Quest Pro flags were enabled. Quest 1 was disabled. The Android pack alone could not load a native extension on Linux. The separate test host supplied the Linux plugin and loaded all game resources from the pack. The [vendor plugin](https://godotengine.org/article/godot-xr-update-may-2026/) uses Gradle for its Android library.

For a device check, use [Godot's XR deployment guide](https://docs.godotengine.org/en/stable/tutorials/xr/deploying_to_android.html) and the [project build steps](README.md#android--meta-quest-build). Verify stereo rendering, the seven Touch bindings, tracking loss and recovery, head height, slopes and frame timing on the target headset. Building gaps and the approximate map fit were left as requested.
