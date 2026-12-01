extends Control

const MEADOW_SCENE := preload("res://scenes/meadow.tscn")
const SAVE_PATH := "user://cof-ai-save-v1.json"

var workspace_input: LineEdit
var status_label: Label
var summary_label: Label
var quest_label: Label
var companion_label: Label
var cli_path := "companion"
var current_quest_id := ""
var current_quest_status := ""
var save_data: Dictionary = {
	"version": 1,
	"companionMood": "curious",
	"companionEnergy": 50,
	"levelId": "meadow-01",
	"unlockedSections": ["start"],
	"coins": 0,
	"completedQuests": [],
	"lastQuestId": null,
	"selectedCharacter": 0,
	"levelIndex": 0,
	"updatedAt": ""
}


func _ready() -> void:
	cli_path = OS.get_environment("COMPANION_CLI")
	if cli_path.is_empty():
		cli_path = "companion"
	_load_save()
	_build_ui()
	_refresh_companion_card()


func _build_ui() -> void:
	var background := ColorRect.new()
	background.color = Color("090d1b")
	background.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	add_child(background)
	var column := VBoxContainer.new()
	column.set_anchors_preset(Control.PRESET_CENTER)
	column.position = Vector2(-500, -320)
	column.size = Vector2(1000, 640)
	column.add_theme_constant_override("separation", 13)
	add_child(column)
	var brand := Label.new()
	brand.text = "COF-AI  /  LOCAL DEV COMPANION"
	brand.add_theme_font_size_override("font_size", 17)
	brand.add_theme_color_override("font_color", Color("72e4d2"))
	column.add_child(brand)
	var heading := Label.new()
	heading.text = "Take one small step."
	heading.add_theme_font_size_override("font_size", 38)
	heading.add_theme_color_override("font_color", Color("fff3d1"))
	column.add_child(heading)
	var intro := Label.new()
	intro.text = "Cof-Ai reads safe local signals, suggests one next quest, and keeps a small place for your momentum to land."
	intro.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	intro.add_theme_font_size_override("font_size", 16)
	intro.add_theme_color_override("font_color", Color("b8bed1"))
	column.add_child(intro)
	var project_row := HBoxContainer.new()
	project_row.add_theme_constant_override("separation", 10)
	column.add_child(project_row)
	var field_label := Label.new()
	field_label.text = "PROJECT FOLDER"
	field_label.custom_minimum_size = Vector2(140, 42)
	field_label.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	field_label.add_theme_color_override("font_color", Color("ffc76b"))
	project_row.add_child(field_label)
	workspace_input = LineEdit.new()
	workspace_input.placeholder_text = "Absolute path to a local project folder"
	workspace_input.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	workspace_input.custom_minimum_size.y = 42
	workspace_input.text = OS.get_environment("COMPANION_WORKSPACE")
	project_row.add_child(workspace_input)
	var action_row := HBoxContainer.new()
	action_row.add_theme_constant_override("separation", 10)
	column.add_child(action_row)
	_add_button(action_row, "Sweep project", _on_sweep_pressed, 190)
	_add_button(action_row, "Enter Meadow 01", _on_enter_pressed, 190)
	_add_button(action_row, "Accept quest", _on_accept_pressed, 155)
	_add_button(action_row, "Complete quest", _on_complete_pressed, 165)
	_add_button(action_row, "Skip quest", _on_skip_pressed, 135)
	status_label = Label.new()
	status_label.text = "Ready locally. CLI: %s" % cli_path
	status_label.add_theme_color_override("font_color", Color("8fa0bd"))
	column.add_child(status_label)
	var character_row := HBoxContainer.new()
	character_row.add_theme_constant_override("separation", 10)
	column.add_child(character_row)
	var character_label := Label.new()
	character_label.text = "PLAY AS"
	character_label.custom_minimum_size = Vector2(140, 34)
	character_label.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	character_label.add_theme_color_override("font_color", Color("ffc76b"))
	character_row.add_child(character_label)
	_add_button(character_row, "Teal fox", _select_character.bind(0), 130)
	_add_button(character_row, "Developer", _select_character.bind(1), 130)
	_add_button(character_row, "Firefly bot", _select_character.bind(2), 130)
	var cards := HBoxContainer.new()
	cards.size_flags_vertical = Control.SIZE_EXPAND_FILL
	cards.add_theme_constant_override("separation", 14)
	column.add_child(cards)
	var companion_panel := _panel()
	companion_panel.custom_minimum_size = Vector2(220, 240)
	cards.add_child(companion_panel)
	var companion_box := VBoxContainer.new()
	companion_panel.add_child(companion_box)
	companion_box.add_child(_section_label("COMPANION"))
	companion_label = Label.new()
	companion_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	companion_label.size_flags_vertical = Control.SIZE_EXPAND_FILL
	companion_box.add_child(companion_label)
	var summary_panel := _panel()
	summary_panel.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	cards.add_child(summary_panel)
	var summary_box := VBoxContainer.new()
	summary_panel.add_child(summary_box)
	summary_box.add_child(_section_label("PROJECT STATE"))
	summary_label = Label.new()
	summary_label.text = "Choose a folder and sweep when you want a local project summary."
	summary_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	summary_label.size_flags_vertical = Control.SIZE_EXPAND_FILL
	summary_box.add_child(summary_label)
	var quest_panel := _panel()
	quest_panel.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	cards.add_child(quest_panel)
	var quest_box := VBoxContainer.new()
	quest_panel.add_child(quest_box)
	quest_box.add_child(_section_label("NEXT QUEST"))
	quest_label = Label.new()
	quest_label.text = "Sweep a project to receive one evidence-linked quest."
	quest_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	quest_label.size_flags_vertical = Control.SIZE_EXPAND_FILL
	quest_box.add_child(quest_label)
	var footnote := Label.new()
	footnote.text = "Meadow controls: A/D or arrows to move · Space, W, or Up to jump · Esc returns here"
	footnote.add_theme_color_override("font_color", Color("8fa0bd"))
	column.add_child(footnote)


