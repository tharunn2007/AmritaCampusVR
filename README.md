# Amrita Campus VR

The Godot 4.7.2 / OpenXR campus walkthrough now loads `assets/campus_terrain.glb`. The flat `source/campus.blend` and `assets/campus.glb` are unchanged. The terrain uses real Copernicus heights and an approximate center-and-true-north alignment.

Open [TERRAIN.md](TERRAIN.md) for Blender rebuilds, hand edits, and Godot export settings. The editable result is `builds/terrain/campus_terrain.blend`. The [local building review](builds/terrain/building_review.html) locates the largest gaps and burial depths.

## Play on this computer

Run `./play-desktop.sh` for the terrain, or `./play-desktop.sh -- --flat-campus` to compare with the flat model. For development, open `project.godot` in Godot and press F6/F5. The launcher explicitly disables XR for desktop preview. Use `./open-editor.sh` to edit the project.

For an offline Linux x86-64 copy, extract `builds/AmritaCampusVR-Linux.tar.gz` and run `./Play.sh` in the extracted folder. It includes the local Godot executable and game pack. Run `./build-desktop.sh` to rebuild it after changing the game.

The launchers use `~/Downloads/Godot_v4.7.2-stable_linux.x86_64` by default. If it's unavailable, they look for `godot` or `godot4` on your PATH, then `~/.local/bin/godot`. To override this selection, run `GODOT_BIN=/path/to/godot ./play-desktop.sh`.

- WASD or arrow keys: move forward, backward, strafe, or combine keys diagonally, relative to the view. Walking speed is 4.317 metres/second.
- Hold Left Ctrl while moving: sprint at 5.612 metres/second in any direction (release to walk). Diagonal movement keeps the same speed. These approximate Minecraft walking/sprinting speeds: https://minecraft.wiki/w/Sprinting
- Mouse: look around. Looking up or down does not reduce movement speed.
- Q/E: turn 30 degrees.
- Hold T: aim the teleport ray; release T: teleport if a green landing ring appears.
- R: return to the starting location.
- Escape: release the mouse; click to capture it again.

## Quest controls

- Left thumbstick: movement in any direction relative to your view, at up to 4.317 metres/second.
- Hold the left thumbstick click while moving: sprint at up to 5.612 metres/second. Release the click to walk. Partial thumbstick deflection gives proportional speed.
- Right thumbstick left/right: 30-degree snap turn; release to centre before another turn.
- Hold right trigger: aim teleport; release: teleport to clear ground.
- Y: return to start.
- Head and controllers use OpenXR tracking. A short help panel is attached to the left controller.

Teleportation stops at walls, rejects building roofs and destinations without capsule clearance. Smooth movement uses a colliding capsule and gravity. Room-scale motion repositions the capsule beneath the head; physically moving your head through a virtual wall cannot be prevented by software.

## Android / Meta Quest build

The existing **Meta Quest** preset uses the same terrain, ARM64, OpenXR, the Meta vendor plugin, Gradle and the Compatibility renderer. The portable Linux package runs on desktop. This checkout has no terrain APK. The Android SDK and Godot Android export templates were unavailable during terrain validation.

To build an APK on a configured machine, follow [Godot’s Android XR setup](https://docs.godotengine.org/en/stable/tutorials/xr/deploying_to_android.html). Install the matching export and Gradle build templates, configure the JDK and Android SDK, and export **Meta Quest** from the editor. The `./build-quest.sh` launcher uses its own editor configuration in `builds/editor-config`. With developer mode and authorized USB debugging enabled, install the resulting debug build with

```sh
adb install -r builds/amrita-campus-quest.apk
```

Open **Amrita Campus VR** from Unknown Sources. A real headset test is required to validate tracking, comfort, frame rate, and the exact Quest model/runtime. No headset was used during development.

## Model and scope

The source has 267 meshes and 3,714 vertices. The draped Blender copy retains all 118 buildings, 58 roads, 25 paths, 14 areas, 51 restriction overlays and the Ground material. One Blender unit equals one Godot metre. Buildings remain rigid at the mean terrain height under each footprint. Gaps and intersections on slopes remain visible for manual review.

Runtime materials distinguish roads, paths, buildings and vegetation. Restriction polygons are map annotations, hidden in the Blender copy and omitted from the game by default. Named building labels appear within 160 metres. The starting XY location is unchanged. The player now spawns at the local terrain height.

No multiplayer, combat, quests, real-world GPS positioning or online services are included.

## Validation and maintenance

See the [compatibility report](COMPATIBILITY.md) for the tested versions, the two XR fixes and the remaining Blender 4.5 and Quest checks. Run `./test-compatibility.sh` with a local Blender 4.5 Linux archive, or use `./test-compatibility.sh --installed` to test another installed version in a temporary copy.

```sh
./play-desktop.sh --headless --script res://tests/navigation.gd
./play-desktop.sh --headless --fixed-fps 60 --script res://tests/terrain.gd
./play-desktop.sh --headless --fixed-fps 60 --script res://tests/xr_compatibility.gd
```

The suites cover movement, 119 colliders, wall blocking, slope traversal, the landing ring, ground contact and clearances under the visible map layers. `builds/desktop-preview.png` is the earlier flat preview. `builds/terrain/overview.png` is a Blender render of the terrain GLB.

Rebuild the draped asset with `./build-terrain.sh`. The previous `tools/export_campus.py` script targets the separate flat model only.

The source and builds folders are ignored by Godot's asset importer. `assets/model_report.json` records source mesh bounds. Regenerated GLB files are imported automatically by Godot.

## Reference movement and sky adaptation

Movement is adapted from the Godot 3/OpenVR tutorial in `inpire.zip` to Godot 4.7/OpenXR: head-relative locomotion, radial thumbstick deadzone rescaling, a movement vignette in VR, and straight-ray point-and-teleport (25 metres). Aim down at clear ground, then release the trigger/T to teleport. The left stick controls locomotion and right stick controls snap turning. Keyboard navigation and sprint controls still work.

The deadzone remains 0.18 for Quest thumbsticks; input is smoothly rescaled from zero outside it. Analog speed, walking/sprinting rates, building collisions, and the vertical-look heading correction are retained. The vignette fades in during artificial VR movement and out when stopping; it is generated with shader code. The background uses the reference's ocean sky panorama, which is decorative and not the actual surroundings of Amrita.

The only visual asset copied from the ZIP is `assets/environment/ocean_sky.hdr`. No other scene, model, font, object texture, audio, or legacy plugin was imported. Code attribution and the archive's sky credit are in `third_party/`. The desktop render and automated checks do not replace an on-headset check of the vignette and controls.
