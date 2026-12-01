//! Workspace-local, explicitly managed role definitions on Windows.
//!
//! The workspace, configuration, and role directories are held open without
//! delete sharing while operating. An exclusive configuration-directory handle
//! serializes cooperating processes. Reparse points are rejected before use.
use serde::{Deserialize, Serialize};
use std::fs::{self, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::windows::ffi::OsStrExt;
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};

const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
const FILE_FLAG_OPEN_REPARSE_POINT: u32 = 0x0020_0000;
const FILE_FLAG_BACKUP_SEMANTICS: u32 = 0x0200_0000;
const SHARE_READ_WRITE: u32 = 0x0000_0003;
const MOVEFILE_REPLACE_EXISTING: u32 = 0x1;
const MOVEFILE_WRITE_THROUGH: u32 = 0x8;
const MAX_ROLE_BYTES: u64 = 128 * 1024;
const MAX_ROLES: usize = 256;
const MAX_DIRECTORY_ENTRIES: usize = 1024;
static NEXT_TEMP: AtomicU64 = AtomicU64::new(1);

#[link(name = "kernel32")]
extern "system" { fn MoveFileExW(existing: *const u16, new: *const u16, flags: u32) -> i32; }

/// A suggestion for the user; selecting a role never applies this policy.
#[derive(Clone, Copy, PartialEq, Eq, Serialize, Deserialize, Default)]
#[serde(rename_all = "kebab-case")]
pub enum RecommendedMode {
    #[default]
    Ask,
    Automatic,
    UserOnly,
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Role {
    pub version: u32,
    pub name: String,
    pub title: String,
    pub mission: String,
    pub behavior: String,
    pub boundaries: String,
    pub instructions: String,
    #[serde(default)]
    pub recommended_mode: RecommendedMode,
}

#[derive(Serialize)]
pub struct RoleSummary { name: String, title: String }

pub fn validate_name(name: &str) -> Result<(), &'static str> {
    if name.is_empty() || name.len() > 40 || !name.as_bytes()[0].is_ascii_lowercase() && !name.as_bytes()[0].is_ascii_digit()
        || !name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-' || b == b'_') {
        return Err("invalid role name");
    }
    let reserved = matches!(name, "con" | "prn" | "aux" | "nul")
        || (name.len() == 4 && (name.starts_with("com") || name.starts_with("lpt"))
            && matches!(name.as_bytes()[3], b'1'..=b'9'));
    if reserved { return Err("reserved role name"); }
    Ok(())
}

impl Role {
    pub fn validate(&self) -> Result<(), &'static str> {
        if self.version != 1 { return Err("unsupported role version"); }
        validate_name(&self.name)?;
        for (text, min, max) in [(&self.title, 1, 120), (&self.mission, 1, 4096),
                                 (&self.behavior, 0, 4096), (&self.boundaries, 0, 4096),
                                 (&self.instructions, 0, 8192)] {
            let count = text.chars().count();
            if count < min || count > max || text.chars().any(|c| c.is_control() && c != '\n' && c != '\t')
                || (min > 0 && text.trim().is_empty()) {
                return Err("invalid role field");
            }
        }
        let encoded = serde_json::to_vec(self).map_err(|_| "invalid role document")?;
        if encoded.len() as u64 > MAX_ROLE_BYTES { return Err("role document is too large"); }
        Ok(())
    }
}

pub(crate) fn secure_dir(path: &Path, exclusive: bool) -> io::Result<File> {
    let file = OpenOptions::new().read(true).share_mode(if exclusive { 0 } else { SHARE_READ_WRITE })
        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT).open(path)?;
    let meta = file.metadata()?;
    if !meta.is_dir() || meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
        return Err(io::Error::other("unsafe role directory"));
    }
    Ok(file)
}

pub(crate) fn secure_file(path: &Path) -> io::Result<File> {
    let file = OpenOptions::new().read(true).share_mode(SHARE_READ_WRITE)
        .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT).open(path)?;
    let meta = file.metadata()?;
    if !meta.is_file() || meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
        return Err(io::Error::other("unsafe role file"));
    }
    Ok(file)
}

pub(crate) fn acquire_lock(path: &Path) -> io::Result<File> {
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        match secure_dir(path, true) {
            Err(error) if matches!(error.raw_os_error(), Some(32 | 33)) && Instant::now() < deadline => {
                std::thread::sleep(Duration::from_millis(20));
            }
            result => return result,
        }
    }
}

