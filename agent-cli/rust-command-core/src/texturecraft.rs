//! Structured texture painting on built-in meshes; no imports or UI bridge.
use serde_json::{json,Value};
use std::path::Path;
fn object(properties: Value, required: &[&str]) -> Value {json!({"type":"object","additionalProperties":false,"properties":properties,"required":required})}
fn number(min:f64,max:f64)->Value {json!({"type":"number","minimum":min,"maximum":max})}
fn integer(max:i64)->Value {json!({"type":"integer","minimum":0,"maximum":max})}
fn text(max:usize)->Value {json!({"type":"string","minLength":1,"maxLength":max})}
fn choices(items:&[&str])->Value {json!({"oneOf":items.iter().map(|s|json!({"const":s})).collect::<Vec<_>>()})}
fn color()->Value {json!({"type":"string","minLength":7,"maxLength":7,"pattern":"^#[0-9A-Fa-f]{6}$"})}
fn size()->Value {json!({"oneOf":[{"const":128},{"const":256},{"const":512},{"const":1024}]})}
fn identifier()->Value {json!({"type":"string","minLength":1,"maxLength":64,"pattern":"^[A-Za-z0-9_-]+$"})}
pub fn schema(tool:&str)->Value {
    match tool {
        "project_new"=>object(json!({"name":identifier(),"mesh":choices(&["material_ball","sphere","cube","rounded_cube","cylinder","torus","plane","crate"]),"resolution":size()}), &["name","mesh","resolution"]),
        "session_inspect"=>object(json!({}), &[]),
        "project_save"=>object(json!({"path":text(1024)}), &["path"]),
        "mesh_export"=>object(json!({"path":text(1024),"format":{"const":"glb"}}), &["path","format"]),
        "textures_export"=>object(json!({"dir":text(1024),"format":{"const":"png"},"size":size(),"padding":choices(&["none","dilation","dilationDefault","infinite"])}), &["dir","format","size","padding"]),
        "paint_stroke"=>object(json!({"points":{"type":"array","minItems":1,"maxItems":128,"items":{"type":"array","minItems":2,"maxItems":2,"items":number(0.,1280.),"prefixItems":[number(0.,1280.),number(0.,800.)]}},
            "viewport":{"const":[1280,800]},"color":color(),"size":number(0.1,100.),"hardness":number(0.,100.),"roughness":number(0.,1.),"metallic":number(0.,1.),"height":number(-1.,1.)}), &["points","viewport","color","size"]),
        "command_run"=>{
            let choices=[
                ("layer.add.fill",object(json!({"name":identifier(),"color":color(),"roughness":number(0.,1.),"metallic":number(0.,1.)}), &["name","color"])),
                ("layer.add.paint",object(json!({"name":identifier()}), &["name"])),
                ("layer.select",object(json!({"layer":integer(2147483647),"target":{"const":"content"}}), &["layer","target"])),
                ("layer.fill.set",object(json!({"layer":integer(2147483647),"channel":{"const":"baseColor"},"color":color()}), &["layer","channel","color"])),
                ("edit.undo",object(json!({"steps":{"type":"integer","minimum":1,"maximum":100}}), &["steps"])),
                ("edit.redo",object(json!({"steps":{"type":"integer","minimum":1,"maximum":100}}), &["steps"])),
            ];
            json!({"oneOf":choices.into_iter().map(|(id,params)|object(json!({"id":{"const":id},"params":params}), &["id","params"])).collect::<Vec<_>>()})
        },
        _=>json!({"not":{}}),
    }
}
fn literals(value:&Value)->bool {
    if let Some(map)=value.as_object() {
        for (key,v) in map {
            if key=="name" && !v.as_str().is_some_and(|s|s.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'_'|b'-'))) {return false;}
            if key=="color" && !v.as_str().is_some_and(|s|s.len()==7 && s.starts_with('#') && s[1..].bytes().all(|b|b.is_ascii_hexdigit())) {return false;}
            if !literals(v) {return false;}
        }
    }
    true
}
pub fn file_arguments(root:&Path,tool:&str,args:&Value)->Result<Value,&'static str> {
    if !crate::cadcraft::matches(args,&schema(tool)) || !literals(args) {return Err("unsupported TextureCraft arguments; use the restricted schema");}
    if tool=="paint_stroke" && args["points"].as_array().unwrap().iter().any(|point|point[1].as_f64().unwrap()>800.) {
        return Err("paint points must fit the fixed 1280x800 viewport");
    }
    match tool {
        "project_save"=>crate::craft_paths::relative_arguments(root,args,"path",&["tcraft"],false),
        "mesh_export"=>crate::craft_paths::relative_arguments(root,args,"path",&["glb"],false),
        "textures_export"=>crate::craft_paths::relative_arguments(root,args,"dir",&[],true),
        _=>Ok(args.clone()),
    }
}
#[cfg(test)] mod tests {
    use super::*;
    #[test] fn no_import_or_arbitrary_commands_and_bounded_paint() {
        let root=Path::new("C:/workspace");
        assert!(file_arguments(root,"project_save",&json!({"path":"texture.tcraft"})).is_ok());
        assert!(file_arguments(root,"project_open",&json!({"path":"texture.tcraft"})).is_err());
        assert!(file_arguments(root,"command_run",&json!({"id":"file.open","params":{}})).is_err());
        let mut stroke=json!({"points":[[640,400]],"viewport":[1280,800],"color":"#ffc45d","size":20});
        assert!(file_arguments(root,"paint_stroke",&stroke).is_ok());
        stroke["viewport"]=json!([128,128]);assert!(file_arguments(root,"paint_stroke",&stroke).is_err());
        stroke["viewport"]=json!([1280,800]);stroke["points"]=json!([[640,801]]);assert!(file_arguments(root,"paint_stroke",&stroke).is_err());
        assert!(file_arguments(root,"mesh_export",&json!({"path":"../outside.glb","format":"glb"})).is_err());
    }
}
