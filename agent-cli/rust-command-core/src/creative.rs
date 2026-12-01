//! Planning for explicitly approved Blender work. Planning never executes an app.
//! The bridge must repeat validation at execution; these checks are not a sandbox.
use std::collections::HashSet;
use std::fs::{self, File};
use std::io::Read;
use std::path::{Component, Path, PathBuf};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

const MAX_SCENE_BYTES: u64 = 128 * 1024;

#[cfg(windows)]
fn sha256(bytes: &[u8]) -> Result<String, &'static str> {
    use std::ffi::c_void;
    use std::ptr::{null, null_mut};
    type Handle = *mut c_void;
    #[link(name="bcrypt")]
    extern "system" {
        fn BCryptOpenAlgorithmProvider(handle:*mut Handle, algorithm:*const u16, implementation:*const u16, flags:u32)->i32;
        fn BCryptGetProperty(handle:Handle, property:*const u16, output:*mut u8, capacity:u32, written:*mut u32, flags:u32)->i32;
        fn BCryptCreateHash(algorithm:Handle, hash:*mut Handle, object:*mut u8, object_len:u32, secret:*const u8, secret_len:u32, flags:u32)->i32;
        fn BCryptHashData(hash:Handle, input:*const u8, length:u32, flags:u32)->i32;
        fn BCryptFinishHash(hash:Handle, output:*mut u8, length:u32, flags:u32)->i32;
        fn BCryptDestroyHash(hash:Handle)->i32;
        fn BCryptCloseAlgorithmProvider(algorithm:Handle, flags:u32)->i32;
    }
    struct Algorithm(Handle);
    impl Drop for Algorithm { fn drop(&mut self) { unsafe { BCryptCloseAlgorithmProvider(self.0,0); } } }
    struct Hash(Handle);
    impl Drop for Hash { fn drop(&mut self) { unsafe { BCryptDestroyHash(self.0); } } }
    fn wide(value:&str)->Vec<u16> { value.encode_utf16().chain(Some(0)).collect() }
    let mut algorithm=null_mut();
    if unsafe { BCryptOpenAlgorithmProvider(&mut algorithm,wide("SHA256").as_ptr(),null(),0) } < 0 {
        return Err("creative input digest could not initialize");
    }
    let algorithm=Algorithm(algorithm);
    let mut length=0u32; let mut written=0u32;
    if unsafe { BCryptGetProperty(algorithm.0,wide("ObjectLength").as_ptr(),&mut length as *mut _ as _,4,&mut written,0) } < 0
        || written != 4 || length == 0 || length > 65536 {
        return Err("creative input digest could not allocate");
    }
    let mut object=vec![0u8;length as usize]; let mut hash=null_mut();
    if unsafe { BCryptCreateHash(algorithm.0,&mut hash,object.as_mut_ptr(),length,null(),0,0) } < 0 {
        return Err("creative input digest could not initialize");
    }
    let hash=Hash(hash); let mut digest=[0u8;32];
    if unsafe { BCryptHashData(hash.0,bytes.as_ptr(),bytes.len() as u32,0) } < 0
        || unsafe { BCryptFinishHash(hash.0,digest.as_mut_ptr(),32,0) } < 0 {
        return Err("creative input digest failed");
    }
    Ok(digest.iter().map(|byte|format!("{byte:02x}")).collect())
}
#[cfg(not(windows))]
fn sha256(_bytes:&[u8])->Result<String,&'static str> { Err("creative planning currently requires Windows") }

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PlanRequest {
    app: String,
    operation: String,
    executable: String,
    bridge_script: String,
    input_file: String,
    output_dir: String,
}
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Scene {
    version: u32,
    objects: Vec<Mesh>,
    camera: Camera,
    lights: Vec<Light>,
    render: Render,
}
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Mesh {
    name: String,
    primitive: String,
    location: [f64; 3],
    rotation: [f64; 3],
    scale: [f64; 3],
    color: [f64; 4],
}
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Camera { location: [f64; 3], look_at: [f64; 3], lens: f64 }
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Light {
    name: String,
    kind: String,
    location: [f64; 3],
    rotation: [f64; 3],
    energy: f64,
    color: [f64; 3],
    size: f64,
}
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Render { width: u32, height: u32, samples: u32, transparent: bool }

