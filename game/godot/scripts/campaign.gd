extends Node2D

signal coin_collected(total: int)
signal level_finished(level_index: int, final_level: bool)
signal return_requested(message: String)

const PLAYER_SCRIPT := preload("res://scripts/player_v3.gd")
const COIN_SCRIPT := preload("res://scripts/coin.gd")
const COMPANION_SCRIPT := preload("res://scripts/companion.gd")
const HAZARD_SCRIPT := preload("res://scripts/hazard.gd")
const GATE_SCRIPT := preload("res://scripts/finish_gate.gd")

var saved_coins := 0
var quest_title := "Explore the meadow"
var level_index := 0
var character_index := 0
var collected_this_run := 0
var player
var companion
var camera: Camera2D
var hud: Label
var toast: Label
var finished := false
var current_level: Dictionary
var world_nodes: Array[Node] = []


func _ready() -> void:
	_bind_key("cof_continue", KEY_N)
	_bind_key("cof_continue", KEY_ENTER)
	_load_level(level_index)
	_build_hud()
	_update_hud()


func _load_level(index: int) -> void:
	for node in world_nodes:
		if is_instance_valid(node):
			node.queue_free()
	world_nodes.clear()
	level_index = clampi(index, 0, CofAiLevelData.count() - 1)
	current_level = CofAiLevelData.get_level(level_index)
	collected_this_run = 0
	finished = false
	if is_instance_valid(player):
		player.queue_free()
	if is_instance_valid(companion):
		companion.queue_free()
	for rect in current_level["platforms"]:
		_add_platform(rect)
	for point in current_level["coins"]:
		var coin = Area2D.new()
		coin.set_script(COIN_SCRIPT)
		coin.position = point
		coin.collected.connect(_on_coin_collected)
		add_child(coin)
		world_nodes.append(coin)
	_add_hazards(current_level["platforms"])
	var gate = Area2D.new()
	gate.set_script(GATE_SCRIPT)
	gate.position = current_level["gate"]
	gate.reached.connect(_on_gate_reached)
	add_child(gate)
	world_nodes.append(gate)
	_build_player()
	_build_companion()
	toast_text("Level %d: %s" % [level_index + 1, current_level["name"]])
	queue_redraw()


func _add_platform(rect: Rect2) -> void:
	var body := StaticBody2D.new()
	body.position = rect.position + rect.size / 2.0
	body.collision_layer = 1
	body.collision_mask = 1
	var collision := CollisionShape2D.new()
	var shape := RectangleShape2D.new()
	shape.size = rect.size
	collision.shape = shape
	body.add_child(collision)
	add_child(body)
	world_nodes.append(body)


func _add_hazards(platforms: Array) -> void:
	for index in range(platforms.size() - 1):
		var current: Rect2 = platforms[index]
		var following: Rect2 = platforms[index + 1]
		var gap_start := current.end.x
		var gap_end := following.position.x
		var hazard = Area2D.new()
		hazard.set_script(HAZARD_SCRIPT)
		hazard.hazard_width = maxf(8.0, gap_end - gap_start)
		hazard.hazard_height = 120.0
		hazard.position = Vector2((gap_start + gap_end) / 2.0, 650)
		hazard.touched.connect(_on_hazard_touched)
		add_child(hazard)
		world_nodes.append(hazard)


func _build_player() -> void:
	player = CharacterBody2D.new()
	player.set_script(PLAYER_SCRIPT)
	player.character_index = character_index
	player.spawn_position = current_level["spawn"]
	player.position = current_level["spawn"]
	player.respawned.connect(_on_respawned)
	add_child(player)
	camera = Camera2D.new()
	camera.position_smoothing_enabled = true
	camera.position_smoothing_speed = 5.0
	camera.limit_left = 0
	camera.limit_right = 1520
	camera.limit_top = 0
	camera.limit_bottom = 700
	player.add_child(camera)
	camera.make_current()


func _build_companion() -> void:
	companion = Node2D.new()
	companion.set_script(COMPANION_SCRIPT)
	companion.target = player
	companion.global_position = player.global_position + Vector2(-50, -48)
	add_child(companion)


func _build_hud() -> void:
	var layer := CanvasLayer.new()
	add_child(layer)
	var panel := PanelContainer.new()
	panel.position = Vector2(18, 16)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.04, 0.06, 0.12, 0.88)
	style.border_color = Color("425170")
	style.set_border_width_all(1)
	style.set_corner_radius_all(6)
	style.set_content_margin_all(12)
	panel.add_theme_stylebox_override("panel", style)
	layer.add_child(panel)
	hud = Label.new()
	hud.add_theme_font_size_override("font_size", 16)
	hud.add_theme_color_override("font_color", Color("fff3d1"))
	panel.add_child(hud)
	toast = Label.new()
	toast.position = Vector2(360, 30)
	toast.add_theme_font_size_override("font_size", 18)
	toast.add_theme_color_override("font_color", Color("ffc76b"))
	layer.add_child(toast)


