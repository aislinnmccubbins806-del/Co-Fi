//! Windows direct-executable resolution, performed before user approval.
//!
//! This prevents the Rust standard library's automatic batch-file shell path.
//! It is not a sandbox or a cryptographic integrity check.
use std::ffi::{OsStr, OsString};
use std::fs::{File, OpenOptions};
use std::io;
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::os::windows::io::AsRawHandle;
use std::path::{Component, Path, PathBuf, Prefix};
use serde::{Deserialize, Serialize};

use crate::EnvironmentOverride;

const INVALID: &str = "command must resolve to an existing direct .exe; batch and other extensions are unsupported";

fn safe_parts(path: &Path) -> bool {
    for part in path.components() {
        match part {
            Component::Prefix(prefix) => match prefix.kind() {
                Prefix::Disk(_) | Prefix::VerbatimDisk(_) | Prefix::UNC(_, _) | Prefix::VerbatimUNC(_, _) => {},
                _ => return false,
            },
            Component::Normal(name) => {
                let Some(name) = name.to_str() else { return false };
                if name.contains(':') || name.ends_with(' ') || name.ends_with('.') { return false; }
            }
            _ => {},
        }
    }
    true
}

fn exe_extension(path: &Path) -> bool {
    path.extension().and_then(OsStr::to_str).is_some_and(|ext| ext.eq_ignore_ascii_case("exe"))
}

fn prepare(program: &str) -> Result<PathBuf, &'static str> {
    if program.is_empty() || program.ends_with(' ') || program.ends_with('.') { return Err(INVALID); }
    let mut path = PathBuf::from(program);
    if !safe_parts(&path) { return Err(INVALID); }
    if path.extension().is_none() {
        let mut name = path.into_os_string();
        name.push(".exe");
        path = name.into();
    }
    if !exe_extension(&path) { return Err(INVALID); }
    Ok(path)
}

fn canonical_exe(path: &Path) -> Option<PathBuf> {
    let canonical = path.canonicalize().ok()?;
    if !canonical.is_absolute() || !safe_parts(&canonical) || !exe_extension(&canonical) || !canonical.is_file() {
        return None;
    }
    Some(canonical)
}

pub fn resolve(program: &str, cwd: &Path, env: &[EnvironmentOverride]) -> Result<String, &'static str> {
    let path = prepare(program)?;
    let qualified = program.contains(['/', '\\']) || path.has_root()
        || matches!(path.components().next(), Some(Component::Prefix(_)));
    let found = if qualified {
        if path.has_root() && !path.is_absolute() || matches!(path.components().next(), Some(Component::Prefix(_))) && !path.is_absolute() {
            return Err(INVALID);
        }
        let candidate = if path.is_absolute() { path } else { cwd.join(path) };
        canonical_exe(&candidate)
    } else {
        let search = match env.iter().find(|item| item.name.eq_ignore_ascii_case("PATH")) {
            Some(item) => Some(OsString::from(&item.value)),
            None => std::env::var_os("PATH"),
        };
        search.and_then(|value| std::env::split_paths(&value)
            .filter(|dir| dir.is_absolute() && safe_parts(dir))
            .find_map(|dir| canonical_exe(&dir.join(&path))))
    };
    let found = found.ok_or(INVALID)?;
    found.to_str().map(str::to_owned).ok_or("resolved executable path is not valid Unicode")
}

/// Recheck the absolute canonical target before calling std::process::Command.
pub fn still_safe(program: &str) -> bool {
    let path = Path::new(program);
    if !path.is_absolute() || !safe_parts(path) || !exe_extension(path) { return false; }
    canonical_exe(path).is_some_and(|actual| actual == path)
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub(crate) struct ExecutableIdentity {
    volume: u32, index_high: u32, index_low: u32,
    size_high: u32, size_low: u32, modified_high: u32, modified_low: u32,
}

#[repr(C)]
#[derive(Default)]
struct FileTime { low: u32, high: u32 }
#[repr(C)]
#[derive(Default)]
struct FileInfo {
    attributes: u32, created: FileTime, accessed: FileTime, modified: FileTime,
    volume: u32, size_high: u32, size_low: u32, links: u32, index_high: u32, index_low: u32,
}

/// Open without write or delete sharing and verify the canonical path while held.
/// Existing writable mappings and ancestors of the file are not protected.
pub(crate) fn guard(program: &str) -> io::Result<(File, ExecutableIdentity)> {
    const FILE_FLAG_OPEN_REPARSE_POINT: u32 = 0x0020_0000;
    const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
    #[link(name = "kernel32")]
    extern "system" { fn GetFileInformationByHandle(handle: *mut std::ffi::c_void, info: *mut FileInfo) -> i32; }
    let file = OpenOptions::new().read(true).share_mode(1)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT).open(program)?;
    let metadata = file.metadata()?;
    if !metadata.is_file() || metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 || !still_safe(program) {
        return Err(io::Error::other("approved executable unavailable or changed"));
    }
    let mut info = FileInfo::default();
    // SAFETY: the file handle remains open and info points to writable storage.
    if unsafe { GetFileInformationByHandle(file.as_raw_handle(), &mut info) } == 0 {
        return Err(io::Error::last_os_error());
    }
    let identity = ExecutableIdentity { volume: info.volume, index_high: info.index_high, index_low: info.index_low,
        size_high: info.size_high, size_low: info.size_low, modified_high: info.modified.high, modified_low: info.modified.low };
    Ok((file, identity))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn guard_blocks_replacement_and_writes_until_released() {
        let id = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let dir = std::env::temp_dir().join(format!("cofai-exe-{}-{id}", std::process::id()));
        std::fs::create_dir(&dir).unwrap();
        let path = dir.join("copy.exe");
        std::fs::copy(std::env::current_exe().unwrap(), &path).unwrap();
        let canonical = path.canonicalize().unwrap();
        let (handle, _) = guard(canonical.to_str().unwrap()).unwrap();
        assert!(std::fs::remove_file(&path).is_err());
        assert!(OpenOptions::new().write(true).open(&path).is_err());
        drop(handle);
        std::fs::remove_file(&path).unwrap();
        std::fs::remove_dir(&dir).unwrap();
    }
}