fn values<const N: usize>(value: &[f64; N], min: f64, max: f64) -> bool {
    value.iter().all(|n| n.is_finite() && *n >= min && *n <= max)
}
fn name(value: &str) -> bool {
    !value.trim().is_empty() && value.len() <= 80 && !value.chars().any(char::is_control)
        && !value.starts_with("__cofai_")
}
fn validate_scene(value: Value) -> Result<Scene, &'static str> {
    let scene: Scene = serde_json::from_value(value).map_err(|_| "invalid creative scene fields")?;
    if scene.version != 1 { return Err("unsupported creative scene version"); }
    if scene.objects.is_empty() || scene.objects.len() > 100 || scene.lights.is_empty() || scene.lights.len() > 16 {
        return Err("creative scene requires 1 to 100 objects and 1 to 16 lights");
    }
    let mut names = HashSet::new();
    for object in &scene.objects {
        if !name(&object.name) || !names.insert(object.name.clone()) { return Err("creative object names must be unique and bounded"); }
        if !matches!(object.primitive.as_str(), "cube" | "uv_sphere" | "cylinder" | "plane") {
            return Err("unsupported creative primitive");
        }
        if !values(&object.location,-10000.0,10000.0) || !values(&object.rotation,-100.0,100.0)
            || !values(&object.scale,0.001,1000.0) || !values(&object.color,0.0,1.0) {
            return Err("creative object transform or color is outside supported bounds");
        }
    }
    for light in &scene.lights {
        if !name(&light.name) || !names.insert(light.name.clone()) { return Err("creative object names must be unique and bounded"); }
        if !matches!(light.kind.as_str(), "area" | "point" | "sun")
            || !values(&light.location,-10000.0,10000.0) || !values(&light.rotation,-100.0,100.0)
            || !values(&light.color,0.0,1.0) || !light.energy.is_finite() || !(0.0..=100000.0).contains(&light.energy)
            || !light.size.is_finite() || !(0.001..=1000.0).contains(&light.size) {
            return Err("creative light is outside supported bounds");
        }
    }
    if !values(&scene.camera.location,-10000.0,10000.0) || !values(&scene.camera.look_at,-10000.0,10000.0)
        || !scene.camera.lens.is_finite() || !(1.0..=250.0).contains(&scene.camera.lens)
        || scene.camera.location.iter().zip(scene.camera.look_at).map(|(a,b)| (a-b).powi(2)).sum::<f64>() < 0.000001 {
        return Err("creative camera is outside supported bounds or points at itself");
    }
    if !(64..=2048).contains(&scene.render.width) || !(64..=2048).contains(&scene.render.height)
        || !(1..=128).contains(&scene.render.samples) {
        return Err("creative render requires dimensions 64 to 2048 and samples 1 to 128");
    }
    Ok(scene)
}

fn existing_file(value: &str, extension: &str) -> Result<PathBuf, &'static str> {
    let path = Path::new(value);
    if value.len() > 4096 || value.chars().any(char::is_control) || !path.is_absolute() {
        return Err("creative executable, bridge and input paths must be absolute");
    }
    let meta = fs::symlink_metadata(path).map_err(|_| "creative file cannot be inspected")?;
    if !meta.is_file() || meta.file_type().is_symlink() { return Err("creative file must be a regular file"); }
    #[cfg(windows)] {
        use std::os::windows::fs::MetadataExt;
        if meta.file_attributes() & 0x400 != 0 { return Err("creative file cannot be a reparse point"); }
    }
    if !extension.is_empty() && !path.extension().and_then(|v| v.to_str()).is_some_and(|value| value.eq_ignore_ascii_case(extension)) {
        return Err("unexpected creative file extension");
    }
    path.canonicalize().map_err(|_| "creative file cannot be resolved")
}
fn safe_component(value: &std::ffi::OsStr) -> bool {
    let Some(value) = value.to_str() else { return false; };
    if value.is_empty() || value.len() > 120 || value.ends_with(['.', ' '])
        || value.chars().any(|c| c.is_control() || matches!(c, '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*')) { return false; }
    let base = value.split('.').next().unwrap_or("").to_ascii_lowercase();
    !matches!(base.as_str(), "con" | "prn" | "aux" | "nul")
        && !(base.len() == 4 && (base.starts_with("com") || base.starts_with("lpt")) && matches!(base.as_bytes()[3],b'1'..=b'9'))
}
pub(crate) fn inside_without_links(root: &Path, path: &Path) -> Result<(), &'static str> {
    if path.components().any(|component| matches!(component,Component::ParentDir | Component::CurDir)) {
        return Err("creative path cannot contain traversal");
    }
    let resolved = path.canonicalize().map_err(|_| "creative path cannot be resolved")?;
    if !resolved.starts_with(root) { return Err("creative input and output must remain inside the workspace"); }
    for current in path.ancestors() {
        let meta = fs::symlink_metadata(current).map_err(|_| "creative path cannot be inspected")?;
        if meta.file_type().is_symlink() { return Err("creative workspace path cannot contain links"); }
        #[cfg(windows)] {
            use std::os::windows::fs::MetadataExt;
            if meta.file_attributes() & 0x400 != 0 { return Err("creative workspace path cannot contain reparse points"); }
        }
        if current.canonicalize().map_err(|_| "creative path cannot be resolved")? == root { return Ok(()); }
        if !current.file_name().is_some_and(safe_component) { return Err("creative path contains an unsupported component"); }
    }
    Err("creative input and output must remain inside the workspace")
}