pub(crate) fn create_directory(path: &Path) -> io::Result<()> {
    match fs::create_dir(path) {
        Ok(()) => Ok(()),
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => Ok(()),
        Err(error) => Err(error),
    }
}

pub(crate) fn move_file(source: &Path, target: &Path, replace: bool) -> io::Result<()> {
    let source: Vec<u16> = source.as_os_str().encode_wide().chain(Some(0)).collect();
    let target: Vec<u16> = target.as_os_str().encode_wide().chain(Some(0)).collect();
    let flags = MOVEFILE_WRITE_THROUGH | if replace { MOVEFILE_REPLACE_EXISTING } else { 0 };
    // SAFETY: Both paths are NUL-terminated and remain live for this call.
    if unsafe { MoveFileExW(source.as_ptr(), target.as_ptr(), flags) } == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

pub struct RoleStore { workspace: PathBuf }

impl RoleStore {
    pub fn new(workspace: PathBuf) -> Self { Self { workspace } }

    fn with_roles<T>(&self, create: bool, f: impl FnOnce(Option<&Path>) -> Result<T, &'static str>) -> Result<T, &'static str> {
        let _workspace = secure_dir(&self.workspace, false).map_err(|_| "role workspace unavailable")?;
        let config = self.workspace.join(".cofai");
        if create { create_directory(&config).map_err(|_| "role store unavailable")?; }
        let _lock = match acquire_lock(&config) {
            Ok(lock) => lock,
            Err(error) if !create && error.kind() == io::ErrorKind::NotFound => return f(None),
            Err(_) => return Err("role store unavailable or busy"),
        };
        let roles = config.join("roles");
        if create { create_directory(&roles).map_err(|_| "role store unavailable")?; }
        let _roles = match secure_dir(&roles, false) {
            Ok(dir) => dir,
            Err(error) if !create && error.kind() == io::ErrorKind::NotFound => return f(None),
            Err(_) => return Err("role store unavailable"),
        };
        f(Some(&roles))
    }

    fn read(roles: &Path, name: &str) -> Result<Role, &'static str> {
        validate_name(name)?;
        let file = match secure_file(&roles.join(format!("{name}.json"))) {
            Ok(file) => file,
            Err(error) if error.kind() == io::ErrorKind::NotFound => return Err("role not found"),
            Err(_) => return Err("role file unavailable"),
        };
        let mut bytes = Vec::new();
        file.take(MAX_ROLE_BYTES + 1).read_to_end(&mut bytes).map_err(|_| "role file unavailable")?;
        if bytes.len() as u64 > MAX_ROLE_BYTES { return Err("invalid stored role"); }
        let role: Role = serde_json::from_slice(&bytes).map_err(|_| "invalid stored role")?;
        role.validate().map_err(|_| "invalid stored role")?;
        if role.name != name { return Err("invalid stored role"); }
        Ok(role)
    }

    fn write(roles: &Path, role: &Role, replace: bool) -> Result<(), &'static str> {
        role.validate()?;
        let target = roles.join(format!("{}.json", role.name));
        if replace { Self::read(roles, &role.name)?; }
        let encoded = serde_json::to_vec(role).map_err(|_| "invalid role document")?;
        let mut temporary = None;
        for _ in 0..16 {
            let seq = NEXT_TEMP.fetch_add(1, Ordering::Relaxed);
            let path = roles.join(format!(".cofai-role-{}-{seq}.tmp", std::process::id()));
            match OpenOptions::new().write(true).create_new(true).share_mode(0)
                .custom_flags(FILE_FLAG_OPEN_REPARSE_POINT).open(&path) {
                Ok(file) => { temporary = Some((path, file)); break; }
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(_) => return Err("role store unavailable"),
            }
        }
        let (temp, mut file) = temporary.ok_or("role store unavailable")?;
        let result = (|| -> io::Result<()> {
            file.write_all(&encoded)?;
            file.sync_all()?;
            drop(file);
            move_file(&temp, &target, replace)
        })();
        if result.is_err() { let _ = fs::remove_file(&temp); }
        match result {
            Ok(()) => Ok(()),
            Err(error) if !replace && (error.kind() == io::ErrorKind::AlreadyExists || matches!(error.raw_os_error(), Some(80 | 183))) => Err("role already exists"),
            Err(_) => Err("role store unavailable"),
        }
    }

    fn scan(roles: &Path) -> Result<Vec<RoleSummary>, &'static str> {
        let mut list = Vec::new();
        for (index, entry) in fs::read_dir(roles).map_err(|_| "role store unavailable")?.enumerate() {
            if index >= MAX_DIRECTORY_ENTRIES { return Err("role store contains too many entries"); }
            let entry = entry.map_err(|_| "role store unavailable")?;
            let filename = entry.file_name();
            let Some(filename) = filename.to_str() else { continue };
            let Some(name) = filename.strip_suffix(".json") else { continue };
            if validate_name(name).is_err() { continue; }
            if list.len() >= MAX_ROLES { return Err("role store contains too many roles"); }
            let role = Self::read(roles, name)?;
            list.push(RoleSummary { name: role.name, title: role.title });
        }
        list.sort_by(|a, b| a.name.cmp(&b.name));
        Ok(list)
    }

    pub fn create(&self, role: Role) -> Result<Role, &'static str> {
        role.validate()?;
        self.with_roles(true, |roles| {
            let roles = roles.ok_or("role store unavailable")?;
            if Self::scan(roles)?.len() >= MAX_ROLES { return Err("role store is full"); }
            Self::write(roles, &role, false)?;
            Ok(role)
        })
    }

    pub fn update(&self, role: Role) -> Result<Role, &'static str> {
        role.validate()?;
        self.with_roles(false, |roles| { Self::write(roles.ok_or("role not found")?, &role, true)?; Ok(role) })
    }

    pub fn get(&self, name: &str) -> Result<Role, &'static str> {
        validate_name(name)?;
        self.with_roles(false, |roles| Self::read(roles.ok_or("role not found")?, name))
    }

    pub fn set(&self, name: &str, field: &str, value: String) -> Result<Role, &'static str> {
        validate_name(name)?;
        self.with_roles(false, |roles| {
            let roles = roles.ok_or("role not found")?;
            let mut role = Self::read(roles, name)?;
            match field {
                "title" => role.title = value,
                "mission" => role.mission = value,
                "behavior" => role.behavior = value,
                "boundaries" => role.boundaries = value,
                "instructions" => role.instructions = value,
                "recommended_mode" => role.recommended_mode = match value.as_str() {
                    "ask" => RecommendedMode::Ask,
                    "automatic" => RecommendedMode::Automatic,
                    "user-only" => RecommendedMode::UserOnly,
                    _ => return Err("invalid recommended mode"),
                },
                _ => return Err("invalid role field name"),
            }
            Self::write(roles, &role, true)?;
            Ok(role)
        })
    }

    pub fn remove(&self, name: &str) -> Result<(), &'static str> {
        validate_name(name)?;
        self.with_roles(false, |roles| {
            let roles = roles.ok_or("role not found")?;
            Self::read(roles, name)?;
            fs::remove_file(roles.join(format!("{name}.json"))).map_err(|_| "role store unavailable")
        })
    }

    pub fn list(&self) -> Result<Vec<RoleSummary>, &'static str> {
        self.with_roles(false, |roles| {
            let Some(roles) = roles else { return Ok(Vec::new()) };
            Self::scan(roles)
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn root() -> PathBuf {
        let id = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let root = std::env::temp_dir().join(format!("cofai-roles-{}-{id}", std::process::id()));
        fs::create_dir(&root).unwrap();
        root
    }

    fn role(name: &str) -> Role {
        Role { version: 1, name: name.into(), title: "Engineer".into(), mission: "Build".into(),
               behavior: "Carefully".into(), boundaries: "Workspace".into(), instructions: "Review first".into(),
               recommended_mode: RecommendedMode::Ask }
    }

    fn cleanup(root: &Path) {
        let config = root.join(".cofai");
        if config.join("roles").exists() { fs::remove_dir(config.join("roles")).unwrap(); }
        if config.exists() { fs::remove_dir(config).unwrap(); }
        fs::remove_dir(root).unwrap();
    }

    #[test]
    fn explicit_create_update_set_and_remove_are_distinct() {
        let root = root();
        let store = RoleStore::new(root.clone());
        assert_eq!(store.list().unwrap().len(), 0);
        assert!(store.get("engineer").is_err());
        assert!(!root.join(".cofai").exists());
        store.create(role("engineer")).unwrap();
        assert_eq!(store.create(role("engineer")).err(), Some("role already exists"));
        assert_eq!(store.update(role("missing")).err(), Some("role not found"));
        assert_eq!(store.set("engineer", "behavior", "Thoughtful\nCareful".into()).unwrap().behavior, "Thoughtful\nCareful");
        assert_eq!(store.get("engineer").unwrap().behavior, "Thoughtful\nCareful");
        assert_eq!(store.list().unwrap().len(), 1);
        assert!(store.set("engineer", "name", "escape".into()).is_err());
        store.remove("engineer").unwrap();
        assert_eq!(store.remove("engineer").err(), Some("role not found"));
        cleanup(&root);
    }

    #[test]
    fn old_roles_default_to_ask_and_recommendations_do_not_apply_permissions() {
        let root = root();
        let config = root.join(".cofai");
        let roles = config.join("roles");
        fs::create_dir(&config).unwrap();
        fs::create_dir(&roles).unwrap();
        let old = serde_json::json!({"version": 1, "name": "legacy", "title": "Reviewer", "mission": "Review",
                                     "behavior": "", "boundaries": "", "instructions": ""});
        fs::write(roles.join("legacy.json"), serde_json::to_vec(&old).unwrap()).unwrap();
        let store = RoleStore::new(root.clone());
        assert!(store.get("legacy").unwrap().recommended_mode == RecommendedMode::Ask);
        let gate = crate::permissions::CommandGate::default();
        assert!(store.set("legacy", "recommended_mode", "automatic".into()).unwrap().recommended_mode == RecommendedMode::Automatic);
        assert_eq!(gate.mode().unwrap(), crate::permissions::Mode::Ask);
        assert!(store.set("legacy", "recommended_mode", "allow-everything".into()).is_err());
        assert!(store.get("legacy").unwrap().recommended_mode == RecommendedMode::Automatic);
        assert!(store.set("legacy", "recommended_mode", "user-only".into()).unwrap().recommended_mode == RecommendedMode::UserOnly);
        assert_eq!(gate.mode().unwrap(), crate::permissions::Mode::Ask);
        store.remove("legacy").unwrap();
        cleanup(&root);
    }

    #[test]
    fn malformed_recommendations_are_rejected_during_deserialization() {
        let mut value = serde_json::to_value(role("reviewer")).unwrap();
        value["recommended_mode"] = serde_json::json!("unrestricted");
        assert!(serde_json::from_value::<Role>(value).is_err());
    }

    #[test]
    fn names_content_and_symlink_files_are_rejected() {
        let root = root();
        let store = RoleStore::new(root.clone());
        for name in ["../outside", "CON", "con", "nul", "com1", "two.words", "with space", "-bad", ""] {
            assert!(store.create(role(name)).is_err());
        }
        let mut unsafe_role = role("engineer");
        unsafe_role.instructions = "text\x1b[2J".into();
        assert!(store.create(unsafe_role).is_err());
        store.create(role("engineer")).unwrap();
        let role_file = root.join(".cofai").join("roles").join("engineer.json");
        let target = root.join("outside.json");
        fs::write(&target, b"outside").unwrap();
        fs::remove_file(&role_file).unwrap();
        if std::os::windows::fs::symlink_file(&target, &role_file).is_ok() {
            assert!(store.get("engineer").is_err());
            assert!(store.remove("engineer").is_err());
            assert_eq!(fs::read(&target).unwrap(), b"outside");
            fs::remove_file(role_file).unwrap();
        }
        fs::remove_file(target).unwrap();
        cleanup(&root);
    }

    #[test]
    fn concurrent_field_updates_are_atomic() {
        let root = root();
        RoleStore::new(root.clone()).create(role("engineer")).unwrap();
        let left = root.clone();
        let right = root.clone();
        let one = std::thread::spawn(move || RoleStore::new(left).set("engineer", "behavior", "first".into()).is_ok());
        let two = std::thread::spawn(move || RoleStore::new(right).set("engineer", "boundaries", "second".into()).is_ok());
        assert!(one.join().unwrap());
        assert!(two.join().unwrap());
        let store = RoleStore::new(root.clone());
        let result = store.get("engineer").unwrap();
        assert_eq!(result.behavior, "first");
        assert_eq!(result.boundaries, "second");
        store.remove("engineer").unwrap();
        cleanup(&root);
    }

    #[test]
    fn concurrent_first_creates_do_not_overwrite_each_other() {
        let root = root();
        let left = root.clone();
        let right = root.clone();
        let barrier = std::sync::Arc::new(std::sync::Barrier::new(2));
        let first_barrier = std::sync::Arc::clone(&barrier);
        let a = std::thread::spawn(move || { first_barrier.wait(); RoleStore::new(left).create(role("first")).is_ok() });
        let b = std::thread::spawn(move || { barrier.wait(); RoleStore::new(right).create(role("second")).is_ok() });
        assert!(a.join().unwrap());
        assert!(b.join().unwrap());
        let store = RoleStore::new(root.clone());
        assert_eq!(store.list().unwrap().len(), 2);
        store.remove("first").unwrap();
        store.remove("second").unwrap();
        cleanup(&root);
    }

    #[test]
    fn oversized_role_directory_fails_closed() {
        let root = root();
        let config = root.join(".cofai");
        let roles = config.join("roles");
        fs::create_dir(&config).unwrap();
        fs::create_dir(&roles).unwrap();
        for n in 0..=MAX_ROLES {
            let name = format!("role{n}");
            fs::write(roles.join(format!("{name}.json")), serde_json::to_vec(&role(&name)).unwrap()).unwrap();
        }
        assert_eq!(RoleStore::new(root.clone()).list().err(), Some("role store contains too many roles"));
        assert!(RoleStore::new(root.clone()).create(role("extra")).is_err());
        for n in 0..=MAX_ROLES { fs::remove_file(roles.join(format!("role{n}.json"))).unwrap(); }
        cleanup(&root);
    }

    #[test]
    fn configuration_junction_is_rejected_without_touching_target() {
        use std::ffi::c_void;
        use std::os::windows::io::AsRawHandle;
        #[link(name = "kernel32")]
        extern "system" {
            fn DeviceIoControl(handle: *mut c_void, code: u32, input: *const c_void, input_size: u32,
                               output: *mut c_void, output_size: u32, returned: *mut u32, overlapped: *mut c_void) -> i32;
        }
        let root = root();
        let link = root.join(".cofai");
        let outside = root.join("outside");
        fs::create_dir(&link).unwrap();
        fs::create_dir(&outside).unwrap();
        let path = fs::canonicalize(&outside).unwrap();
        let text = path.to_string_lossy();
        let windows_path = text.strip_prefix(r"\\?\").unwrap_or(&text);
        let substitute: Vec<u16> = format!(r"\??\{windows_path}").encode_utf16().collect();
        let display: Vec<u16> = windows_path.encode_utf16().collect();
        let mut data = Vec::new();
        let path_bytes = (substitute.len() + 1 + display.len() + 1) * 2;
        data.extend_from_slice(&0xA000_0003_u32.to_le_bytes());
        data.extend_from_slice(&((8 + path_bytes) as u16).to_le_bytes());
        data.extend_from_slice(&0_u16.to_le_bytes());
        data.extend_from_slice(&0_u16.to_le_bytes());
        data.extend_from_slice(&((substitute.len() * 2) as u16).to_le_bytes());
        data.extend_from_slice(&(((substitute.len() + 1) * 2) as u16).to_le_bytes());
        data.extend_from_slice(&((display.len() * 2) as u16).to_le_bytes());
        for item in substitute.iter().chain(Some(&0)).chain(display.iter()).chain(Some(&0)) {
            data.extend_from_slice(&item.to_le_bytes());
        }
        let handle = OpenOptions::new().write(true).share_mode(7)
            .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT).open(&link).unwrap();
        let mut returned = 0;
        // SAFETY: The buffer and handle are live and lengths match the buffer.
        let ok = unsafe { DeviceIoControl(handle.as_raw_handle().cast(), 0x0009_00A4, data.as_ptr().cast(), data.len() as u32,
                                          std::ptr::null_mut(), 0, &mut returned, std::ptr::null_mut()) };
        drop(handle);
        if ok != 0 {
            let store = RoleStore::new(root.clone());
            assert!(store.create(role("engineer")).is_err());
            assert!(!outside.join("roles").exists());
        } else {
            eprintln!("Junction test skipped: host disallowed setting a reparse point");
        }
        fs::remove_dir(&link).unwrap();
        if ok != 0 {
            fs::create_dir(&link).unwrap();
            let roles_link = link.join("roles");
            fs::create_dir(&roles_link).unwrap();
            let handle = OpenOptions::new().write(true).share_mode(7)
                .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT).open(&roles_link).unwrap();
            let mut returned = 0;
            // SAFETY: The buffer and handle are live and lengths match the buffer.
            let created = unsafe { DeviceIoControl(handle.as_raw_handle().cast(), 0x0009_00A4, data.as_ptr().cast(), data.len() as u32,
                                                   std::ptr::null_mut(), 0, &mut returned, std::ptr::null_mut()) };
            drop(handle);
            assert_ne!(created, 0);
            assert!(RoleStore::new(root.clone()).create(role("engineer")).is_err());
            assert!(!outside.join("engineer.json").exists());
            fs::remove_dir(roles_link).unwrap();
            fs::remove_dir(&link).unwrap();
        }
        fs::remove_dir(&outside).unwrap();
        fs::remove_dir(root).unwrap();
    }
}
