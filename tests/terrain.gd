extends SceneTree
## Exercise the actual imported GLB + runtime physics. Run with --fixed-fps 60.
var world
var failed := false

func _initialize() -> void:
	call_deferred("run")

func check(ok: bool, description: String) -> void:
	if not ok:
		failed = true
		push_error(description)
	else:
		print("PASS: ", description)

func terrain_hit(x: float, z: float) -> Dictionary:
	var bounds: AABB = world.ground_bounds
	var ray := PhysicsRayQueryParameters3D.create(
		Vector3(x, bounds.end.y + 2.0, z), Vector3(x, bounds.position.y - 2.0, z), 1)
	return world.get_world_3d().direct_space_state.intersect_ray(ray)

func check_overlays(prefix: String, expected: int) -> void:
	var nodes: Array[Node] = world.find_children(prefix + "_*", "MeshInstance3D", true, false)
	check(nodes.size() == expected, "Imported %d %s meshes" % [expected, prefix])
	var low := INF
	var high := -INF
	var sampled := 0
	for obj: MeshInstance3D in nodes:
		var faces := obj.mesh.get_faces()
		# Sample triangle interiors to catch roads cutting through the collider.
		for i in range(0, faces.size(), 3 * maxi(1, int(faces.size() / 90.0))):
			var center := obj.to_global((faces[i] + faces[i+1] + faces[i+2]) / 3.0)
			var hit := terrain_hit(center.x, center.z)
			if hit.is_empty():
				check(false, "Missing terrain under " + str(obj.name))
				return
			var gap: float = center.y - hit.position.y
			low = minf(low, gap)
			high = maxf(high, gap)
			sampled += 1
	check(low > 0.005 and high < 0.11, "%s surface over terrain at %d points (%.4f to %.4f m)" % [prefix, sampled, low, high])

func run() -> void:
	world = load("res://main.tscn").instantiate()
	root.add_child(world)
	for frame in range(60):
		await physics_frame
	var player = world.player
	var bounds: AABB = world.ground_bounds
	check(bounds.size.y > 100.0 and bounds.size.x > 1600.0 and bounds.size.z > 1450.0, "Terrain has relief and covers the campus plus a margin")
	check(world.collision_count == 119 and player.is_on_floor(), "Player starts on the terrain with all building colliders")
	check_overlays("road", 58)
	check_overlays("path", 25)
	check_overlays("area", 14)
	var hill := terrain_hit(-600, -700)
	check(not hill.is_empty() and hill.position.y > 30, "High ground beyond the old spawn ray has collision")
	# Follow the main road uphill and back downhill, across multiple terrain cells.
	player.set_physics_process(false)
	var hit := terrain_hit(44, 533)
	player.global_position = hit.position + Vector3.UP * 0.05
	player.velocity = Vector3.ZERO
	for frame in range(20):
		player.velocity.y -= 9.8 / 60.0
		player.move_and_slide()
		await physics_frame
	var start: Vector3 = player.global_position
	var lost_floor := 0
	for sign_z in [-1.0, 1.0]:
		for frame in range(270):
			player.velocity = Vector3(0.0, 0.0, sign_z * player.WALK_SPEED)
			player.move_and_slide()
			if not player.is_on_floor():
				lost_floor += 1
			await physics_frame
		if sign_z < 0:
			check(start.z - player.global_position.z > 18 and player.global_position.y - start.y > 0.8, "Walking uphill gains elevation")
			player.head.rotation.x = -0.4
			player.update_teleport(player.head)
			check(player.target_valid and player.landing_clear(player.target), "Teleport lands on a clear slope")
			var slope := terrain_hit(player.target.x, player.target.z)
			check(not slope.is_empty() and player.marker.global_basis.y.dot(slope.normal) > 0.999, "Landing ring follows the surface normal")
	check(lost_floor == 0 and player.global_position.distance_to(start) < 0.5, "No drops or snags over a round trip on the slope")
	player.reset_home()
	check(player.global_position.distance_to(world.spawn_point) < 0.01, "Return-to-start restores ground-relative spawn")
	if not failed:
		print("TERRAIN_TESTS_OK")
	quit(1 if failed else 0)