pub fn plan(workspace: &Path, value: Value) -> Result<Value, &'static str> {
    let request: PlanRequest = serde_json::from_value(value).map_err(|_| "invalid creative plan fields")?;
    if request.app != "blender" || request.operation != "create_scene" { return Err("unsupported creative app or operation"); }
    let root = workspace.canonicalize().map_err(|_| "creative workspace cannot be resolved")?;
    if !root.is_dir() { return Err("creative workspace must be a directory"); }
    let executable = existing_file(&request.executable, if cfg!(windows) { "exe" } else { "" })?;
    let bridge = existing_file(&request.bridge_script, "py")?;
    let original_input = Path::new(&request.input_file);
    // Check the unresolved path too: canonicalizing first would hide links.
    let input = existing_file(&request.input_file,"json")?;
    inside_without_links(&root, original_input)?; inside_without_links(&root,&input)?;
    let output = Path::new(&request.output_dir);
    if !output.is_absolute() || request.output_dir.len() > 4096 || output.components().any(|c| matches!(c,Component::ParentDir | Component::CurDir)) {
        return Err("creative output path must be absolute without traversal");
    }
    match fs::symlink_metadata(output) {
        Ok(_) => return Err("creative output directory already exists; choose a new destination"),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => (),
        Err(_) => return Err("creative output destination cannot be inspected"),
    }
    let leaf = output.file_name().filter(|name| safe_component(name)).ok_or("invalid creative output directory name")?;
    let parent = output.parent().ok_or("creative output directory requires a parent")?;
    inside_without_links(&root,parent)?;
    let parent = parent.canonicalize().map_err(|_| "creative output parent must already exist")?;
    if !parent.is_dir() { return Err("creative output parent must be a directory"); }
    inside_without_links(&root,&parent)?;
    let output = parent.join(leaf);
    let mut bytes = Vec::new();
    File::open(&input).map_err(|_| "creative input cannot be opened")?.take(MAX_SCENE_BYTES+1).read_to_end(&mut bytes)
        .map_err(|_| "creative input cannot be read")?;
    if bytes.len() as u64 > MAX_SCENE_BYTES { return Err("creative input exceeds size limit"); }
    let scene = validate_scene(serde_json::from_slice(&bytes).map_err(|_| "creative input must contain JSON")?)?;
    let digest = sha256(&bytes)?;
    let proposal = crate::CommandProposal { version:1,
        argv:vec![executable.to_string_lossy().into_owned(),"--background".into(),"--factory-startup".into(),
            "--disable-autoexec".into(),"--offline-mode".into(),"--python-exit-code".into(),"1".into(),"--python".into(),bridge.to_string_lossy().into_owned(),
            "--".into(),input.to_string_lossy().into_owned(),output.to_string_lossy().into_owned(),digest.clone()],
        cwd:root.to_string_lossy().into_owned(), timeout_ms:300_000, output_limit_bytes:128*1024, env:None };
    // Reuse the existing command contract validation, without approving/running.
    proposal.clone().validate(&root)?;
    Ok(json!({"version":1,"app":"blender","operation":"create_scene","executed":false,"requires_approval":true,
        "scene":scene,"input_sha256":digest,"proposal":proposal,"outputs":{"blend":output.join("scene.blend"),"render":output.join("render.png")},
        "validation_scope":"planning-time only; bridge must revalidate and atomically refuse existing output directory"}))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn scene() -> Value { json!({"version":1,"objects":[{"name":"Cube","primitive":"cube","location":[0,0,0],"rotation":[0,0,0],
        "scale":[1,1,1],"color":[0.2,0.6,0.9,1]}],"camera":{"location":[5,-5,4],"look_at":[0,0,0],"lens":50},
        "lights":[{"name":"Key","kind":"area","location":[2,-3,5],"rotation":[0,0,0],"energy":1000,"color":[1,1,1],"size":5}],
        "render":{"width":256,"height":256,"samples":8,"transparent":false}}) }
    #[test]
    fn rejects_scripts_unknown_fields_duplicate_names_and_unbounded_render() {
        assert!(validate_scene(scene()).is_ok());
        let mut invalid=scene(); invalid["python"]=json!("import os"); assert!(validate_scene(invalid).is_err());
        let mut invalid=scene(); invalid["objects"][0]["primitive"]=json!("script"); assert!(validate_scene(invalid).is_err());
        let mut invalid=scene(); invalid["render"]["width"]=json!(100000); assert!(validate_scene(invalid).is_err());
        let mut invalid=scene(); invalid["camera"]["look_at"]=invalid["camera"]["location"].clone(); assert!(validate_scene(invalid).is_err());
        let mut invalid=scene(); invalid["lights"][0]["name"]=json!("Cube"); assert!(validate_scene(invalid).is_err());
    }
    #[test]
    fn rejects_windows_device_and_stream_output_names() {
        for name in ["NUL", "con.txt", "COM1", "file:stream", "bad.", "../escape", ""] { assert!(!safe_component(std::ffi::OsStr::new(name))); }
        assert!(safe_component(std::ffi::OsStr::new("render project")));
    }
    #[cfg(windows)]
    #[test]
    fn planning_is_nonexecuting_workspace_scoped_and_never_overwrites() {
        let unique=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let base=std::env::temp_dir().join(format!("cofai-creative-{}-{unique}",std::process::id()));
        let root=base.join("workspace"); fs::create_dir_all(&root).unwrap();
        let bridge=root.join("bridge.py"); fs::write(&bridge,"# Planning fixture only; never executed\n").unwrap();
        let input=root.join("scene.json"); fs::write(&input,serde_json::to_vec(&scene()).unwrap()).unwrap();
        let output=root.join("new-output");
        let request=json!({"app":"blender","operation":"create_scene","executable":std::env::current_exe().unwrap(),
            "bridge_script":bridge,"input_file":input,"output_dir":output});
        let result=plan(&root,request.clone()).unwrap();
        assert_eq!(result["executed"],false); assert_eq!(result["requires_approval"],true); assert!(!output.exists());
        assert!(result["proposal"]["argv"].as_array().unwrap().contains(&json!("--disable-autoexec")));
        assert_eq!(result["input_sha256"].as_str().unwrap().len(),64);
        fs::create_dir(&output).unwrap(); assert!(plan(&root,request.clone()).unwrap_err().contains("already exists"));
        let mut escaped=request.clone(); escaped["output_dir"]=json!(base.join("outside")); assert!(plan(&root,escaped).is_err());
        let outside=base.join("outside.json"); fs::write(&outside,serde_json::to_vec(&scene()).unwrap()).unwrap();
        let mut escaped=request; escaped["input_file"]=json!(outside); assert!(plan(&root,escaped).is_err());
        fs::remove_file(&outside).unwrap(); fs::remove_dir(&output).unwrap(); fs::remove_file(&input).unwrap(); fs::remove_file(&bridge).unwrap();
        fs::remove_dir(&root).unwrap(); fs::remove_dir(&base).unwrap();
    }
    #[cfg(windows)]
    #[test]
    fn native_digest_matches_standard_vectors() {
        assert_eq!(sha256(b"").unwrap(),"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
        assert_eq!(sha256(b"abc").unwrap(),"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
    }
}
