//! Explicit FilmCraft command contracts. No arbitrary commands or imported projects.
use serde_json::{json, Value};

const COMMANDS: &[(&str, &[&str])] = &[
    ("file.newProject", &["name"]),
    ("file.newSequence", &["name", "width", "height", "fps", "video", "audio"]),
    ("file.newColorMatte", &["color", "seconds"]),
    ("source.open", &["item"]),
    ("source.insert", &["matchSequence"]),
    ("file.saveAs", &["path"]),
    ("file.exportMedia", &["path", "format", "wait", "audio"]),
];

pub fn command_schema() -> Value {
    let variants: Vec<_> = COMMANDS.iter().map(|(id, keys)| {
        let mut properties = serde_json::Map::new();
        for key in *keys {
            let constraint = match *key {
                "name" => json!({"type":"string","minLength":1,"maxLength":128,
                    "pattern":"^[^\\u0000-\\u001f\\u007f-\\u009f]+$", "description":"At most 128 UTF-8 bytes; no control characters"}),
                "width" | "height" => json!({"type":"integer","minimum":1,"maximum":1920}),
                "fps" => json!({"type":"number","minimum":1,"maximum":60}),
                "video" => json!({"type":"integer","minimum":1,"maximum":8}),
                "audio" if *id == "file.newSequence" => json!({"type":"integer","minimum":0,"maximum":8}),
                "audio" | "matchSequence" => json!({"const":false}),
                "seconds" => json!({"type":"number","minimum":0.1,"maximum":60}),
                "color" => json!({"type":"string","pattern":"^#[0-9a-fA-F]{6}$"}),
                "item" => json!({"type":"integer","minimum":1}),
                "wait" => json!({"const":true}),
                "format" => json!({"const":"png"}),
                "path" => json!({"type":"string", "pattern":if *id == "file.saveAs" {"\\.fcproj$"} else {"\\.png$"},
                    "description":"Absolute path inside the selected workspace; parent must exist"}),
                _ => unreachable!(),
            };
            properties.insert((*key).into(), constraint);
        }
        json!({"type":"object","additionalProperties":false,"required":["id","params"],
            "properties":{"id":{"const":id}, "params":{"type":"object","additionalProperties":false,
                "properties":properties,"required":keys}}})
    }).collect();
    json!({"oneOf":variants})
}

pub fn validate(tool: &str, args: &Value) -> Result<(), &'static str> {
    let map = args.as_object().ok_or("FilmCraft arguments must be an object")?;
    if matches!(tool, "doc_inspect" | "project_inspect" | "sequence_inspect") {
        return if map.is_empty() { Ok(()) } else { Err("Inspection takes no arguments") };
    }
    if tool == "command_list" {
        return if map.keys().all(|k| k == "filter") && map.get("filter").is_none_or(|v| v.as_str().is_some_and(|s| s.len() <= 128)) {
            Ok(())
        } else { Err("Use command_list with an optional short filter") };
    }
    if tool != "command_run" || map.len() != 2 { return Err("Use command_run with id and params") }
    let id = args["id"].as_str().ok_or("FilmCraft command id required")?;
    let p = args["params"].as_object().ok_or("FilmCraft params object required")?;
    let keys = COMMANDS.iter().find(|(name, _)| *name == id).map(|(_, keys)| *keys)
        .ok_or("FilmCraft command is not supported by this adapter")?;
    if p.len() != keys.len() || !keys.iter().all(|k| p.contains_key(*k)) {
        return Err("FilmCraft command requires exactly the documented parameters");
    }
    for (key, value) in p {
        let valid = match key.as_str() {
            "name" => value.as_str().is_some_and(|s| !s.is_empty() && s.len() <= 128 && !s.chars().any(char::is_control)),
            "width" | "height" => value.as_u64().is_some_and(|n| (1..=1920).contains(&n)),
            "fps" => value.as_f64().is_some_and(|n| (1.0..=60.0).contains(&n)),
            "video" => value.as_u64().is_some_and(|n| (1..=8).contains(&n)),
            "audio" if id == "file.newSequence" => value.as_u64().is_some_and(|n| n <= 8),
            "audio" | "matchSequence" => value == &Value::Bool(false),
            "seconds" => value.as_f64().is_some_and(|n| (0.1..=60.0).contains(&n)),
            "color" => value.as_str().is_some_and(|s| s.len() == 7 && s.starts_with('#') && s[1..].bytes().all(|c| c.is_ascii_hexdigit())),
            "item" => value.as_u64().is_some_and(|n| n > 0),
            "wait" => value == &Value::Bool(true),
            "format" => value.as_str() == Some("png"),
            "path" => value.as_str().is_some_and(|s| {
                let extension = std::path::Path::new(s).extension().and_then(|e| e.to_str());
                extension == Some(if id == "file.saveAs" { "fcproj" } else { "png" })
            }),
            _ => false,
        };
        if !valid { return Err("Invalid or unsupported FilmCraft parameter value"); }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn rejects_implicit_files_imports_batches_and_async_export() {
        for id in ["file.open", "file.save", "file.import", "app.preferences", "source.openOther"] {
            assert!(validate("command_run", &json!({"id":id,"params":{}})).is_err());
        }
        assert!(validate("command_batch", &json!({"steps":[]})).is_err());
        let good = json!({"id":"file.exportMedia","params":{"path":"frame.png","format":"png","wait":true,"audio":false}});
        assert!(validate("command_run", &good).is_ok());
        let mut bad = good.clone(); bad["params"]["wait"] = json!(false);
        assert!(validate("command_run", &bad).is_err());
        let mut bad = good; bad["params"]["settings"] = json!({"path":"elsewhere"});
        assert!(validate("command_run", &bad).is_err());
    }
}
