//! Restricted in-memory photo development; the native app advertises no file roots.
use serde_json::{json, Value};
use std::path::Path;

const CONTROLS: &[&str] = &["light.exposure","light.contrast","light.highlights","light.shadows","light.whites","light.blacks"];
pub fn schema(tool: &str) -> Value {
    let id=json!({"type":"integer","minimum":0});
    let ids=json!({"type":"array","minItems":1,"maxItems":64,"items":id});
    let (properties, required) = match tool {
        "import" => (json!({"paths":{"type":"array","minItems":1,"maxItems":8,"items":{"type":"string"}},"mode":{"const":"add"}}),vec!["paths","mode"]),
        "select_photos" => (json!({"ids":ids,"active":id,"mode":{"const":"replace"}}),vec!["ids"]),
        "get_develop" => (json!({"id":id}),vec![]),
        "list_controls" => (json!({"section":{"type":"string","maxLength":64}}),vec![]),
        "set_develop" => {
            let controls: serde_json::Map<String,Value> = CONTROLS.iter().map(|key| {
                let bound=if *key=="light.exposure" {5} else {100};
                ((*key).into(),json!({"type":"number","minimum":-bound,"maximum":bound}))
            }).collect();
            (json!({"id":id,"values":{"type":"object","minProperties":1,"additionalProperties":false,"properties":controls}}),vec!["values"])
        },
        "export" => (json!({"id":id,"path":{"type":"string"},"format":{"const":"png"},"longEdge":{"type":"integer","minimum":1,"maximum":4096}}),vec!["path","format","longEdge"]),
        _ => (json!({}),vec![]),
    };
    json!({"type":"object","additionalProperties":false,"properties":properties,"required":required})
}

pub fn validate(tool: &str, args: &Value) -> Result<(), &'static str> {
    let map=args.as_object().ok_or("expected LightCraft arguments")?;
    let contract=schema(tool);
    if map.keys().any(|key| contract["properties"].get(key).is_none())
        || contract["required"].as_array().unwrap().iter().any(|key| !map.contains_key(key.as_str().unwrap())) {
        return Err("unsupported or missing LightCraft argument; use the exposed schema");
    }
    for key in ["id","active"] {
        if map.get(key).is_some_and(|v|v.as_u64().is_none()) {return Err("photo ids must be nonnegative integers");}
    }
    if let Some(ids)=map.get("ids") {
        if !ids.as_array().is_some_and(|a| !a.is_empty() && a.len()<=64 && a.iter().all(|v|v.as_u64().is_some())) {return Err("expected 1 to 64 photo ids");}
    }
    if let Some(mode)=map.get("mode") {
        if mode != if tool=="import" {"add"} else {"replace"} {return Err("unsupported import or selection mode");}
    }
    if let Some(section)=map.get("section") {
        if !section.as_str().is_some_and(|s|s.len()<=64) {return Err("invalid control section");}
    }
    if tool=="import" {
        let inputs=map["paths"].as_array().ok_or("expected image paths")?;
        if inputs.is_empty() || inputs.len()>8 {return Err("import 1 to 8 image files");}
        for input in inputs {
            let path=Path::new(input.as_str().ok_or("expected image path")?);
            let extension=path.extension().and_then(|s|s.to_str()).unwrap_or("").to_ascii_lowercase();
            if !matches!(extension.as_str(),"png"|"jpg"|"jpeg") {return Err("import supports PNG/JPEG files only");}
            let meta=path.metadata().map_err(|_|"image unavailable")?;
            if !meta.is_file() || meta.len()>32*1024*1024 {return Err("import requires regular images at most 32 MiB each");}
        }
    }
    if tool=="set_develop" {
        let values=map["values"].as_object().ok_or("expected control values")?;
        if values.is_empty() {return Err("provide a control value");}
        for (key,value) in values {
            let bound=if key=="light.exposure" {5.0} else {100.0};
            if !CONTROLS.contains(&key.as_str()) || !value.as_f64().is_some_and(|n|n.is_finite() && n>=-bound && n<=bound) {return Err("unsupported control or out-of-range value");}
        }
    }
    if tool=="export" {
        if map["format"]!="png" || !map["longEdge"].as_u64().is_some_and(|n|(1..=4096).contains(&n)) {return Err("export requires PNG with longEdge 1..4096");}
        let path=Path::new(map["path"].as_str().ok_or("expected output path")?);
        if !path.extension().is_some_and(|s|s.eq_ignore_ascii_case("png")) {return Err("export path must end in .png");}
    }
    Ok(())
}

#[cfg(test)] mod tests {
    use super::*;
    #[test] fn rejects_external_actions_and_unbounded_settings() {
        assert!(validate("set_develop",&json!({"values":{"light.exposure":1}})).is_ok());
        for args in [json!({"settings":{}}),json!({"values":{"light.exposure":6}}),json!({"values":{"denoise.amount":1}})] {assert!(validate("set_develop",&args).is_err());}
        assert!(validate("export",&json!({"path":"x.png","format":"png","longEdge":64})).is_ok());
        for args in [json!({"path":"x.png","format":"png","longEdge":4097}),json!({"path":"x.png","format":"png","longEdge":64,"addToPhotos":true}),json!({"dir":"x"})] {assert!(validate("export",&args).is_err());}
        assert!(validate("import",&json!({"paths":[],"mode":"move"})).is_err());
    }
}
