//! Local comparison and investigation tools, with no machine/account authority.
use serde_json::{json,Value};
use std::{fs::File,io::Read,path::Path};
fn object(properties:Value,required:&[&str])->Value {json!({"type":"object","additionalProperties":false,"properties":properties,"required":required})}
fn text(max:usize)->Value {json!({"type":"string","minLength":1,"maxLength":max})}
fn strings(max:usize,count:usize)->Value {json!({"type":"array","minItems":0,"maxItems":count,"items":text(max)})}
fn choices(items:&[&str])->Value {json!({"oneOf":items.iter().map(|s|json!({"const":s})).collect::<Vec<_>>()})}
pub fn schema(tool:&str)->Value {
    match tool {
        "core_session_show"|"core_investigation_show"|"core_unknowns_show"=>object(json!({}),&[]),
        "core_brief_write"=>object(json!({"question":text(2000),"purpose":text(1000),"done_when":text(2000),"constraints":strings(256,16)}),&["question"]),
        "core_plan_update"=>object(json!({"based_on_revision":{"type":"integer","minimum":0,"maximum":2147483647},
            "steps":{"type":"array","minItems":1,"maxItems":32,"items":object(json!({"title":text(256),"status":choices(&["todo","doing","done","blocked"]),"why":text(512)}),&["title","status"])}}),&["based_on_revision","steps"]),
        "core_unknown_add"=>object(json!({"question":text(2000),"domain":text(64),"severity":choices(&["low","medium","high","critical"]),"probes":strings(512,8)}),&["question"]),
        "core_handoff_write"=>object(json!({"text":text(8000)}),&["text"]),
        "core_evidence_show"=>object(json!({"detail":choices(&["summary","complete"]),"evidence_id":text(128),"operation":{"const":"web_pixels_compare"}}),&["detail"]),
        "core_finding_record"=>object(json!({"statement":text(2000),"confidence":choices(&["observed","derived","inferred"]),
            "evidence_ids":{"type":"array","minItems":1,"maxItems":16,"items":text(128)}}),&["statement","confidence","evidence_ids"]),
        "core_report_write"=>object(json!({"path":text(32768),"format":{"const":"markdown"},"include_evidence":{"const":true}}),&["path","format","include_evidence"]),
        "web_pixels_compare"=>object(json!({"before":object(json!({"path":text(32768)}),&["path"]),"after":object(json!({"path":text(32768)}),&["path"]),
            "tolerance":{"type":"integer","minimum":0,"maximum":255},"common_area":{"type":"boolean"}}),&["before","after","tolerance"]),
        _=>json!({"not":{}}),
    }
}
fn bounded_png(root:&Path,path:&str)->Result<(),&'static str> {
    let resolved=Path::new(path).canonicalize().map_err(|_|"comparison PNG unavailable")?;
    if !resolved.starts_with(root) {return Err("comparison PNG must be inside the workspace");}
    let mut file=File::open(resolved).map_err(|_|"comparison PNG cannot be opened")?;
    let metadata=file.metadata().map_err(|_|"comparison PNG metadata unavailable")?;
    if !metadata.is_file() || metadata.len()>409600 {return Err("comparison requires regular PNG files up to 400 KiB each");}
    let mut header=[0u8;33];
    file.read_exact(&mut header).map_err(|_|"comparison PNG header is truncated")?;
    if &header[..8]!=b"\x89PNG\r\n\x1a\n" || header[8..12]!=[0,0,0,13] || &header[12..16]!=b"IHDR" {return Err("comparison requires PNG headers");}
    let width=u32::from_be_bytes(header[16..20].try_into().unwrap());
    let height=u32::from_be_bytes(header[20..24].try_into().unwrap());
    if !(1..=2048).contains(&width) || !(1..=2048).contains(&height) {return Err("comparison PNG dimensions must be 1..2048");}
    // Native decoding and its returned evidence, not this header check, establish
    // whether the files are comparable. Nothing is sent to a model.
    Ok(())
}
pub fn validate(root:&Path,tool:&str,args:&Value)->Result<(),&'static str> {
    if !crate::cadcraft::matches(args,&schema(tool)) {return Err("unsupported Craft Anything arguments; use the restricted schema");}
    crate::craft::paths(root,args)?; // Containment and ADS checks before any reads.
    if tool=="web_pixels_compare" {
        for key in ["before","after"] {bounded_png(root,args[key]["path"].as_str().unwrap())?;}
    }
    if tool=="core_report_write" && !Path::new(args["path"].as_str().unwrap()).extension().and_then(|s|s.to_str()).is_some_and(|s|s.eq_ignore_ascii_case("md")) {
        return Err("Craft Anything report requires an explicit workspace .md path");
    }
    Ok(())
}
pub fn launch_args(root:&Path)->Result<Vec<String>,&'static str> {
    let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_err(|_|"system clock unavailable")?.as_nanos();
    let project=root.join(format!(".cofai-investigation-{}-{stamp}.cany",std::process::id()));
    // Atomic create rejects a preexisting path rather than following a link or
    // silently sharing another helper's investigation. Evidence persists on close.
    std::fs::create_dir(&project).map_err(|_|"could not create an isolated investigation project")?;
    let project=project.canonicalize().map_err(|_|"investigation project unavailable")?;
    if !project.starts_with(root) {return Err("investigation project is outside the workspace");}
    Ok(vec!["mcp".into(),"--restricted".into(),"--clean-room".into(),"--all-tools".into(),"--project".into(),project.to_string_lossy().into_owned()])
}
#[cfg(test)] mod tests {
    use super::*;
    #[test] fn bounded_contract_excludes_authority_and_inline_image_inputs() {
        for tool in ["core_action_approve","settings_set","project_delete","build_file_write","core_evidence_import"] {
            assert!(validate(Path::new("."),tool,&json!({})).is_err());
        }
        assert!(!crate::cadcraft::matches(&json!({"before":{"base64":"data"},"after":{"path":"x"},"tolerance":0}),&schema("web_pixels_compare")));
        assert!(!crate::cadcraft::matches(&json!({"steps":[]}),&schema("core_plan_update")));
        assert!(crate::cadcraft::matches(&json!({"based_on_revision":0,"steps":[{"title":"Compare","status":"todo"}]}),&schema("core_plan_update")));
    }
}