func _panel() -> PanelContainer:
	var panel := PanelContainer.new()
	var style := StyleBoxFlat.new()
	style.bg_color = Color("131a2d")
	style.border_color = Color("303b59")
	style.set_border_width_all(1)
	style.set_corner_radius_all(8)
	style.set_content_margin_all(16)
	panel.add_theme_stylebox_override("panel", style)
	return panel


func _section_label(text: String) -> Label:
	var label := Label.new()
	label.text = text
	label.add_theme_font_size_override("font_size", 14)
	label.add_theme_color_override("font_color", Color("72e4d2"))
	return label


func _add_button(parent: Container, text: String, callback: Callable, width: float) -> void:
	var button := Button.new()
	button.text = text
	button.custom_minimum_size = Vector2(width, 42)
	button.pressed.connect(callback)
	parent.add_child(button)


func _on_sweep_pressed() -> void:
	var workspace := workspace_input.text.strip_edges()
	if workspace.is_empty():
		status_label.text = "Choose a project folder path first."
		return
	var init_result := _run_cli(["init", "--workspace", workspace])
	if not init_result.ok:
		status_label.text = init_result.message
		return
	var sweep_result := _run_cli(["sweep", "--workspace", workspace])
	if not sweep_result.ok:
		status_label.text = sweep_result.message
		return
	var quest_result := _run_cli(["next-quest", "--workspace", workspace])
	if not quest_result.ok:
		status_label.text = quest_result.message
		return
	_show_sweep(sweep_result.data, quest_result.data)
	status_label.text = "Sweep complete. Cof-Ai did not change source files."


func _show_sweep(project_state: Dictionary, quest: Dictionary) -> void:
	var signals: Dictionary = project_state.get("signals", {})
	var evidence: Array = project_state.get("evidence", [])
	summary_label.text = "%s\n\nOpen checklist items: %s\nGit changes: %s\n\nEvidence\n%s" % [project_state.get("summary", "Sweep complete."), str(signals.get("unfinishedTasks", 0)), str(signals.get("uncommittedChanges", 0)), "\n".join(evidence.slice(0, 5))]
	current_quest_id = str(quest.get("id", ""))
	current_quest_status = str(quest.get("status", "proposed"))
	quest_label.text = "%s\n\n%s\n\nWhy: %s\nStatus: %s" % [quest.get("title", "Quest ready"), quest.get("description", ""), quest.get("reason", ""), current_quest_status]


func _on_enter_pressed() -> void:
	var meadow = MEADOW_SCENE.instantiate()
	meadow.saved_coins = int(save_data.get("coins", 0))
	meadow.quest_title = _current_quest_title()
	meadow.level_index = int(save_data.get("levelIndex", 0))
	meadow.character_index = int(save_data.get("selectedCharacter", 0))
	meadow.coin_collected.connect(_on_coin_collected)
	meadow.level_finished.connect(_on_level_finished)
	meadow.return_requested.connect(_on_meadow_return_requested)
	meadow.name = "MeadowRun"
	get_tree().root.add_child(meadow)
	visible = false


func _current_quest_title() -> String:
	if current_quest_id.is_empty():
		return "Explore the meadow"
	return quest_label.text.split("\n", false)[0]


