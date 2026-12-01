//! Bounded CAD creation primitives. No scripts, imported drawings or live app.
use serde_json::{json, Value};
use std::path::Path;

fn object(properties: Value, required: &[&str]) -> Value {
    json!({"type":"object","additionalProperties":false,"properties":properties,"required":required})
}
fn params(command: &str) -> Option<Value> {
    let number=json!({"type":"number","minimum":-1000000,"maximum":1000000});
    let positive=json!({"type":"number","exclusiveMinimum":0,"maximum":1000000});
    let point=json!({"type":"array","minItems":2,"maxItems":2,"items":number});
    Some(match command {
        "line" => object(json!({"points":{"type":"array","minItems":2,"maxItems":256,"items":point},"closed":{"type":"boolean"}}), &["points"]),
        "circle" => object(json!({"center":point,"radius":positive}), &["center","radius"]),
        "rectang" => object(json!({"p1":point,"p2":point}), &["p1","p2"]),
        "text" => object(json!({"at":point,"text":{"type":"string","minLength":1,"maxLength":4096},"height":positive,"rotation":number}), &["at","text","height"]),
        "undo" | "redo" => object(json!({"count":{"type":"integer","minimum":1,"maximum":100}}), &["count"]),
        _ => return None,
    })
}
pub fn schema(tool: &str) -> Value {
    match tool {
        "new_drawing" => object(json!({"metric":{"type":"boolean"}}), &[]),
        "save" => object(json!({"path":{"type":"string"}}), &["path"]),
        "inspect_drawing" => object(json!({"entities":{"type":"boolean"},"limit":{"type":"integer","minimum":1,"maximum":1000}}), &["limit"]),
        "execute" => {
            let choices = ["line","circle","rectang","text","undo","redo"].iter().map(|command|
                object(json!({"command":{"const":command},"params":params(command).unwrap()}), &["command","params"])).collect::<Vec<_>>();
            json!({"oneOf":choices})
        },
        _ => json!({"not":{}}),
    }
}

// This evaluates only the fixed schema vocabulary constructed above, not arbitrary
// JSON Schema supplied by a caller. Native validation still owns CAD semantics.
pub(crate) fn matches(value: &Value, rule: &Value) -> bool {
    if let Some(choices)=rule.get("oneOf").and_then(Value::as_array) {
        return choices.iter().filter(|r|matches(value,r)).count()==1;
    }
    if let Some(expected)=rule.get("const") {return value==expected;}
    match rule["type"].as_str() {
        Some("object") => value.as_object().is_some_and(|map|
            map.iter().all(|(key,v)|rule["properties"].get(key).is_some_and(|r|matches(v,r)))
            && rule["required"].as_array().is_some_and(|keys|keys.iter().all(|key|map.contains_key(key.as_str().unwrap())))),
        Some("array") => value.as_array().is_some_and(|items|items.len()>=rule["minItems"].as_u64().unwrap() as usize
            && items.len()<=rule["maxItems"].as_u64().unwrap() as usize && items.iter().all(|v|matches(v,&rule["items"]))),
        Some("string") => value.as_str().is_some_and(|s|s.chars().count()>=rule["minLength"].as_u64().unwrap_or(0) as usize
            && s.chars().count()<=rule["maxLength"].as_u64().unwrap_or(32768) as usize && !s.contains('\0')),
        Some("boolean") => value.is_boolean(),
        Some(kind @ ("number"|"integer")) => (kind!="integer" || value.as_i64().is_some()) && value.as_f64().is_some_and(|n|
            n.is_finite() && rule.get("minimum").is_none_or(|v|n>=v.as_f64().unwrap())
            && rule.get("maximum").is_none_or(|v|n<=v.as_f64().unwrap())
            && rule.get("exclusiveMinimum").is_none_or(|v|n>v.as_f64().unwrap())),
        _ => false,
    }
}
pub fn validate(tool: &str, args: &Value) -> Result<(), &'static str> {
    if !matches(args,&schema(tool)) {return Err("unsupported CADCraft arguments; use the restricted schema");}
    if tool=="save" {
        let extension=Path::new(args["path"].as_str().unwrap()).extension().and_then(|s|s.to_str()).unwrap_or("").to_ascii_lowercase();
        if !matches!(extension.as_str(),"dxf"|"svg"|"png") {return Err("CADCraft save requires .dxf, .svg or .png");}
    }
    Ok(())
}

#[cfg(test)] mod tests {
    use super::*;
    #[test] fn bounded_creation_excludes_command_and_file_gateways() {
        assert!(validate("execute",&json!({"command":"line","params":{"points":[[0,0],[100,50]],"closed":true}})).is_ok());
        assert!(validate("execute",&json!({"command":"text","params":{"at":[0,0],"text":"label","height":5}})).is_ok());
        for args in [json!({"command":"open","params":{"path":"outside.dxf"}}),json!({"command":"circle","params":{"center":[0,0],"radius":0}}),json!({"command":"line","params":{"points":[[0,0],[1000001,0]]}}),json!({"command":"undo","params":{"mode":"back"}})] {
            assert!(validate("execute",&args).is_err());
        }
        assert!(validate("save",&json!({})).is_err());
        assert!(validate("save",&json!({"path":"x.exe"})).is_err());
        assert!(validate("inspect_drawing",&json!({"limit":1001})).is_err());
    }
}
