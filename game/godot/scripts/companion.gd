extends Node2D

var target: Node2D
var mood := "curious"
var bob_time := 0.0


func _process(delta: float) -> void:
	bob_time += delta
	if is_instance_valid(target):
		var desired := target.global_position + Vector2(-52, -48 + sin(bob_time * 3.0) * 5.0)
		global_position = global_position.lerp(desired, minf(delta * 3.5, 1.0))
	queue_redraw()


func celebrate() -> void:
	mood = "celebrating"


func concern() -> void:
	mood = "concerned"


func encourage() -> void:
	mood = "encouraged"


func _draw() -> void:
	var body_color := Color("45b6af") if mood != "concerned" else Color("3d8388")
	draw_circle(Vector2(0, 3), 18, body_color)
	draw_colored_polygon(PackedVector2Array([Vector2(-15, -4), Vector2(-18, -25), Vector2(-4, -13)]), body_color)
	draw_colored_polygon(PackedVector2Array([Vector2(15, -4), Vector2(18, -25), Vector2(4, -13)]), body_color)
	draw_circle(Vector2(-6, 0), 4, Color("17233c"))
	draw_circle(Vector2(6, 0), 4, Color("17233c"))
	draw_circle(Vector2(-6, 0), 1.5, Color("ffc76b"))
	draw_circle(Vector2(6, 0), 1.5, Color("ffc76b"))
	draw_circle(Vector2(0, 10), 6, Color("fff3d1"))
	draw_circle(Vector2(0, 11), 3, Color("ffc76b"))
	if mood == "celebrating":
		draw_line(Vector2(-26, -22), Vector2(-31, -31), Color("ffc76b"), 3)
		draw_line(Vector2(26, -22), Vector2(31, -31), Color("ffc76b"), 3)
	elif mood == "encouraged":
		draw_circle(Vector2(25, -15), 3, Color("72e4d2"))
