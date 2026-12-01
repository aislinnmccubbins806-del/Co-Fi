class_name CofAiLevelData
extends RefCounted

const LEVELS := [
	{
		"id": "meadow-01", "name": "Mosslight Crossing", "theme": "meadow", "spawn": Vector2(96, 492), "gate": Vector2(1442, 328),
		"platforms": [Rect2(0, 550, 300, 90), Rect2(385, 480, 175, 36), Rect2(645, 405, 185, 36), Rect2(900, 475, 330, 165), Rect2(1285, 400, 230, 36)],
		"coins": [Vector2(220, 485), Vector2(438, 415), Vector2(705, 340), Vector2(970, 410), Vector2(1090, 410), Vector2(1350, 335)]
	},
	{
		"id": "observatory-02", "name": "Observatory Steps", "theme": "observatory", "spawn": Vector2(96, 492), "gate": Vector2(1450, 258),
		"platforms": [Rect2(0, 550, 260, 90), Rect2(330, 490, 165, 36), Rect2(560, 420, 150, 36), Rect2(770, 350, 150, 36), Rect2(985, 420, 195, 36), Rect2(1245, 330, 270, 36)],
		"coins": [Vector2(180, 480), Vector2(375, 425), Vector2(605, 355), Vector2(815, 285), Vector2(1030, 355), Vector2(1300, 265), Vector2(1410, 265)]
	},
	{
		"id": "cavern-03", "name": "Crystal Relay", "theme": "cavern", "spawn": Vector2(96, 492), "gate": Vector2(1435, 398),
		"platforms": [Rect2(0, 550, 300, 90), Rect2(370, 480, 145, 36), Rect2(580, 520, 155, 36), Rect2(800, 450, 170, 36), Rect2(1040, 470, 170, 36), Rect2(1280, 470, 235, 36)],
		"coins": [Vector2(230, 480), Vector2(410, 415), Vector2(625, 455), Vector2(850, 385), Vector2(1090, 405), Vector2(1330, 405), Vector2(1430, 405)]
	},
	{
		"id": "canopy-04", "name": "Lantern Canopy", "theme": "canopy", "spawn": Vector2(96, 492), "gate": Vector2(1435, 258),
		"platforms": [Rect2(0, 550, 235, 90), Rect2(300, 480, 150, 36), Rect2(515, 420, 155, 36), Rect2(735, 445, 150, 36), Rect2(950, 390, 160, 36), Rect2(1175, 330, 340, 36)],
		"coins": [Vector2(170, 480), Vector2(345, 415), Vector2(560, 355), Vector2(780, 380), Vector2(995, 325), Vector2(1220, 265), Vector2(1370, 265)]
	},
	{
		"id": "horizon-05", "name": "Horizon Bridge", "theme": "horizon", "spawn": Vector2(96, 492), "gate": Vector2(1445, 328),
		"platforms": [Rect2(0, 550, 275, 90), Rect2(340, 500, 135, 36), Rect2(540, 445, 135, 36), Rect2(740, 390, 135, 36), Rect2(940, 440, 165, 36), Rect2(1170, 380, 345, 36)],
		"coins": [Vector2(205, 480), Vector2(380, 435), Vector2(580, 380), Vector2(780, 325), Vector2(980, 375), Vector2(1210, 315), Vector2(1380, 315)]
	}
]


static func count() -> int:
	return LEVELS.size()


static func get_level(index: int) -> Dictionary:
	return LEVELS[clampi(index, 0, LEVELS.size() - 1)].duplicate(true)