func _process(_delta: float) -> void:
	if Input.is_action_just_pressed("ui_cancel"):
		return_requested.emit("Returned from the Cof-Ai campaign.")
	if finished and Input.is_action_just_pressed("cof_continue"):
		if level_index + 1 < CofAiLevelData.count():
			_load_level(level_index + 1)
			_update_hud()
		else:
			return_requested.emit("Campaign complete. Five small paths, one step at a time.")
	queue_redraw()


func _on_coin_collected() -> void:
	collected_this_run += 1
	companion.encourage()
	coin_collected.emit(saved_coins + collected_this_run)
	toast_text("+1 meadow coin")
	_update_hud()


func _on_hazard_touched() -> void:
	if finished:
		return
	companion.concern()
	player.respawn()
	toast_text("The stream sends you back to the lantern.")


func _on_respawned() -> void:
	if not finished:
		toast_text("Try the next small jump.")


func _on_gate_reached() -> void:
	if finished:
		return
	finished = true
	companion.celebrate()
	var final_level := level_index + 1 >= CofAiLevelData.count()
	level_finished.emit(level_index, final_level)
	toast_text("%s  Press N or Enter for the next path." % ["Campaign complete!" if final_level else "Level complete!"])
	_update_hud()


func _update_hud() -> void:
	if hud == null:
		return
	var gate_text := "Find the lantern gate"
	if finished:
		gate_text = "Press N or Enter to continue" if level_index + 1 < CofAiLevelData.count() else "All five paths complete"
	hud.text = "LEVEL %d / %d  ·  %s\n%s\n\nCOINS  %d  (+%d)\n%s" % [level_index + 1, CofAiLevelData.count(), current_level.get("name", ""), quest_title, saved_coins + collected_this_run, collected_this_run, gate_text]


func toast_text(text: String) -> void:
	if toast != null:
		toast.text = text


func _bind_key(action: String, key: int) -> void:
	if not InputMap.has_action(action):
		InputMap.add_action(action)
	var event := InputEventKey.new()
	event.physical_keycode = key
	if not InputMap.action_has_event(action, event):
		InputMap.action_add_event(action, event)


func _draw() -> void:
	var camera_x := camera.global_position.x if camera != null else 640.0
	var left := camera_x - 800.0
	var palette := _palette_for_theme(str(current_level.get("theme", "meadow")))
	draw_rect(Rect2(left, 0, 1750, 760), palette["sky"])
	draw_circle(Vector2(left + 1120, 115), 58, palette["moon"])
	draw_circle(Vector2(left + 1120, 115), 49, Color("fff3d1"))
	for index in range(42):
		var star_x := left + float((index * 131) % 1700)
		var star_y := 24.0 + float((index * 71) % 300)
		draw_rect(Rect2(star_x, star_y, 2, 2), Color("ffc76b" if index % 4 == 0 else "7689b0"))
	for index in range(12):
		var hill_x := left + index * 150.0
		draw_circle(Vector2(hill_x, 510), 120, palette["hill_back"])
		draw_circle(Vector2(hill_x + 55, 540), 95, palette["hill_front"])
	for rect in current_level.get("platforms", []):
		draw_rect(rect, palette["rock"])
		draw_rect(Rect2(rect.position.x, rect.position.y, rect.size.x, 12), palette["grass"])
		draw_rect(Rect2(rect.position.x, rect.position.y, rect.size.x, 4), palette["edge"])
		for x in range(int(rect.position.x) + 16, int(rect.end.x) - 8, 34):
			draw_circle(Vector2(x, rect.position.y - 5), 2, Color("72e4d2"))


func _palette_for_theme(theme: String) -> Dictionary:
	match theme:
		"observatory":
			return {"sky": Color("151b3e"), "moon": Color("d6b466"), "hill_back": Color("263758"), "hill_front": Color("354c64"), "rock": Color("46506d"), "grass": Color("657b71"), "edge": Color("b8cc8b")}
		"cavern":
			return {"sky": Color("102d40"), "moon": Color("6ce0dc"), "hill_back": Color("164557"), "hill_front": Color("205d68"), "rock": Color("315060"), "grass": Color("3f8b83"), "edge": Color("8ae4d4")}
		"canopy":
			return {"sky": Color("252144"), "moon": Color("ffb96c"), "hill_back": Color("24454c"), "hill_front": Color("356354"), "rock": Color("3a4a54"), "grass": Color("5f9b61"), "edge": Color("b3d780")}
		"horizon":
			return {"sky": Color("3b2b50"), "moon": Color("ff9976"), "hill_back": Color("44516d"), "hill_front": Color("59647a"), "rock": Color("44475e"), "grass": Color("70956c"), "edge": Color("d4ca87")}
		_:
			return {"sky": Color("101a37"), "moon": Color("f6d794"), "hill_back": Color("1d3c48"), "hill_front": Color("244854"), "rock": Color("303954"), "grass": Color("547b61"), "edge": Color("99c47a")}
