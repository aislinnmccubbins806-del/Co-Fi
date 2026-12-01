extends Area2D

signal touched

var hazard_width := 120.0
var hazard_height := 120.0


func _ready() -> void:
	collision_layer = 0
	collision_mask = 1
	var collision := CollisionShape2D.new()
	var shape := RectangleShape2D.new()
	shape.size = Vector2(hazard_width, hazard_height)
	collision.shape = shape
	add_child(collision)
	body_entered.connect(_on_body_entered)
	queue_redraw()


func _on_body_entered(body: Node2D) -> void:
	if body is CharacterBody2D:
		touched.emit()


func _draw() -> void:
	var wave_count := maxi(1, int(hazard_width / 20.0))
	for index in range(wave_count):
		var x := -hazard_width / 2.0 + index * 20.0
		draw_colored_polygon(PackedVector2Array([Vector2(x, -hazard_height / 2.0), Vector2(x + 10, -hazard_height / 2.0 - 12), Vector2(x + 20, -hazard_height / 2.0)]), Color("4cb6d8"))
		draw_line(Vector2(x, -hazard_height / 2.0), Vector2(x + 20, -hazard_height / 2.0), Color("a7f4f2"), 2)
