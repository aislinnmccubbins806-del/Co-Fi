//! Structured motion-graphics primitives. Property paths are not file paths.
use serde_json::{json, Value};
fn object(properties: Value, required: &[&str]) -> Value {
    json!({"type":"object","additionalProperties":false,"properties":properties,"required":required})
}
fn text(max: usize) -> Value { json!({"type":"string","minLength":1,"maxLength":max}) }
fn number(min: f64, max: f64) -> Value { json!({"type":"number","minimum":min,"maximum":max}) }
fn choice(values: &[&str]) -> Value { json!({"oneOf":values.iter().map(|s|json!({"const":s})).collect::<Vec<_>>()}) }
fn vector(min: f64, max: f64) -> Value {
    json!({"type":"array","minItems":2,"maxItems":2,"items":number(min,max)})
}
fn reference() -> Value { json!({"oneOf":[text(256),{"type":"integer","minimum":0,"maximum":2147483647}]}) }
pub fn schema(tool: &str) -> Value {
    let dimension=json!({"type":"integer","minimum":1,"maximum":4096});
    let time=number(0.,600.);
    let color=json!({"type":"string","minLength":7,"maxLength":7,"pattern":"^#[0-9A-Fa-f]{6}$"});
    match tool {
        "execute_command" => {
            let alternatives=[
                ("comp.new", object(json!({"name":text(256),"width":dimension,"height":dimension,"frameRate":number(1.,120.),"duration":number(0.01,600.),"background":color}), &["width","height","duration"])),
                ("layer.newSolid", object(json!({"name":text(256),"width":dimension,"height":dimension,"color":color}), &[])),
                ("layer.newText", object(json!({"name":text(256),"text":text(4096),"font":text(256),"size":number(1.,1024.),"fill":color,"position":vector(-16384.,16384.)}), &["text"])),
                ("layer.newShape", object(json!({"name":text(256),"kind":choice(&["rect","rounded","ellipse","star","polygon"]),"size":vector(1.,4096.),"position":vector(-16384.,16384.),"fill":color,"stroke":color,"strokeWidth":number(0.,256.)}), &["kind","size"])),
            ];
            json!({"oneOf":alternatives.into_iter().map(|(command,params)|object(json!({"command":{"const":command},"params":params}), &["command","params"])).collect::<Vec<_>>()})
        },
        "set_property" | "get_property" => {
            let alternatives=[("transform/opacity",number(0.,100.)),("transform/rotation",number(-36000.,36000.)),
                ("transform/position",vector(-16384.,16384.)),("transform/anchor",vector(-16384.,16384.)),
                ("transform/scale",vector(0.,10000.))];
            json!({"oneOf":alternatives.into_iter().map(|(path,value)|{
                let mut props=json!({"comp":reference(),"layer":reference(),"path":{"const":path},"time":time});
                if tool=="set_property" {props["value"]=value;}
                object(props,if tool=="set_property" {&["layer","path","value"]} else {&["layer","path"]})
            }).collect::<Vec<_>>()})
        },
        "get_layer" => object(json!({"comp":reference(),"layer":reference(),"flat":{"type":"boolean"},"depth":{"type":"integer","minimum":0,"maximum":8},"time":time}), &["layer"]),
        "get_comp" => object(json!({"comp":reference()}), &[]),
        "get_project" | "get_state" => object(json!({}), &[]),
        "open_project" => object(json!({"new":{"const":true}}), &["new"]),
        "save_project" => object(json!({"path":text(32768)}), &["path"]),
        "render_frame" => object(json!({"comp":reference(),"path":text(32768),"max_side":dimension,"inline":{"const":false},"time":time,"transparent":{"type":"boolean"}}), &["path","max_side","inline"]),
        "undo" | "redo" => object(json!({"steps":{"type":"integer","minimum":1,"maximum":100}}), &[]),
        _ => json!({"not":{}}),
    }
}
pub fn file_arguments(tool: &str, args: &Value) -> Result<Value, &'static str> {
    if !crate::cadcraft::matches(args,&schema(tool)) {return Err("unsupported EffectCraft arguments; use the restricted schema");}
    if tool=="execute_command" {
        for key in ["background","color","fill","stroke"] {
            if let Some(color)=args["params"].get(key).and_then(Value::as_str) {
                if color.len()!=7 || !color.starts_with('#') || !color[1..].bytes().all(|b|b.is_ascii_hexdigit()) {
                    return Err("EffectCraft colors require #rrggbb");
                }
            }
        }
    }
    if matches!(tool,"save_project"|"render_frame") {
        let extension=std::path::Path::new(args["path"].as_str().unwrap()).extension().and_then(|s|s.to_str()).unwrap_or("");
        if !extension.eq_ignore_ascii_case(if tool=="save_project" {"ecproj"} else {"png"}) {return Err("EffectCraft requires .ecproj save or .png render output");}
    }
    let mut files=args.clone();
    if matches!(tool,"set_property"|"get_property") {
        // Only the exact transform paths above reach here. Keep original args
        // untouched for review/dispatch; omit this semantic path from file checks.
        files.as_object_mut().unwrap().remove("path");
    }
    Ok(files)
}
#[cfg(test)] mod tests {
    use super::*;
    #[test] fn semantic_paths_do_not_enable_script_or_file_gateways() {
        let valid=json!({"layer":"Cyan","path":"transform/opacity","value":50,"time":1});
        assert!(file_arguments("set_property",&valid).unwrap().get("path").is_none());
        for args in [json!({"layer":1,"path":"C:/outside","value":50}),json!({"layer":1,"path":"transform/opacity","expression":"time*90","value":50}),json!({"layer":1,"path":"transform/opacity","value":101})] {
            assert!(file_arguments("set_property",&args).is_err());
        }
        assert!(file_arguments("execute_command",&json!({"command":"comp.new","params":{"width":64,"height":64,"duration":2}})).is_ok());
        assert!(file_arguments("execute_command",&json!({"command":"file.open","params":{"path":"x"}})).is_err());
        assert!(file_arguments("open_project",&json!({"path":"import.ecproj"})).is_err());
        assert!(file_arguments("render_frame",&json!({"path":"x.png","max_side":0,"inline":false})).is_err());
    }
}
