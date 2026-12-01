//! Explicitly saved bounded conversation snapshots, never executable instructions.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::fs::{self, OpenOptions};
use std::io::{Read, Write};
use std::os::windows::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use crate::roles::{secure_dir, secure_file, acquire_lock, create_directory, move_file};

const MAX_BYTES: usize = 900_000;
static NEXT_TEMP: AtomicU64 = AtomicU64::new(1);

#[derive(Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Snapshot {
    version: u32, name: String, provider: String, session_id: String,
    entries: Vec<String>, truncated: bool,
}
#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Stored { revision: u64, provider: String, session_id: String, snapshot: Option<Snapshot> }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Save { key: String, snapshot: Snapshot, expected_revision: u64 }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Load { key: String, provider: String, session_id: String }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Remove { key: String, provider: String, session_id: String, expected_revision: u64 }

fn identity(provider: &str, session: &str) -> Result<(), &'static str> {
    if provider.is_empty() || provider.len() > 40 || !provider.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_' || b == b'-')
        || session.is_empty() || session.chars().count() > 256 || session.trim() != session || session.chars().any(char::is_control) {
        return Err("invalid transcript identity");
    }
    Ok(())
}
fn key_valid(key: &str) -> Result<(), &'static str> {
    if key.len() != 64 || !key.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
        return Err("invalid transcript key");
    }
    Ok(())
}
impl Snapshot {
    fn validate(&self) -> Result<(), &'static str> {
        identity(&self.provider, &self.session_id)?;
        if self.version != 1 || self.name.is_empty() || self.name.chars().count() > 80 || self.name.trim() != self.name
            || self.name.chars().any(char::is_control) || self.entries.len() > 2000
            || self.entries.iter().any(|s| s.chars().count() > 8192 || s.chars().any(|c| c.is_control() && c != '\n' && c != '\t')) {
            return Err("invalid transcript snapshot");
        }
        if serde_json::to_vec(self).map_err(|_| "invalid transcript snapshot")?.len() > MAX_BYTES { return Err("transcript too large"); }
        Ok(())
    }
}

fn with_store<T>(root: &Path, create: bool, f: impl FnOnce(Option<&Path>) -> Result<T, &'static str>) -> Result<T, &'static str> {
    let _root = secure_dir(root, false).map_err(|_| "transcript root unavailable")?;
    let dir = root.join("transcripts-v1");
    if create { create_directory(&dir).map_err(|_| "transcript store unavailable")?; }
    let _lock = match acquire_lock(&dir) {
        Ok(lock) => lock,
        Err(e) if !create && e.kind() == std::io::ErrorKind::NotFound => return f(None),
        Err(_) => return Err("transcript store unavailable or busy"),
    };
    let records = dir.join("records");
    if create { create_directory(&records).map_err(|_| "transcript store unavailable")?; }
    let _records = match secure_dir(&records, false) {
        Ok(handle) => handle,
        Err(e) if !create && e.kind() == std::io::ErrorKind::NotFound => return f(None),
        Err(_) => return Err("transcript store unavailable"),
    };
    f(Some(&records))
}
fn read(dir: &Path, key: &str, provider: &str, session: &str) -> Result<Option<Stored>, &'static str> {
    let file = match secure_file(&dir.join(format!("{key}.json"))) {
        Ok(file) => file,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(_) => return Err("transcript file unavailable"),
    };
    let mut bytes = Vec::new();
    file.take((MAX_BYTES + 1) as u64).read_to_end(&mut bytes).map_err(|_| "transcript read failed")?;
    if bytes.len() > MAX_BYTES { return Err("stored transcript too large"); }
    let stored: Stored = serde_json::from_slice(&bytes).map_err(|_| "invalid stored transcript")?;
    if let Some(snapshot) = &stored.snapshot {
        snapshot.validate()?;
        if snapshot.provider != provider || snapshot.session_id != session { return Err("transcript identity mismatch"); }
    }
    if stored.revision == 0 || stored.provider != provider || stored.session_id != session { return Err("transcript identity mismatch"); }
    Ok(Some(stored))
}
fn write(dir: &Path, key: &str, stored: &Stored, replace: bool) -> Result<(), &'static str> {
    let bytes = serde_json::to_vec(stored).map_err(|_| "invalid transcript")?;
    if bytes.len() > MAX_BYTES { return Err("transcript too large"); }
    let mut pending = None;
    for _ in 0..16 {
        let path = dir.join(format!(".transcript-{}-{}.tmp", std::process::id(), NEXT_TEMP.fetch_add(1, Ordering::Relaxed)));
        match OpenOptions::new().write(true).create_new(true).share_mode(0).custom_flags(0x0020_0000).open(&path) {
            Ok(file) => { pending = Some((path, file)); break; },
            Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
            Err(_) => return Err("transcript write failed"),
        }
    }
    let (path, mut file) = pending.ok_or("transcript write failed")?;
    let result = (|| { file.write_all(&bytes)?; file.sync_all()?; drop(file); move_file(&path, &dir.join(format!("{key}.json")), replace) })();
    if result.is_err() { let _ = fs::remove_file(path); }
    result.map_err(|_| "transcript write failed")
}

