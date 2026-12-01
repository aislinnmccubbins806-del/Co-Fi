//! File checks for native Craft APIs that use workspace-relative paths.
use serde_json::{json, Value};
use std::path::{Component, Path};

pub(crate) fn relative_arguments(root: &Path, args: &Value, key: &str, extensions: &[&str], generated_png: bool) -> Result<Value, &'static str> {
    let mut files=args.clone();
    let raw=args[key].as_str().unwrap();
    let path=Path::new(raw);
    if raw.contains(['\\',':']) || path.is_absolute() || path.components().any(|c|!matches!(c,Component::Normal(_)|Component::CurDir)) {
        return Err("Craft paths require workspace-relative forward slashes without parent traversal");
    }
    if !extensions.is_empty() && !path.extension().and_then(|s|s.to_str()).is_some_and(|s|extensions.iter().any(|ext|s.eq_ignore_ascii_case(ext))) {
        return Err("an explicit supported output extension is required");
    }
    let resolved_path=root.join(path);
    // Exports generate filenames from output identifiers. Check existing PNG
    // destinations too, not just their directory, before review and dispatch.
    if generated_png && resolved_path.is_dir() {
        if !resolved_path.canonicalize().map_err(|_|"export directory cannot be resolved")?.starts_with(root) {
            return Err("export directory is outside the workspace");
        }
        for (index,entry) in std::fs::read_dir(&resolved_path).map_err(|_|"export directory cannot be inspected")?.enumerate() {
            if index>=1024 {return Err("use an export directory with at most 1024 entries");}
            let entry=entry.map_err(|_|"export directory entry unavailable")?;
            let destination=entry.path();
            if destination.extension().and_then(|s|s.to_str()).is_some_and(|s|s.eq_ignore_ascii_case("png")) {
                if entry.file_type().map_err(|_|"export destination unavailable")?.is_symlink()
                    || !destination.canonicalize().map_err(|_|"export destination cannot be resolved")?.starts_with(root) {
                    return Err("existing PNG export destinations must not be links or leave the workspace");
                }
            }
        }
    }
    files[key]=json!(resolved_path);
    Ok(files)
}