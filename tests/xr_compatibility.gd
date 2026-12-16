extends SceneTree
## Run headlessly with --xr-mode off. No headset, rendering or native OpenXR required.
## The test uses the real campus scene and Godot XR nodes with synthetic input.

class SimulatedInterface extends XRInterfaceExtension:
	var head_position := Vector3(0, 1.7, 0)
	func _get_name() -> StringName:
		return &"OpenXR"
	func _get_capabilities() -> int:
		return XRInterface.XR_STEREO
	func _is_initialized() -> bool:
		return true
	func _get_camera_transform() -> Transform3D:
		return Transform3D(Basis.IDENTITY, head_position)
	func _get_view_count() -> int:
		return 2
	func _get_render_target_size() -> Vector2:
		return Vector2(640, 480)
	func _process() -> void:
		pass

var simulation := SimulatedInterface.new()
var head := XRPositionalTracker.new()
var left := XRControllerTracker.new()
var right := XRControllerTracker.new()
var valid_aim := true
var failed := false

func _initialize() -> void:
	call_deferred("run")

func check(ok: bool, description: String) -> void:
	if ok:
		print("PASS: ", description)
	else:
		failed = true
		push_error(description)

func check_bindings() -> void:
	var action_map = load("res://openxr_action_map.tres")
	var needed := {
		"left/input/thumbstick": "primary",
		"right/input/thumbstick": "primary",
		"left/input/thumbstick/click": "primary_click",
		"left/input/y/click": "by_button",
		"right/input/trigger/value": "trigger",
		"left/input/aim/pose": "aim_pose",
		"right/input/aim/pose": "aim_pose",
	}
	for profile in action_map.interaction_profiles:
		if profile.interaction_profile_path == "/interaction_profiles/oculus/touch_controller":
			for binding in profile.bindings:
				var path: String = binding.binding_path.trim_prefix("/user/hand/")
				if needed.get(path, "") == binding.action.resource_name:
					needed.erase(path)
	check(needed.is_empty(), "Touch profile has the seven required bindings. Missing %s" % str(needed))

func update_tracking() -> void:
	head.set_pose(&"default", simulation._get_camera_transform(),
		Vector3.ZERO, Vector3.ZERO, XRPose.XR_TRACKING_CONFIDENCE_HIGH)
	left.set_pose(&"aim", Transform3D(Basis.IDENTITY, Vector3(-0.2, 1.25, -0.2)),
		Vector3.ZERO, Vector3.ZERO, XRPose.XR_TRACKING_CONFIDENCE_HIGH)
	if valid_aim:
		right.set_pose(&"aim", Transform3D(Basis(Vector3.RIGHT, -0.4), Vector3(0.2, 1.25, -0.2)),
			Vector3.ZERO, Vector3.ZERO, XRPose.XR_TRACKING_CONFIDENCE_HIGH)
	else:
		right.invalidate_pose(&"aim")

func ticks(count: int) -> void:
	for i in count:
		await physics_frame

