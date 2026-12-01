//! Scoped native ArtCraft MCP sessions. Every tool call consumes a reviewed grant.
use std::{collections::{HashMap, VecDeque}, path::{Path,PathBuf,Component}, sync::Arc, time::Duration};
use serde_json::{json, Value};
use crate::provider_transport::ProviderTransport;

pub const APPS: &[&str] = &["designcraft", "photocraft", "solidcraft", "filmcraft", "vectorcraft", "pdfcraft", "soundcraft", "wordcraft", "gridcraft", "deckcraft", "figcraft", "lightcraft", "cadcraft", "effectcraft", "materialcraft", "texturecraft", "craft-anything"];
const SOUND_COMMANDS: &[&str] = &["mix.volume", "mix.pan", "edit.select", "edit.undo", "edit.redo"];

fn exposed_tool(app: &str, name: &str, tool: &Value) -> Value {
    let mut exposed = tool.clone();
    if app == "soundcraft" && name == "execute" {
        // Preserve every native constraint while adding the wrapper's narrower
        // contract. Discovery cannot grant capabilities that staging rejects.
        exposed["inputSchema"] = json!({
            "type":"object", "additionalProperties":false, "required":["command"],
            "properties":{"command":{"type":"string","enum":SOUND_COMMANDS}, "params":{"type":"object"}},
            "allOf":[tool["inputSchema"].clone()]
        });
        exposed["description"] = json!(format!(
            "Cof-Ai restricted editing: only {}. Each call requires review. Select imported track IDs with edit.select before mixing. Native description: {}",
            SOUND_COMMANDS.join(", "), tool["description"].as_str().unwrap_or("")));
    } else if app == "filmcraft" && name == "command_run" {
        exposed["inputSchema"] = json!({"allOf":[tool["inputSchema"].clone(), crate::filmcraft::command_schema()]});
        exposed["description"] = json!(format!(
            "Cof-Ai reviewed creation commands only; use the exact id/params alternatives in inputSchema. PNG export only; no imports or project opening. Native description: {}",
            tool["description"].as_str().unwrap_or("")));
    } else if app == "craft-anything" {
        let mut schema=json!({"allOf":[tool["inputSchema"].clone(),crate::craft_anything::schema(name)]});
        // Native references use #/$defs/...; preserve their root resolution after
        // adding wrapper constraints instead of leaving them buried in allOf.
        if let Some(defs)=tool["inputSchema"].get("$defs") {schema["$defs"]=defs.clone();}
        exposed["inputSchema"]=schema;
        exposed["description"]=json!("Cof-Ai local investigation helper: bounded PNG comparisons, brief/plan/unknown/finding/handoff records and explicit workspace Markdown reports. Separate persistent .cany project per helper. No authority to approve actions, run code, change settings, browse, capture, import evidence or call paid tools. Every native call requires review. Measured pixel differences and cited findings do not prove task success.");
    } else if app == "texturecraft" {
        exposed["inputSchema"] = json!({"allOf":[tool["inputSchema"].clone(),crate::texturecraft::schema(name)]});
        exposed["description"] = json!("Cof-Ai reviewed texturing on built-in meshes: paint in fixed 1280x800 viewport coordinates, bounded fill/paint layers, selection, undo/redo, explicit relative .tcraft/.glb saves and PNG maps. No imports, custom viewport, arbitrary commands or UI bridge. Native stamps are not proof of changed pixels; inspect exported artifacts.");
    } else if app == "materialcraft" {
        exposed["inputSchema"] = json!({"allOf":[tool["inputSchema"].clone(),crate::materialcraft::schema(name)]});
        exposed["description"] = json!("Cof-Ai reviewed material creation: bounded templates, uniform/perlin_noise/blend/levels/normal/output nodes, literal parameter edits, connections, explicit workspace-relative .sbs/.mcraft saves and 8-bit PNG map exports. No imports, UI bridge or arbitrary commands. Native node semantics still apply; catalogue may describe nodes beyond this adapter's subset.");
    } else if app == "effectcraft" {
        exposed["inputSchema"] = json!({"allOf":[tool["inputSchema"].clone(),crate::effectcraft::schema(name)]});
        exposed["description"] = json!("Cof-Ai reviewed motion creation: compositions, text/solid/shape layers, bounded transform values and time keys, inspection, explicit workspace project save and PNG frames. Colors require #rrggbb. No scripts, expressions, imported projects, live bridge or generic commands. Every call requires review.");
    } else if app == "cadcraft" {
        exposed["inputSchema"] = json!({"allOf":[tool["inputSchema"].clone(),crate::cadcraft::schema(name)]});
        exposed["description"] = json!("Cof-Ai reviewed CAD creation only: bounded line/circle/rectang/text/undo/redo parameters, inspection, explicit workspace DXF/SVG/PNG save. No scripts, imported drawings or live app. Native file roots are not advertised; this is not an OS sandbox.");
    } else if app == "lightcraft" {
        exposed["inputSchema"] = json!({"allOf":[tool["inputSchema"].clone(),crate::lightcraft::schema(name)]});
        exposed["description"] = json!(format!("Cof-Ai bounded in-memory image editing: PNG/JPEG file imports in add mode, six light controls and explicit PNG exports only. No native file roots are advertised; wrapper checks are not an OS sandbox. Every call requires review. Native description: {}",tool["description"].as_str().unwrap_or("")));
    } else if app == "figcraft" {
        exposed["inputSchema"] = crate::figcraft::schema(&tool["inputSchema"]);
        exposed["description"] = json!(format!("Cof-Ai scoped design tools; scalar styles only, no variable sidecar override or generic commands. Document paths must be absolute inside the workspace. Native description: {}", tool["description"].as_str().unwrap_or("")));
    } else if app == "gridcraft" {
        exposed["inputSchema"] = crate::gridcraft::exposed_schema(name, &tool["inputSchema"]);
        exposed["description"] = json!(format!(
            "Cof-Ai creation-only: no imports, sheet/external references or arbitrary commands. A1..IV10000, max 10000 cells/call. write_range uses one top-left cell. Formulas: arithmetic, cells, SUM/AVERAGE/MIN/MAX/COUNT/ROUND/ABS, TRUE/FALSE; no quoted strings. Exports require explicit absolute workspace xlsx/csv/tsv/json/pdf/html paths. Native app has no advertised file roots; Rust validates these primitives. Each call requires review. Native description: {}",
            tool["description"].as_str().unwrap_or("")));
    }
    exposed
}
fn supported(app:&str,name:&str)->bool {
    let names:&[&str]=match app {
        "craft-anything"=>&["core_session_show","core_investigation_show","core_unknowns_show","core_brief_write","core_plan_update","core_unknown_add","core_handoff_write","core_evidence_show","core_finding_record","core_report_write","web_pixels_compare"],
        "texturecraft"=>&["project_new","session_inspect","paint_stroke","command_run","project_save","textures_export","mesh_export"],
        "materialcraft"=>&["graph_new","library_list","session_inspect","node_add","node_connect","node_param","package_save","outputs_export"],
        "effectcraft"=>&["execute_command","get_project","get_state","get_comp","get_layer","get_property","set_property","open_project","save_project","render_frame","undo","redo"],
        "cadcraft"=>&["new_drawing","execute","inspect_drawing","save"],
        "lightcraft"=>&["import","doc_inspect","list_controls","select_photos","get_develop","set_develop","export"],
        "figcraft"=>&["create_node","set_properties","inspect_document","get_node","select","export","open_file","save_file","undo","redo","type_text"],
        "deckcraft"=>&["new_presentation","open_presentation","save_presentation","export","inspect_document","inspect_slide","add_slide","go_to_slide","add_shape","add_text_box","set_text","insert_picture","insert_table","insert_chart"],
        "gridcraft"=>&["new_workbook","inspect_workbook","write_range","read_range","set_cell","get_cell","save_workbook"],
        "wordcraft"=>&["new_document","open_document","save_document","type_text","select_text","get_text","inspect_document","render_page","list_documents"],
        "soundcraft"=>&["list_commands","inspect_session","new_session","open_session","save_session","import_audio","bounce_mix","execute"],
        "pdfcraft"=>&["doc_create","doc_open","doc_list","doc_info","doc_close","doc_save","doc_set_info","text_extract","text_find","text_word_count","page_add_text","page_rotate","page_insert_blank","page_delete","page_move","doc_export_text","doc_export_images","page_images","edit_undo","edit_redo"],
        "vectorcraft"=>&["doc_inspect","draw_shape","set_paint","add_text","transform","pathfinder","undo","redo","open_file","save_file","export"],
        "filmcraft"=>&["command_list","command_run","doc_inspect","project_inspect","sequence_inspect"],
        "designcraft"=>&["list_commands","execute","batch","inspect_document","get_story","set_story_text","new_document","open_document","save_document","export_png"],
        "photocraft"=>&["command_list","command_run","command_batch","doc_new","doc_save","doc_open","doc_export","doc_inspect","doc_close","session_list","doc_select","jobs_list","jobs_cancel"],
        "solidcraft"=>&["list_commands","describe_command","execute","batch","inspect_design","measure","body_topology","set_parameter","check_parameters","export","new_design","open","save","undo","redo"],
        _=>&[],
    }; names.contains(&name)
}
fn sound_call(tool: &str, args: &Value) -> Result<(), &'static str> {
    if tool != "execute" { return Ok(()); }
    let map = args.as_object().ok_or("expected SoundCraft command object")?;
    if map.keys().any(|key| key != "command" && key != "params")
        || !args["command"].as_str().is_some_and(|command| SOUND_COMMANDS.contains(&command))
        || args.get("params").is_some_and(|v| !v.is_object()) {
        return Err("SoundCraft execute supports only selection, volume, pan, undo and redo");
    }
    Ok(())
}
// Constrain explicit file destinations in addition to the app's own roots.
// This does not claim to sandbox installed application code.
pub(crate) fn paths(root:&Path,value:&Value)->Result<(),&'static str> {
    match value {
        Value::Object(map)=>for (key,v) in map {
            if matches!(key.to_ascii_lowercase().as_str(),"path"|"file"|"dir"|"directory"|"folder") {
                if let Some(s)=v.as_str() {
                    let p=Path::new(s);
                    if !p.is_absolute() || p.components().any(|c|matches!(c,Component::ParentDir)) {return Err("Craft file paths must be absolute inside the workspace");}
                    let existing=if p.exists(){p}else{p.parent().ok_or("invalid output path")?};
                    let resolved=existing.canonicalize().map_err(|_|"Craft path parent must exist")?;
                    if !resolved.starts_with(root) {return Err("Craft file path is outside workspace");}
                    if s.strip_prefix("\\\\?\\").unwrap_or(s).chars().skip(2).any(|c|c==':') {return Err("alternate streams are not supported");}
                }
            }
            if key.eq_ignore_ascii_case("paths") {
                if let Some(items)=v.as_array() {
                    for item in items { paths(root,&json!({"path":item}))?; }
                }
            }
            paths(root,v)?;
        },
        Value::Array(values)=>for v in values {paths(root,v)?;}, _=>(),
    };Ok(())
}
fn commands(app:&str,value:&Value)->Result<(),&'static str> {
    if let Some(map)=value.as_object() {
        // Generic execute/batch tools may only call editing primitives. Dedicated
        // open/save/export tools retain the application's file-root checks.
        for (key,v) in map {
            if matches!(key.as_str(),"command"|"id") {
                if let Some(id)=v.as_str().filter(|id|id.contains('.')) {
                    let allowed:&[&str]=match app {
                        "designcraft"=>&["frame.","type.","text.","object.","swatch.","style.","edit.undo","edit.redo"],
                        "photocraft"=>&["layer.","select.","image.","filter.","edit.fill","edit.undo","edit.redo"],
                        _=>&["solid.","sketch.","parameter.","inspect."],
                    };
                    if !allowed.iter().any(|prefix|id.starts_with(prefix)) {return Err("native command is outside the supported editing primitives");}
                }
            }
            if key=="script" {return Err("use structured commands, not script text");}
            commands(app,v)?;
        }
    } else if let Some(items)=value.as_array() {for item in items {commands(app,item)?;}}
    Ok(())
}
struct Pending { id: u64, call: Value, approved: bool }
#[derive(Debug, PartialEq)]
enum NativeReply { Success(Value), Rejected, Malformed }

