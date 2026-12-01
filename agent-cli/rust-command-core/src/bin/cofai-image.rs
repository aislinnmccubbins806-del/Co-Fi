//! Bounded local PNG/JPEG packaging. No network, shell, or filesystem writes.
use std::{fs::File, io::{Read, Write}, path::Path};
use serde_json::json;

fn base64(bytes: &[u8]) -> String {
    const ALPHABET: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::new();
    for c in bytes.chunks(3) {
        let a = c[0] as usize;
        let b = *c.get(1).unwrap_or(&0) as usize;
        let d = *c.get(2).unwrap_or(&0) as usize;
        out.push(ALPHABET[a >> 2] as char);
        out.push(ALPHABET[((a & 3) << 4) | (b >> 4)] as char);
        out.push(if c.len() > 1 { ALPHABET[((b & 15) << 2) | (d >> 6)] as char } else { '=' });
        out.push(if c.len() > 2 { ALPHABET[d & 63] as char } else { '=' });
    }
    out
}

fn dimensions(data: &[u8]) -> Result<(&'static str, u32, u32), String> {
    if data.starts_with(b"\x89PNG\r\n\x1a\n") {
        if data.len() < 33 || data[8..12] != [0, 0, 0, 13] || &data[12..16] != b"IHDR" {
            return Err("Expected a PNG with an IHDR header".into());
        }
        return Ok(("image/png", u32::from_be_bytes(data[16..20].try_into().unwrap()),
                   u32::from_be_bytes(data[20..24].try_into().unwrap())));
    }
    if data.starts_with(&[0xff, 0xd8]) {
        let mut pos = 2;
        while pos < data.len() {
            if data[pos] != 0xff { break; }
            while pos < data.len() && data[pos] == 0xff { pos += 1; }
            let marker = *data.get(pos).ok_or("Truncated JPEG marker")?;
            pos += 1;
            // No entropy data or standalone markers are valid before the frame header.
            if matches!(marker, 0x00 | 0xd0..=0xda | 0x01) { break; }
            let bytes = data.get(pos..pos + 2).ok_or("Truncated JPEG segment")?;
            let size = u16::from_be_bytes([bytes[0], bytes[1]]) as usize;
            if size < 2 { return Err("Invalid JPEG segment length".into()); }
            let segment = data.get(pos..pos + size).ok_or("Truncated JPEG segment")?;
            if matches!(marker, 0xc0 | 0xc1 | 0xc2) {
                if size < 8 || size != 8 + 3 * segment[7] as usize || segment[7] == 0 {
                    return Err("Invalid JPEG frame header".into());
                }
                return Ok(("image/jpeg", u16::from_be_bytes([segment[5], segment[6]]) as u32,
                           u16::from_be_bytes([segment[3], segment[4]]) as u32));
            }
            pos += size;
        }
        return Err("JPEG requires a supported frame header before scan data".into());
    }
    Err("Expected PNG or JPEG image bytes".into())
}

fn package(root: &Path, path: &Path, include_data: bool) -> Result<serde_json::Value, String> {
    let root = root.canonicalize().map_err(|_| "Workspace unavailable")?;
    let path = if path.is_absolute() { path.to_owned() } else { root.join(path) };
    let path = path.canonicalize().map_err(|_| "Image unavailable")?;
    if !path.starts_with(&root) { return Err("Image must be inside the selected workspace".into()); }
    let file = File::open(&path).map_err(|_| "Image cannot be read")?;
    if !file.metadata().map_err(|_| "Image metadata unavailable")?.is_file() {
        return Err("Image must be a regular file".into());
    }
    let mut data = Vec::new();
    file.take(409_601).read_to_end(&mut data).map_err(|_| "Image read failed")?;
    if data.len() > 409_600 { return Err("Image exceeds 400 KiB; export a smaller PNG or JPEG preview".into()); }
    let (mime, width, height) = dimensions(&data)?;
    if width == 0 || height == 0 || width > 4096 || height > 4096 {
        return Err("Image dimensions must be between 1 and 4096".into());
    }
    let mut value = json!({"mimeType":mime, "width":width, "height":height,
        "bytes":data.len(), "path":path, "validation":"Image header only; not a full decode"});
    if include_data { value["data"] = json!(base64(&data)); }
    Ok(value)
}

