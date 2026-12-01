extends CharacterBody2D

signal respawned

const SPEED := 265.0
const JUMP_VELOCITY := -510.0
const GRAVITY := 1350.0
const FRAME_SIZE := Vector2(362, 362)
const SPRITE_SHEET := preload("res://assets/characters/cof-ai-player-select-v1.png")

var spawn_position := Vector2(96, 492)
var character_index := 0
var sprite: Sprite2D
var animation_time := 0.0


func _ready() -> void:
	collision_layer = 1
	collision_mask = 1
	_bind_key("cof_move_left", KEY_A)
	_bind_key("cof_move_left", KEY_LEFT)
	_bind_key("cof_move_right", KEY_D)
	_bind_key("cof_move_right", KEY_RIGHT)
	_bind_key("cof_jump", KEY_SPACE)
	_bind_key("cof_jump", KEY_W)
	_bind_key("cof_jump", KEY_UP)
	var collision := CollisionShape2D.new()
	var shape := RectangleShape2D.new()
	shape.size = Vector2(30, 44)
	collision.shape = shape
	add_child(collision)
	sprite = Sprite2D.new()
	sprite.texture = SPRITE_SHEET
	sprite.region_enabled = true
	sprite.scale = Vector2(0.20, 0.20)
	sprite.position = Vector2(0, -10)
	add_child(sprite)
	_update_sprite(0)


func _physics_process(delta: float) -> void:
	animation_time += delta
	if not is_on_floor():
		velocity.y += GRAVITY * delta
	var direction := Input.get_axis("cof_move_left", "cof_move_right")
	velocity.x = move_toward(velocity.x, direction * SPEED, SPEED * 10.0 * delta)
	if Input.is_action_just_pressed("cof_jump") and is_on_floor():
		velocity.y = JUMP_VELOCITY
	move_and_slide()
	if global_position.y > 760:
		respawn()
	_update_sprite(direction)


func respawn() -> void:
	global_position = spawn_position
	velocity = Vector2.ZERO
	respawned.emit()


func _update_sprite(direction: float) -> void:
	var frame := 0
	if not is_on_floor():
		frame = 3
	elif absf(direction) > 0.1:
		frame = 1 + int(floor(animation_time * 8.0)) % 2
	sprite.region_rect = Rect2(frame * FRAME_SIZE.x, clampi(character_index, 0, 2) * FRAME_SIZE.y, FRAME_SIZE.x, FRAME_SIZE.y)
	if direction < -0.1:
		sprite.flip_h = true
	elif direction > 0.1:
		sprite.flip_h = false


func _bind_key(action: String, key: int) -> void:
	if not InputMap.has_action(action):
		InputMap.add_action(action)
	var event := InputEventKey.new()
	event.physical_keycode = key
	if not InputMap.action_has_event(action, event):
		InputMap.action_add_event(action, event)