pub fn call(root: PathBuf, method: &str, params: Value) -> Result<Value, &'static str> {
    match method {
        "transcript.save" => {
            let p: Save = serde_json::from_value(params).map_err(|_| "invalid transcript save")?;
            key_valid(&p.key)?; p.snapshot.validate()?;
            with_store(&root, true, |dir| {
                let dir = dir.ok_or("transcript store unavailable")?;
                let old = read(dir, &p.key, &p.snapshot.provider, &p.snapshot.session_id)?;
                let revision = old.as_ref().map_or(0, |s| s.revision);
                if revision != p.expected_revision { return Err("transcript revision conflict"); }
                if old.is_none() && fs::read_dir(dir).map_err(|_| "transcript store unavailable")?.take(257).count() >= 256 { return Err("transcript store is full"); }
                let revision = revision.checked_add(1).ok_or("transcript revision exhausted")?;
                write(dir, &p.key, &Stored { revision, provider:p.snapshot.provider.clone(), session_id:p.snapshot.session_id.clone(), snapshot: Some(p.snapshot) }, old.is_some())?;
                Ok(json!({"revision":revision}))
            })
        },
        "transcript.load" => {
            let p: Load = serde_json::from_value(params).map_err(|_| "invalid transcript load")?;
            key_valid(&p.key)?; identity(&p.provider, &p.session_id)?;
            with_store(&root, false, |dir| {
                let stored = match dir { Some(dir) => read(dir, &p.key, &p.provider, &p.session_id)?, None => None };
                Ok(match stored { Some(s) => json!({"snapshot":s.snapshot,"revision":s.revision}), None => json!({"snapshot":null,"revision":0}) })
            })
        },
        "transcript.remove" => {
            let p: Remove = serde_json::from_value(params).map_err(|_| "invalid transcript removal")?;
            key_valid(&p.key)?; identity(&p.provider, &p.session_id)?;
            with_store(&root, false, |dir| {
                let stored = match dir { Some(dir) => read(dir, &p.key, &p.provider, &p.session_id)?, None => None };
                if stored.as_ref().map_or(0, |s| s.revision) != p.expected_revision { return Err("transcript revision conflict"); }
                let removed = stored.as_ref().is_some_and(|s| s.snapshot.is_some());
                if removed {
                    let revision = p.expected_revision.checked_add(1).ok_or("transcript revision exhausted")?;
                    write(dir.unwrap(), &p.key, &Stored {revision, provider:p.provider, session_id:p.session_id, snapshot:None}, true)?;
                }
                Ok(json!({"removed":removed}))
            })
        },
        _ => Err("unsupported transcript operation"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn root() -> PathBuf {
        let p = std::env::temp_dir().join(format!("cofai-transcript-test-{}-{}", std::process::id(), NEXT_TEMP.fetch_add(1, Ordering::Relaxed)));
        fs::create_dir(&p).unwrap(); p
    }
    fn document() -> Value { json!({"version":1,"name":"Möss Scout","provider":"kiro","session_id":"opaque-session","entries":["You: hello","Agent: response"],"truncated":false}) }
    #[test]
    fn snapshot_roundtrip_revision_and_identity_are_enforced() {
        let root = root(); let key = "a".repeat(64);
        let identity = json!({"key":key,"provider":"kiro","session_id":"opaque-session"});
        assert!(call(root.clone(), "transcript.load", identity.clone()).unwrap()["snapshot"].is_null());
        let save = json!({"key":key,"snapshot":document(),"expected_revision":0});
        assert_eq!(call(root.clone(), "transcript.save", save.clone()).unwrap()["revision"], 1);
        assert_eq!(call(root.clone(), "transcript.save", save).unwrap_err(), "transcript revision conflict");
        assert!(call(root.clone(), "transcript.load", json!({"key":key,"provider":"codex","session_id":"opaque-session"})).is_err());
        let loaded = call(root.clone(), "transcript.load", identity).unwrap();
        assert_eq!(loaded["snapshot"], document());
        assert!(call(root.clone(), "transcript.remove", json!({"key":key,"provider":"kiro","session_id":"opaque-session","expected_revision":0})).is_err());
        assert_eq!(call(root.clone(), "transcript.remove", json!({"key":key,"provider":"kiro","session_id":"opaque-session","expected_revision":1})).unwrap()["removed"], true);
        let tombstone = call(root.clone(), "transcript.load", json!({"key":key,"provider":"kiro","session_id":"opaque-session"})).unwrap();
        assert!(tombstone["snapshot"].is_null());
        assert_eq!(tombstone["revision"], 2);
        assert!(call(root.clone(), "transcript.save", json!({"key":key,"snapshot":document(),"expected_revision":1})).is_err());
        assert_eq!(call(root.clone(), "transcript.save", json!({"key":key,"snapshot":document(),"expected_revision":2})).unwrap()["revision"], 3);
        assert!(call(root.clone(), "transcript.save", json!({"key":key,"snapshot":document(),"expected_revision":1})).is_err());
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn invalid_snapshots_do_not_change_saved_data() {
        let root = root(); let key = "b".repeat(64);
        call(root.clone(), "transcript.save", json!({"key":key,"snapshot":document(),"expected_revision":0})).unwrap();
        for bad in [json!(["\u{001b}[2J"]), json!(["x".repeat(8193)]), json!(vec!["x";2001]), json!(vec!["x".repeat(8000);120])] {
            let mut snapshot = document(); snapshot["entries"] = bad;
            assert!(call(root.clone(), "transcript.save", json!({"key":key,"snapshot":snapshot,"expected_revision":1})).is_err());
        }
        assert!(call(root.clone(), "transcript.load", json!({"key":"../escape","provider":"kiro","session_id":"opaque-session"})).is_err());
        let loaded = call(root.clone(), "transcript.load", json!({"key":key,"provider":"kiro","session_id":"opaque-session"})).unwrap();
        assert_eq!(loaded["revision"], 1);
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn concurrent_writers_cannot_both_commit_same_revision() {
        let root = root();
        let barrier = std::sync::Arc::new(std::sync::Barrier::new(2));
        let mut workers = Vec::new();
        for _ in 0..2 {
            let path = root.clone(); let barrier = barrier.clone();
            workers.push(std::thread::spawn(move || {
                barrier.wait();
                call(path, "transcript.save", json!({"key":"c".repeat(64),"snapshot":document(),"expected_revision":0}))
            }));
        }
        let results:Vec<_> = workers.into_iter().map(|w|w.join().unwrap()).collect();
        assert_eq!(results.iter().filter(|r|r.is_ok()).count(), 1);
        assert_eq!(results.iter().filter(|r| matches!(r, Err("transcript revision conflict"))).count(), 1);
        fs::remove_dir_all(root).unwrap();
    }
}