func _on_coin_collected(total: int) -> void:
	save_data["coins"] = total
	save_data["companionMood"] = "encouraged"
	save_data["companionEnergy"] = mini(100, int(save_data["companionEnergy"]) + 2)
	_save_game()


func _on_level_finished(finished_level: int, final_level: bool) -> void:
	save_data["companionMood"] = "celebrating"
	save_data["unlockedSections"] = ["start", "meadow-%d" % (finished_level + 1)]
	save_data["companionEnergy"] = 100
	save_data["levelIndex"] = min(finished_level + 1, CofAiLevelData.count() - 1)
	_save_game()
	if final_level:
		status_label.text = "Five paths complete. Your coding quest stays yours to complete when its criteria are met."


func _on_meadow_return_requested(message: String) -> void:
	var run := get_tree().root.get_node_or_null("MeadowRun")
	if run != null:
		run.queue_free()
	visible = true
	status_label.text = message
	_refresh_companion_card()


func _on_accept_pressed() -> void:
	_update_quest("accept")


func _on_complete_pressed() -> void:
	_update_quest("complete")


func _on_skip_pressed() -> void:
	_update_quest("skip")


func _select_character(index: int) -> void:
	save_data["selectedCharacter"] = clampi(index, 0, 2)
	_save_game()
	var names := ["Teal fox", "Developer", "Firefly bot"]
	status_label.text = "%s selected for the next meadow run." % names[int(save_data["selectedCharacter"])]


func _update_quest(action: String) -> void:
	if current_quest_id.is_empty():
		status_label.text = "Sweep a project and create a quest first."
		return
	var workspace := workspace_input.text.strip_edges()
	if workspace.is_empty():
		status_label.text = "Choose the quest workspace first."
		return
	var result := _run_cli([action, current_quest_id, "--workspace", workspace])
	if not result.ok:
		status_label.text = result.message
		return
	current_quest_status = str(result.data.get("status", current_quest_status))
	quest_label.text = "%s\n\n%s\n\nStatus: %s" % [str(result.data.get("title", "Quest")), str(result.data.get("description", "")), current_quest_status]
	if action == "complete":
		save_data["companionMood"] = "celebrating"
		if not save_data["completedQuests"].has(current_quest_id):
			save_data["completedQuests"].append(current_quest_id)
		save_data["lastQuestId"] = current_quest_id
		save_data["companionEnergy"] = 100
		_save_game()
		_refresh_companion_card()
	status_label.text = "Quest %s." % current_quest_status


func _run_cli(arguments: Array[String]) -> Dictionary:
	var output: Array = []
	var code := OS.execute(cli_path, PackedStringArray(arguments), output, true, false)
	var combined := str(output[0]).strip_edges() if not output.is_empty() else ""
	if code != 0:
		return {"ok": false, "message": combined if not combined.is_empty() else "Could not run companion CLI (%s). Is it installed and on PATH?" % code}
	var parsed := JSON.parse_string(combined)
	if not parsed is Dictionary:
		return {"ok": false, "message": "The companion CLI returned invalid JSON."}
	return {"ok": true, "data": parsed}


func _refresh_companion_card() -> void:
	if companion_label == null:
		return
	var mood := str(save_data.get("companionMood", "curious")).capitalize()
	var names := ["Teal fox", "Developer", "Firefly bot"]
	companion_label.text = "%s\n\nEnergy  %d / 100\nMeadow coins  %d\nCampaign level  %d / %d\nPlayer  %s\n\nThe companion stays with the work, not ahead of it." % [mood, int(save_data.get("companionEnergy", 50)), int(save_data.get("coins", 0)), int(save_data.get("levelIndex", 0)) + 1, CofAiLevelData.count(), names[clampi(int(save_data.get("selectedCharacter", 0)), 0, 2)]]


func _load_save() -> void:
	if not FileAccess.file_exists(SAVE_PATH):
		return
	var file := FileAccess.open(SAVE_PATH, FileAccess.READ)
	if file == null:
		return
	var parsed := JSON.parse_string(file.get_as_text())
	if parsed is Dictionary and int(parsed.get("version", 0)) == 1:
		for key in ["companionMood", "companionEnergy", "coins", "unlockedSections", "completedQuests", "lastQuestId", "selectedCharacter", "levelIndex", "updatedAt"]:
			if parsed.has(key):
				save_data[key] = parsed[key]


func _save_game() -> void:
	save_data["updatedAt"] = Time.get_datetime_string_from_system(true, false)
	var file := FileAccess.open(SAVE_PATH, FileAccess.WRITE)
	if file != null:
		file.store_string(JSON.stringify(save_data, "  "))