// Deliberately one directory at a time: no recursive project/account discovery.
fn list(root: &Path, directory: &Path) -> Result<serde_json::Value, String> {
    let root = root.canonicalize().map_err(|_| "Workspace unavailable")?;
    let directory = if directory.is_absolute() { directory.to_owned() } else { root.join(directory) };
    let directory = directory.canonicalize().map_err(|_| "Image directory unavailable")?;
    if !directory.starts_with(&root) { return Err("Image directory must be inside the selected workspace".into()); }
    let entries = std::fs::read_dir(&directory).map_err(|_| "Image directory cannot be listed")?;
    let mut images = Vec::new();
    let mut truncated = false;
    for (index, entry) in entries.enumerate() {
        if index >= 1000 || images.len() >= 50 { truncated = true; break; }
        let entry = entry.map_err(|_| "Image directory entry unavailable")?;
        // Skip directory links and file links, including links outside the workspace.
        if !entry.file_type().map_err(|_| "Image file type unavailable")?.is_file() { continue; }
        let path = entry.path();
        let extension = path.extension().and_then(|v| v.to_str()).unwrap_or("").to_ascii_lowercase();
        if !matches!(extension.as_str(), "png" | "jpg" | "jpeg") { continue; }
        let relative = path.strip_prefix(&root).map_err(|_| "Image path outside workspace")?;
        let mut item = match package(&root, &path, false) {
            Ok(value) => value,
            Err(error) => json!({"error": error}),
        };
        item["path"] = json!(relative);
        images.push(item);
    }
    images.sort_by(|a,b| a["path"].as_str().cmp(&b["path"].as_str()));
    Ok(json!({"images":images, "truncated":truncated, "recursive":false}))
}

fn main() {
    let args: Vec<_> = std::env::args_os().collect();
    let result = if args.get(1).is_some_and(|a| a == "--list") {
        if args.len() != 4 { Err("Usage: cofai-image --list WORKSPACE DIRECTORY".into()) }
        else { list(Path::new(&args[2]), Path::new(&args[3])) }
    } else if args.get(1).is_some_and(|a| a == "--inspect") {
        if args.len() != 4 {
            Err("Usage: cofai-image --inspect WORKSPACE IMAGE_PATH".into())
        } else {
            package(Path::new(&args[2]), Path::new(&args[3]), false)
        }
    } else if args.get(1).is_some_and(|a| a == "--batch") {
        if !(5..=7).contains(&args.len()) {
            Err("Comparison requires 2 to 4 image paths".into())
        } else {
            package_batch(Path::new(&args[2]), &args[3..])
        }
    } else if args.len() == 3 { package(Path::new(&args[1]), Path::new(&args[2]), true) }
                 else { Err("Usage: cofai-image WORKSPACE IMAGE_PATH".into()) };
    match result {
        Ok(value) => { let _ = writeln!(std::io::stdout(), "{value}"); }
        Err(error) => { eprintln!("{error}"); std::process::exit(1); }
    }
}

fn package_batch(root: &Path, paths: &[std::ffi::OsString]) -> Result<serde_json::Value, String> {
    let mut images = Vec::new();
    let mut total = 0;
    for path in paths {
        let image = package(root, Path::new(path), true)?;
        total += image["bytes"].as_u64().ok_or("Missing image size")?;
        if total > 409_600 {
            return Err("Combined images exceed 400 KiB; export smaller previews".into());
        }
        images.push(image);
    }
    Ok(json!({"images": images}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn jpeg_headers_and_truncation() {
        for marker in [0xc0, 0xc1, 0xc2] {
            let data = [0xff, 0xd8, 0xff, 0xe0, 0, 4, 12, 34,
                        0xff, marker, 0, 11, 8, 0, 24, 0, 32, 1, 1, 0x11, 0];
            assert_eq!(dimensions(&data).unwrap(), ("image/jpeg", 32, 24));
            for end in 0..data.len() { assert!(dimensions(&data[..end]).is_err()); }
        }
        for data in [vec![0xff, 0xd8, 0xff, 0xe0, 0, 0],
                     vec![0xff, 0xd8, 0xff, 0xda, 0, 2],
                     vec![0xff, 0xd8, 0xff, 0xff]] {
            assert!(dimensions(&data).is_err());
        }
    }
    #[test]
    fn base64_padding() {
        for (input, expected) in [("", ""), ("f", "Zg=="), ("fo", "Zm8="), ("foo", "Zm9v"), ("foobar", "Zm9vYmFy")] {
            assert_eq!(base64(input.as_bytes()), expected);
        }
    }
}