func exercise(p) -> void:
	check(p.xr_active and p.head is XRCamera3D and root.use_xr, "Started in XR mode")
	check(p.is_on_floor() and absf(p.capsule.shape.height - 1.7) < 0.001, "Grounded using tracked head height")
	check(p.right.get_has_tracking_data() and p.left.get_has_tracking_data(), "Both aim poses have tracking data")
	var start: Vector3 = p.global_position
	left.set_input(&"primary", Vector2(0.1, 0))
	await ticks(4)
	check(p.global_position.distance_to(start) < 0.01, "Stick drift produces no motion")
	var steps := roundi(Engine.physics_ticks_per_second * 0.25)
	left.set_input(&"primary", Vector2(0, 1))
	await ticks(steps)
	var walk: float = start.z - p.global_position.z
	check(walk > 0.85 and walk < 1.3 and p.comfort_overlay.visible, "Forward walking engages the comfort vignette")
	var middle: Vector3 = p.global_position
	left.set_input(&"primary_click", true)
	await ticks(steps)
	var sprint: float = middle.z - p.global_position.z
	check(sprint > walk * 1.15 and sprint < walk * 1.5, "Stick click increases travel over the same time")
	left.set_input(&"primary_click", false)
	left.set_input(&"primary", Vector2.ZERO)
	left.set_input(&"by_button", true)
	await ticks(2)
	left.set_input(&"by_button", false)
	await ticks(steps + 10)
	check(p.global_position.distance_to(start) < 0.01 and not p.comfort_overlay.visible, "Y returns to start and the vignette fades")
	var pivot: Vector3 = p.head.global_position
	right.set_input(&"primary", Vector2.RIGHT)
	await ticks(10)
	check(absf(p.origin.rotation_degrees.y + 30) < 0.01 and pivot.distance_to(p.head.global_position) < 0.01,
		"Holding the right stick produces one 30 degree turn around the head")
	right.set_input(&"primary", Vector2.ZERO)
	await ticks(3)
	right.set_input(&"primary", Vector2.LEFT)
	await ticks(3)
	right.set_input(&"primary", Vector2.ZERO)
	check(absf(p.origin.rotation_degrees.y) < 0.01, "Centering the stick enables a new turn")
	right.set_input(&"trigger", 1.0)
	await ticks(4)
	check(p.target_valid and p.marker.visible and p.beam.visible, "Tracked trigger displays a valid destination")
	valid_aim = false
	await ticks(3)
	check(p.right.get_is_active() and not p.right.get_has_tracking_data(), "Tracking can fail with the controller connected")
	check(not p.target_valid and not p.marker.visible and not p.beam.visible, "Lost tracking clears the destination, ring and beam")
	right.set_input(&"trigger", 0.0)
	await ticks(5)
	var drift: float = p.global_position.distance_to(start)
	check(drift < 0.01, "No stale teleport after loss of tracking (%.5f m displacement)" % drift)
	valid_aim = true
	await ticks(4)
	right.set_input(&"trigger", 1.0)
	await ticks(4)
	var target: Vector3 = p.target
	check(p.target_valid and p.landing_clear(target) and p.marker.visible, "A new aim works after tracking recovers")
	right.set_input(&"trigger", 0.0)
	await ticks(20)
	check(p.is_on_floor() and p.global_position.distance_to(target) < 0.1 and p.global_position.distance_to(start) > 2.0,
		"Releasing a tracked trigger teleports to the marked ground")
	check(not p.marker.visible and not p.beam.visible, "Aim visuals disappear after landing")
	var landed: Vector3 = p.global_position
	simulation.head_position = Vector3(0.2, 1.15, 0)
	await ticks(10)
	check(absf(p.capsule.shape.height - 1.15) < 0.001 and absf(p.global_position.x - landed.x - 0.2) < 0.005,
		"The capsule follows a 20 cm sidestep and a crouch")
	simulation.head_position = Vector3(0, 1.7, 0)
	await ticks(2 * Engine.physics_ticks_per_second)
	check(absf(p.origin.position.y) < 0.001 and absf(p.capsule.shape.height - 1.7) < 0.001
		and p.global_position.distance_to(landed) < 0.01, "Standing height is stable after moving and resting")

func run() -> void:
	for arg in OS.get_cmdline_user_args():
		if arg.begins_with("--physics-hz="):
			Engine.physics_ticks_per_second = int(arg.get_slice("=", 1))
	print("Simulated XR input, %d physics ticks/s" % Engine.physics_ticks_per_second)
	var native := XRServer.find_interface(&"OpenXR")
	if native != null and native.is_initialized():
		push_error("Run this test with --xr-mode off")
		quit(1)
		return
	check_bindings()
	if native != null:
		XRServer.remove_interface(native)
	XRServer.add_interface(simulation)
	XRServer.primary_interface = simulation
	head.type = XRServer.TRACKER_HEAD
	head.name = &"head"
	left.name = &"left_hand"
	right.name = &"right_hand"
	left.hand = XRPositionalTracker.TRACKER_HAND_LEFT
	right.hand = XRPositionalTracker.TRACKER_HAND_RIGHT
	for tracker in [head, left, right]:
		XRServer.add_tracker(tracker)
	physics_frame.connect(update_tracking)
	var world = load("res://main.tscn").instantiate()
	root.add_child(world)
	await ticks(Engine.physics_ticks_per_second)
	await exercise(world.player)
	physics_frame.disconnect(update_tracking)
	world.queue_free()
	await process_frame
	for tracker in [head, left, right]:
		XRServer.remove_tracker(tracker)
	XRServer.primary_interface = null
	XRServer.remove_interface(simulation)
	if native != null:
		XRServer.add_interface(native)
	if not failed:
		print("SIMULATED_XR_TESTS_OK")
	quit(1 if failed else 0)
