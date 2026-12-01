extends Area2D

signal reached

var active := true


func _ready() -> void:
	collision_layer = 0
	collision_mask = 1
	var collision := CollisionShape2D.new()
	var shape := RectangleShape2D.new()
	shape.size = Vector2(58, 150)
	collision.shape = shape
	add_child(collision)
	body_entered.connect(_on_body_entered)
	queue_redraw()


func _on_body_entered(body: Node2D) -> void:
	if active and body is CharacterBody2D:
		active = false
		reached.emit()


func _draw() -> void:
	draw_rect(Rect2(-25, -72, 10, 144), Color("8997ad"))
	draw_rect(Rect2(15, -72, 10, 144), Color("8997ad"))
	draw_rect(Rect2(-25, -72, 50, 10), Color("d5ba79"))
	draw_circle(Vector2(0, -88), 25, Color("ffc76b"))
	draw_circle(Vector2(0, -88), 14, Color("fff3d1"))
	draw_rect(Rect2(-36, 68, 72, 8), Color("72e4d2"))