fn native_reply(method: &str, response: Value) -> NativeReply {
    let Some(map) = response.as_object() else { return NativeReply::Malformed; };
    if map.contains_key("result") == map.contains_key("error") { return NativeReply::Malformed; }
    if let Some(error) = map.get("error") {
        return if error.is_object() && error["code"].as_i64().is_some() && error["message"].is_string() {
            NativeReply::Rejected
        } else { NativeReply::Malformed };
    }
    let result = &map["result"];
    if !result.is_object() { return NativeReply::Malformed; }
    if method == "tools/call" {
        if !result.get("content").and_then(Value::as_array).is_some_and(|items| items.iter().all(|item|
            item.is_object() && item.get("type").and_then(Value::as_str).is_some_and(|kind| !kind.is_empty())
            && (item["type"] != "text" || item.get("text").is_some_and(Value::is_string))))
            || result.get("isError").is_some_and(|flag| !flag.is_boolean())
            || result.get("structuredContent").is_some_and(|content| !content.is_object()) {
            return NativeReply::Malformed;
        }
    }
    NativeReply::Success(result.clone())
}
pub struct Craft {
    transport: Arc<ProviderTransport>, tools: HashMap<String, Value>,
    pending: Option<Pending>, next: u64, failed: bool, audit: VecDeque<Value>,
    app:String, root:PathBuf, light_sources:Vec<Value>,
}
impl Drop for Craft { fn drop(&mut self) { self.transport.close(); } }
impl Craft {
    pub fn open(app: &str, exe: &Path, workspace: &Path) -> Result<Self, &'static str> {
        if !APPS.contains(&app) { return Err("unsupported scoped Craft app"); }
        if !exe.is_absolute() || !exe.is_file() || exe.file_name().and_then(|s|s.to_str()) != Some(&format!("{app}-cli.exe")) {
            return Err("expected installed Craft CLI executable");
        }
        let root=workspace.canonicalize().map_err(|_|"workspace unavailable")?;
        if !root.is_dir() { return Err("workspace must be a directory"); }
        let path=root.to_string_lossy().to_string();
        let args = if app=="craft-anything" {crate::craft_anything::launch_args(&root)?}
            else if matches!(app,"materialcraft"|"texturecraft") { vec!["mcp".into(),"--read-root".into(),path.clone(),"--write-root".into(),path] }
            else if app == "cadcraft" { vec!["mcp".into(),"--config-dir".into(),String::new()] }
            else if app == "lightcraft" { vec!["mcp".into(),"--compact".into()] }
            else if app == "gridcraft" { vec!["mcp".into()] }
            else if app == "filmcraft" { vec!["--data-dir".into(),path,"mcp".into()] }
            else if app == "solidcraft" { vec!["mcp".into(),"--headless".into(),"--allow-path".into(),path] }
            else { vec!["mcp".into(),"--automation-read-root".into(),path.clone(),"--automation-write-root".into(),path] };
        // Clear PhotoCraft live-bridge environment so a headless session cannot attach to a user's editor.
        let options=crate::provider_transport::ProviderOptions { jsonrpc:true, env_overrides:
            ["PHOTOCRAFT_CONTROL_PORT","PHOTOCRAFT_CONTROL_TOKEN","PHOTOCRAFT_CONTROL_TOKEN_FILE"].iter()
            .map(|s|((*s).into(),"".into())).collect() };
        let transport=Arc::new(ProviderTransport::spawn_with_options(exe,&args,&root,options).map_err(|_|"Craft process failed to start")?);
        let worker=transport.clone();
        std::thread::spawn(move || loop {
            match worker.next_event(Duration::from_millis(100)) {
                Ok(Some(event)) => {
                    if let Some(id)=event.message.get("id") {
                        let _=worker.reply(id.clone(),Err(json!({"code":-32601,"message":"Cof-Ai does not provide model sampling or server-initiated actions"})));
                    }
                    if worker.acknowledge_event(event.sequence).is_err() { break; }
                }, Ok(None)=>(), Err(_)=>break,
            }
        });
        let mut service=Self {transport,tools:HashMap::new(),pending:None,next:1,failed:false,audit:VecDeque::new(),app:app.into(),root,light_sources:Vec::new()};
        let initialized=service.request("initialize",json!({"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"cof-ai-craft","version":"1"}}))?;
        if initialized.get("protocolVersion").and_then(Value::as_str) != Some("2024-11-05") { return Err("unsupported Craft MCP version"); }
        service.transport.notify("notifications/initialized",json!({})).map_err(|_|"Craft initialization notification failed")?;
        let mut cursor=None;
        for _ in 0..8 {
            let result=service.request("tools/list",cursor.map_or(json!({}),|c|json!({"cursor":c})))?;
            let tools=result.get("tools").and_then(Value::as_array).ok_or("invalid Craft tool catalogue")?;
            for tool in tools {
                let name=tool.get("name").and_then(Value::as_str).filter(|n|!n.is_empty() && n.len()<=128 && !n.starts_with('@')).ok_or("invalid Craft tool name")?;
                if !supported(app,name) {continue;}
                if service.tools.insert(name.into(),exposed_tool(app,name,tool)).is_some() || service.tools.len()>512 { return Err("invalid or oversized Craft catalogue"); }
            }
            cursor=result.get("nextCursor").and_then(Value::as_str).map(str::to_owned);
            if cursor.is_none() { return Ok(service); }
        }
        Err("Craft catalogue pagination limit exceeded")
    }
    fn request(&mut self, method:&str, params:Value)->Result<Value,&'static str> {
        if self.failed { return Err("Craft connection stopped; outcome may be unknown; no retry"); }
        let response=match self.transport.request(method,params,Duration::from_secs(300)) {
            Ok(r)=>r.message, Err(_)=>{ self.failed=true; self.transport.close(); return Err("Craft transport failed; outcome unknown; no retry"); }
        };
        match native_reply(method, response) {
            NativeReply::Success(result) => Ok(result),
            NativeReply::Rejected => Err("Craft rejected the request; inspect its tool contract before a new operation"),
            NativeReply::Malformed => {
                self.failed = true;
                self.transport.close();
                Err("Malformed Craft response; outcome unknown; connection closed; no retry")
            }
        }
    }
    fn record(&mut self,id:u64,status:&str) { if self.audit.len()>=256 {self.audit.pop_front();} self.audit.push_back(json!({"id":id,"status":status})); }
    pub fn handle(&mut self,method:&str,params:Value)->Result<Value,&'static str> {
        match method {
            "tools" => { let mut names:Vec<_>=self.tools.keys().cloned().collect(); names.sort(); Ok(json!({"tools":names})) },
            "describe" => self.tools.get(params.get("name").and_then(Value::as_str).unwrap_or("")).cloned().ok_or("unknown Craft tool"),
            "audit" => Ok(json!({"events":self.audit,"failed":self.failed})),
            "stage" => {
                if self.failed || self.pending.is_some() { return Err("Craft unavailable or another review is pending"); }
                let map=params.as_object().ok_or("expected tool and arguments")?;
                if map.len()!=2 || !params.get("arguments").is_some_and(Value::is_object)
                    || !params.get("tool").and_then(Value::as_str).is_some_and(|n|self.tools.contains_key(n))
                    || params.to_string().len()>32*1024 { return Err("invalid Craft tool request"); }
                let id=self.next; self.next+=1;
                if self.app == "craft-anything" {
                    crate::craft_anything::validate(&self.root,params["tool"].as_str().unwrap(),&params["arguments"])?;
                } else if self.app == "texturecraft" {
                    paths(&self.root,&crate::texturecraft::file_arguments(&self.root,params["tool"].as_str().unwrap(),&params["arguments"])?)?;
                } else if self.app == "materialcraft" {
                    paths(&self.root,&crate::materialcraft::file_arguments(&self.root,params["tool"].as_str().unwrap(),&params["arguments"])?)?;
                } else if self.app == "effectcraft" {
                    paths(&self.root,&crate::effectcraft::file_arguments(params["tool"].as_str().unwrap(),&params["arguments"])?)?;
                } else if self.app == "figcraft" {
                    let tool=params["tool"].as_str().unwrap();
                    let schema=crate::figcraft::schema(&self.tools[tool]["inputSchema"]);
                    if params["arguments"].as_object().unwrap().keys().any(|key| schema["properties"].get(key).is_none()) { return Err("unknown FigCraft argument"); }
                    paths(&self.root,&crate::figcraft::file_arguments(tool,&params["arguments"])?)?;
                } else { paths(&self.root,&params["arguments"])?; }
                if self.app == "cadcraft" {
                    crate::cadcraft::validate(params["tool"].as_str().unwrap(),&params["arguments"])?;
                } else if self.app == "lightcraft" {
                    crate::lightcraft::validate(params["tool"].as_str().unwrap(),&params["arguments"])?;
                    paths(&self.root,&json!({"paths":self.light_sources}))?;
                    if params["tool"]=="import" && self.light_sources.len()+params["arguments"]["paths"].as_array().unwrap().len()>64 { return Err("LightCraft session import limit is 64 files; start another helper"); }
                } else if self.app == "filmcraft" {
                    crate::filmcraft::validate(params["tool"].as_str().unwrap(), &params["arguments"])?;
                } else if self.app == "soundcraft" {
                    sound_call(params["tool"].as_str().unwrap(), &params["arguments"])?;
                } else if self.app == "gridcraft" {
                    crate::gridcraft::validate(params["tool"].as_str().unwrap(), &params["arguments"])?;
                } else if !["figcraft","effectcraft","materialcraft","texturecraft","craft-anything"].contains(&self.app.as_str()) { commands(&self.app,&params["arguments"])?; }
                self.pending=Some(Pending{id,call:params.clone(),approved:false}); self.record(id,"pending");
                if let Some(event)=self.audit.back_mut() {event["tool"]=params["tool"].clone();}
                Ok(json!({"id":id,"status":"pending","request":params}))
            },
            "decide" => {
                let id=params.get("id").and_then(Value::as_u64).ok_or("invalid review id")?;
                let allow=params.get("allow").and_then(Value::as_bool).ok_or("expected boolean decision")?;
                let pending=self.pending.as_mut().filter(|p|p.id==id && !p.approved).ok_or("review is stale or already answered")?;
                if allow { pending.approved=true; } else { self.pending=None; }
                self.record(id,if allow {"approved"}else{"denied"}); Ok(json!({"decided":true}))
            },
            "withdraw" => {
                let id=params.get("id").and_then(Value::as_u64).ok_or("invalid review id")?;
                if !self.pending.as_ref().is_some_and(|p|p.id==id) {return Err("review is stale");}
                self.pending=None; self.record(id,"withdrawn"); Ok(json!({}))
            },
            "run" => {
                let id=params.get("id").and_then(Value::as_u64).ok_or("invalid review id")?;
                if !self.pending.as_ref().is_some_and(|p|p.id==id && p.approved) {return Err("explicit matching approval is required");}
                let pending=self.pending.take().unwrap(); // Consume before sending. Never replay.
                let file_check = if self.app == "craft-anything" {
                    crate::craft_anything::validate(&self.root,pending.call["tool"].as_str().unwrap(),&pending.call["arguments"])
                } else if self.app == "texturecraft" {
                    crate::texturecraft::file_arguments(&self.root,pending.call["tool"].as_str().unwrap(),&pending.call["arguments"]).and_then(|args|paths(&self.root,&args))
                } else if self.app == "materialcraft" {
                    crate::materialcraft::file_arguments(&self.root,pending.call["tool"].as_str().unwrap(),&pending.call["arguments"]).and_then(|args|paths(&self.root,&args))
                } else if self.app == "effectcraft" {
                    crate::effectcraft::file_arguments(pending.call["tool"].as_str().unwrap(),&pending.call["arguments"]).and_then(|args|paths(&self.root,&args))
                } else if self.app == "cadcraft" {
                    crate::cadcraft::validate(pending.call["tool"].as_str().unwrap(),&pending.call["arguments"]).and_then(|_| paths(&self.root,&pending.call["arguments"]))
                } else if self.app == "lightcraft" {
                    crate::lightcraft::validate(pending.call["tool"].as_str().unwrap(),&pending.call["arguments"])
                        .and_then(|_| paths(&self.root,&pending.call["arguments"]))
                        .and_then(|_| paths(&self.root,&json!({"paths":self.light_sources})))
                } else if self.app == "figcraft" {
                    crate::figcraft::file_arguments(pending.call["tool"].as_str().unwrap(), &pending.call["arguments"]).and_then(|args| paths(&self.root,&args))
                } else { paths(&self.root,&pending.call["arguments"]) };
                if let Err(error)=file_check {
                    self.record(id,"rejected_before_send"); return Err(error);
                }
                if self.app=="lightcraft" && pending.call["tool"]=="import" {
                    self.light_sources.extend(pending.call["arguments"]["paths"].as_array().unwrap().iter().cloned());
                }
                self.record(id,"sent");
                let result=self.request("tools/call",json!({"name":pending.call["tool"],"arguments":pending.call["arguments"]}));
                self.record(id,match &result {Ok(v) if v.get("isError")==Some(&json!(true))=>"tool_error",Ok(_)=>"response_received",Err(_) if self.failed=>"unknown",Err(_)=>"rejected"});
                result
            },
            _=>Err("unknown Craft method"),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    #[cfg(windows)]
    fn malformed_reply_closes_session_and_audits_unknown_after_send() {
        let executable = PathBuf::from(std::env::var_os("SystemRoot").unwrap()).join("System32/WindowsPowerShell/v1.0/powershell.exe");
        let script = "while ($line = [Console]::ReadLine()) { $request = ConvertFrom-Json $line; @{jsonrpc='2.0'; id=$request.id; result=$null} | ConvertTo-Json -Compress }";
        let root = std::env::temp_dir().canonicalize().unwrap();
        let transport = ProviderTransport::spawn(&executable,
            &["-NoProfile".into(), "-NonInteractive".into(), "-Command".into(), script.into()], &root).unwrap();
        let mut service = Craft { transport: Arc::new(transport),
            tools: HashMap::from([("new_document".into(), json!({}))]),
            pending: None, next: 1, failed: false, audit: VecDeque::new(), app: "wordcraft".into(), root, light_sources:Vec::new() };
        let staged = service.handle("stage", json!({"tool":"new_document","arguments":{}})).unwrap();
        let id = staged["id"].as_u64().unwrap();
        service.handle("decide", json!({"id":id,"allow":true})).unwrap();
        let error = service.handle("run", json!({"id":id})).unwrap_err();
        assert!(error.contains("outcome unknown"));
        assert!(service.failed);
        assert_eq!(service.audit.back().unwrap()["status"], "unknown");
        assert!(service.pending.is_none());
        assert!(service.handle("run", json!({"id":id})).is_err());
        assert!(service.handle("stage", json!({"tool":"new_document","arguments":{}})).is_err());
    }
    #[test]
    fn malformed_native_mutation_replies_are_unknown_not_rejections() {
        for response in [json!({}), json!({"result":null}), json!({"result":"ok"}),
            json!({"result":{},"error":{"code":-1,"message":"failed"}}), json!({"error":null}),
            json!({"error":{"message":"missing code"}}), json!({"result":{}}),
            json!({"result":{"content":null}}), json!({"result":{"content":[null]}}),
            json!({"result":{"content":[{"type":"text"}]}}),
            json!({"result":{"content":[],"isError":"false"}}),
            json!({"result":{"content":[],"structuredContent":"wrong"}})] {
            assert_eq!(native_reply("tools/call", response.clone()), NativeReply::Malformed, "{response}");
        }
        assert_eq!(native_reply("tools/call", json!({"error":{"code":-32602,"message":"invalid params"}})), NativeReply::Rejected);
        let result = json!({"content":[{"type":"text","text":"done"}],"isError":false,"structuredContent":{"id":1}});
        assert_eq!(native_reply("tools/call", json!({"result":result})), NativeReply::Success(result));
        assert_eq!(native_reply("initialize", json!({"result":{}})), NativeReply::Success(json!({})));
    }
    #[test]
    fn soundcraft_discovery_preserves_native_constraints_and_exposes_policy() {
        let tool = json!({"name":"execute", "description":"Run a command", "inputSchema":{
            "type":"object", "properties":{"command":{"type":"string"}}, "required":["command"]},
            "annotations":{"readOnlyHint":false}});
        let exposed = exposed_tool("soundcraft", "execute", &tool);
        assert_eq!(exposed["inputSchema"]["allOf"][0], tool["inputSchema"]);
        assert_eq!(exposed["annotations"], tool["annotations"]);
        assert_eq!(exposed["inputSchema"]["properties"]["command"]["enum"], json!(SOUND_COMMANDS));
        assert_eq!(exposed["inputSchema"]["additionalProperties"], false);
        assert!(exposed["description"].as_str().unwrap().contains("requires review"));
        assert_eq!(exposed_tool("designcraft", "execute", &tool), tool);
        assert_eq!(exposed_tool("soundcraft", "inspect_session", &tool), tool);
    }
    #[test]
    fn soundcraft_has_no_live_control_or_unbounded_command_gateway() {
        assert!(supported("soundcraft", "bounce_mix"));
        for tool in ["batch", "click", "menu_invoke", "screenshot", "ui_set"] {
            assert!(!supported("soundcraft", tool));
        }
        for command in ["mix.volume", "mix.pan", "edit.select", "edit.undo", "edit.redo"] {
            assert!(sound_call("execute", &json!({"command":command,"params":{}})).is_ok());
        }
        for command in ["session.open", "transport.play", "transport.record", "mix.instrument", "mix.insert_state", "app.quit", "mix.volume.extra", ""] {
            assert!(sound_call("execute", &json!({"command":command,"params":{}})).is_err());
        }
        assert!(sound_call("execute", &json!({"params":{}})).is_err());
        assert!(sound_call("execute", &json!({"command":"mix.volume","script":"bad"})).is_err());
        assert!(sound_call("execute", &json!({"command":"mix.pan","params":[]})).is_err());
    }
    #[test]
    fn excludes_live_control_and_application_configuration() {
        assert!(supported("deckcraft", "add_slide"));
        assert!(supported("deckcraft", "insert_picture"));
        assert!(supported("deckcraft", "export"));
        for tool in ["run_command", "batch", "call_app", "pointer", "key", "screenshot"] {
            assert!(!supported("deckcraft", tool));
        }
        assert!(supported("wordcraft","type_text"));
        assert!(supported("wordcraft","save_document"));
        for tool in ["execute", "batch", "click", "key", "ui_inspect", "screenshot"] {
            assert!(!supported("wordcraft", tool));
        }
        assert!(!supported("photocraft","control_call"));
        assert!(supported("pdfcraft","doc_create"));
        assert!(supported("pdfcraft","doc_export_images"));
        assert!(!supported("pdfcraft","js_run"));
        assert!(!supported("pdfcraft","command_run"));
        assert!(!supported("pdfcraft","sign_document"));
        assert!(!supported("pdfcraft","doc_print"));
        assert!(supported("vectorcraft","draw_shape"));
        assert!(supported("vectorcraft","save_file"));
        assert!(!supported("vectorcraft","command_run"));
        assert!(!supported("vectorcraft","ui_inspect"));
        assert!(!supported("solidcraft","crash_reports"));
        assert!(!supported("designcraft","ui_set"));
        assert!(supported("designcraft","execute"));
        assert!(commands("designcraft",&json!({"command":"frame.create","params":{"text":"Hello"}})).is_ok());
        assert!(commands("designcraft",&json!({"commands":[{"command":"file.open","params":{}}]})).is_err());
        assert!(commands("solidcraft",&json!({"script":"file.save something"})).is_err());
        assert!(commands("photocraft",&json!({"id":"app.preferences"})).is_err());
    }
    #[test]
    fn checks_nested_file_paths_and_requires_existing_parent() {
        let root=std::env::temp_dir().canonicalize().unwrap();
        assert!(paths(&root,&json!({"params":{"path":"../escape"}})).is_err());
        let outside=root.parent().unwrap();
        assert!(paths(&root,&json!({"folder":outside})).is_err());
        assert!(paths(&root,&json!({"folder":root})).is_ok());
        assert!(paths(&root,&json!({"paths":[root.join("one.png"), outside.join("escape.png")]})).is_err());
        assert!(paths(&root,&json!({"paths":[root.join("one.png"), root.join("two.png")]})).is_ok());
        assert!(paths(&root,&json!({"path":outside.join("cofai-not-created.json")})).is_err());
        assert!(paths(&root,&json!({"path":root.join("cofai-not-created.json")})).is_ok());
    }
}
