//! Reviewed procedural-material creation using native workspace-relative paths.
use serde_json::{json, Value};
use std::path::Path;
fn object(properties: Value, required: &[&str]) -> Value {
    json!({"type":"object","additionalProperties":false,"properties":properties,"required":required})
}
fn text(max: usize) -> Value {json!({"type":"string","minLength":1,"maxLength":max})}
fn number(min: f64,max: f64) -> Value {json!({"type":"number","minimum":min,"maximum":max})}
fn integer(max: i64) -> Value {json!({"type":"integer","minimum":0,"maximum":max})}
fn choices(values: &[&str]) -> Value {json!({"oneOf":values.iter().map(|v|json!({"const":v})).collect::<Vec<_>>()})}
fn color() -> Value {json!({"type":"string","minLength":7,"maxLength":7,"pattern":"^#[0-9A-Fa-f]{6}$"})}
fn identifier() -> Value {json!({"type":"string","minLength":1,"maxLength":64,"pattern":"^[A-Za-z0-9_-]+$"})}
fn parameters(node: &str) -> Value {
    match node {
        "uniform"=>json!({"color":color(),"mode":integer(1)}),
        "perlin_noise"=>json!({"scale":number(1.,256.),"disorder":number(0.,1.)}),
        "blend"=>json!({"opacity":number(0.,1.),"mode":integer(15),"alpha":integer(1)}),
        "levels"=>json!({"in_low":number(0.,1.),"in_mid":number(0.,1.),"in_high":number(0.,1.),"out_low":number(0.,1.),"out_high":number(0.,1.)}),
        "normal"=>json!({"intensity":number(0.,10.),"format":integer(1),"height_alpha":{"type":"boolean"}}),
        "output"=>json!({"identifier":identifier(),"usage":integer(9)}),
        _=>json!({}),
    }
}
const NODES: &[&str]=&["uniform","perlin_noise","blend","levels","normal","output"];
pub fn schema(tool: &str) -> Value {
    match tool {
        "graph_new"=>object(json!({"name":identifier(),"template":choices(&["empty","pbr","bricks","stone_tiles","wood","metal_plates","rusty_metal","lava","marble","wicker","fabric","ground"]),
            "size":{"oneOf":[{"const":16},{"const":32},{"const":64},{"const":128},{"const":256},{"const":512},{"const":1024}]}}), &["name","template","size"]),
        "library_list"=>object(json!({"filter":text(128),"category":text(128)}), &[]),
        "session_inspect"=>object(json!({}), &[]),
        "node_add"=>json!({"oneOf":NODES.iter().map(|node|object(json!({"def":{"const":node},"params":object(parameters(node),&[]),
            "at":{"type":"array","minItems":2,"maxItems":2,"items":number(-16384.,16384.)}}), &["def","params"])).collect::<Vec<_>>()}),
        "node_connect"=>object(json!({"from":integer(2147483647),"to":integer(2147483647),"fromPort":identifier(),"toPort":identifier()}), &["from","to"]),
        "node_param"=>{
            // Parameter names may be shared across nodes; native validation still
            // owns compatibility with the selected node. Values remain bounded.
            let mut params=serde_json::Map::new();
            for node in NODES {params.extend(parameters(node).as_object().unwrap().clone());}
            json!({"oneOf":params.into_iter().map(|(param,rule)|object(json!({"id":integer(2147483647),"param":{"const":param},"value":rule}), &["id","param","value"])).collect::<Vec<_>>()})
        },
        "package_save"=>object(json!({"path":text(1024)}), &["path"]),
        "outputs_export"=>object(json!({"dir":text(1024),"format":{"const":"png"},"depth":{"const":8},"pattern":{"const":"$(identifier)"}}), &["dir","format","depth","pattern"]),
        _=>json!({"not":{}}),
    }
}
fn safe_identifier(value: &str) -> bool {
    !value.is_empty() && value.len()<=64 && value.bytes().all(|c|c.is_ascii_alphanumeric() || matches!(c,b'_'|b'-'))
}
fn literal_values(args: &Value) -> bool {
    if let Some(map)=args.as_object() {
        for (key,value) in map {
            if matches!(key.as_str(),"name"|"identifier"|"fromPort"|"toPort") && !value.as_str().is_some_and(safe_identifier) {return false;}
            if key=="color" && !valid_color(value) {return false;}
            if !literal_values(value) {return false;}
        }
    }
    true
}
fn valid_color(value: &Value) -> bool {
    value.as_str().is_some_and(|s|s.len()==7 && s.starts_with('#') && s[1..].bytes().all(|b|b.is_ascii_hexdigit()))
}
pub fn file_arguments(root: &Path, tool: &str, args: &Value) -> Result<Value,&'static str> {
    if !crate::cadcraft::matches(args,&schema(tool)) || !literal_values(args) {return Err("unsupported MaterialCraft arguments; use the restricted schema");}
    if tool=="node_param" && ((args["param"]=="color" && !valid_color(&args["value"]))
        || (args["param"]=="identifier" && !args["value"].as_str().is_some_and(safe_identifier))) {return Err("invalid MaterialCraft color or output identifier");}
    match tool {
        "package_save"=>crate::craft_paths::relative_arguments(root,args,"path",&["sbs","mcraft"],false),
        "outputs_export"=>crate::craft_paths::relative_arguments(root,args,"dir",&[],true),
        _=>Ok(args.clone()),
    }
}

#[cfg(test)] mod tests {
    use super::*;
    #[test] fn relative_files_and_output_identifiers_are_bounded() {
        let root=Path::new("C:/workspace");
        assert!(file_arguments(root,"package_save",&json!({"path":"material.mcraft"})).is_ok());
        for path in ["../outside.mcraft","C:/outside.mcraft","/outside.mcraft","a\\b.mcraft","a:stream.mcraft","no-extension"] {
            assert!(file_arguments(root,"package_save",&json!({"path":path})).is_err());
        }
        for value in ["../escape","a/b","a:stream",""] {
            assert!(file_arguments(root,"node_param",&json!({"id":1,"param":"identifier","value":value})).is_err());
        }
        assert!(file_arguments(root,"node_add",&json!({"def":"bitmap","params":{}})).is_err());
        assert!(file_arguments(root,"node_add",&json!({"def":"uniform","params":{"color":"#94e2d5"}})).is_ok());
        assert!(file_arguments(root,"graph_new",&json!({"name":"test","template":"pbr","size":8192})).is_err());
    }
}
