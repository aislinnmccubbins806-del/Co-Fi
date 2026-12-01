extends Area2D

signal collected


func _ready() -> void:
	collision_layer = 0
	collision_mask = 1
	var shape_node := CollisionShape2D.new()
	var shape := CircleShape2D.new()
	shape.radius = 15
	shape_node.shape = shape
	add_child(shape_node)
	body_entered.connect(_on_body_entered)


func _on_body_entered(body: Node2D) -> void:
	if body is CharacterBody2D:
		collected.emit()
		queue_free()


func _draw() -> void:
	draw_colored_polygon(PackedVector2Array([Vector2(0, -15), Vector2(10, -5), Vector2(10, 5), Vector2(0, 15), Vector2(-10, 5), Vector2(-10, -5)]), Color("ffc76b"))
	draw_rect(Rect2(-2, -7, 4, 14), Color("fff3d1"))

