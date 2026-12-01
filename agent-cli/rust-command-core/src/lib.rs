//! Validated local command proposals. Validation never approves or executes one.

use std::path::{Path, PathBuf};
use std::fmt;
use serde::{Deserialize, Serialize};

pub mod permissions;
pub mod input_ledger;
pub mod pixel_art;
pub mod provider_transport;
pub mod verification;
pub mod verification_handoff;
pub mod api;
pub mod agent_tools;
pub mod creative;
pub mod craft;
pub mod filmcraft;
pub mod gridcraft;
pub mod figcraft;
pub mod lightcraft;
pub mod cadcraft;
pub mod effectcraft;
pub mod materialcraft;
mod craft_paths;
pub mod texturecraft;
pub mod craft_anything;
#[cfg(windows)]
pub mod youtube_native;
#[cfg(windows)]
pub mod youtube;
#[cfg(windows)]
pub mod roles;
#[cfg(windows)]
pub mod transcripts;
#[cfg(windows)]
pub mod windows_job;
#[cfg(windows)]
pub mod runner;
#[cfg(windows)]
mod executable;

/// The fields corresponding to `shared/schemas/command-request.schema.json`.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CommandProposal {
    pub version: u32,
    pub argv: Vec<String>,
    pub cwd: String,
    pub timeout_ms: u64,
    pub output_limit_bytes: usize,
    #[serde(default, deserialize_with = "optional_env", skip_serializing_if = "Option::is_none")]
    pub env: Option<Vec<EnvironmentOverride>>,
}

/// A process-local environment override. Its value must never appear in Debug.
#[derive(Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EnvironmentOverride { pub name: String, pub value: String }

impl fmt::Debug for EnvironmentOverride {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("EnvironmentOverride").field("name", &"[redacted]")
            .field("value", &"[redacted]").finish()
    }
}

fn optional_env<'de, D>(deserializer: D) -> Result<Option<Vec<EnvironmentOverride>>, D::Error>
where D: serde::Deserializer<'de> {
    Vec::<EnvironmentOverride>::deserialize(deserializer).map(Some)
}

#[cfg(windows)]
fn env_names_equal(a: &str, b: &str) -> Result<bool, &'static str> {
    #[link(name = "kernel32")]
    extern "system" { fn CompareStringOrdinal(a: *const u16, alen: i32, b: *const u16, blen: i32, ignore_case: i32) -> i32; }
    let a: Vec<u16> = a.encode_utf16().collect();
    let b: Vec<u16> = b.encode_utf16().collect();
    // SAFETY: Both vectors remain alive; lengths are bounded before this call.
    match unsafe { CompareStringOrdinal(a.as_ptr(), a.len() as i32, b.as_ptr(), b.len() as i32, 1) } {
        0 => Err("environment name comparison failed"),
        2 => Ok(true),
        _ => Ok(false),
    }
}

#[cfg(not(windows))]
fn env_names_equal(a: &str, b: &str) -> Result<bool, &'static str> {
    Ok(a.eq_ignore_ascii_case(b))
}

/// Shared validation for both the approval gate and the private worker.
pub fn validate_environment(env: &[EnvironmentOverride]) -> Result<(), &'static str> {
    if env.len() > 128 { return Err("too many environment overrides"); }
    let mut total_bytes = 0_usize;
    let mut total_wide = 1_usize;
    for (index, item) in env.iter().enumerate() {
        if item.name.is_empty() || item.name.chars().count() > 256
            || item.name.chars().any(|c| c == '=' || (c as u32) < 32 || c == '\u{7f}')
            || item.value.chars().count() > 8192 || item.value.contains('\0') {
            return Err("invalid environment override");
        }
        total_bytes = total_bytes.checked_add(item.name.len() + item.value.len()).ok_or("environment overrides too large")?;
        total_wide = total_wide.checked_add(item.name.encode_utf16().count() + item.value.encode_utf16().count() + 2)
            .ok_or("environment overrides too large")?;
        if total_bytes > 65_536 || total_wide > 16_384 { return Err("environment overrides too large"); }
        for previous in &env[..index] {
            if env_names_equal(&previous.name, &item.name)? { return Err("duplicate environment name"); }
        }
    }
    Ok(())
}

/// A proposal whose starting directory was resolved inside the workspace.
/// This does not confine the process or constitute an approval.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ValidatedCommand {
    argv: Vec<String>,
    workspace: PathBuf,
    cwd: PathBuf,
    timeout_ms: u64,
    output_limit_bytes: usize,
    env: Vec<EnvironmentOverride>,
    #[cfg(windows)]
    executable_identity: executable::ExecutableIdentity,
}

impl ValidatedCommand {
    pub fn argv(&self) -> &[String] { &self.argv }
    pub fn workspace(&self) -> &Path { &self.workspace }
    pub fn cwd(&self) -> &Path { &self.cwd }
    pub fn timeout_ms(&self) -> u64 { self.timeout_ms }
    pub fn output_limit_bytes(&self) -> usize { self.output_limit_bytes }
    pub fn env(&self) -> &[EnvironmentOverride] { &self.env }
    #[cfg(windows)]
    pub(crate) fn executable_identity(&self) -> &executable::ExecutableIdentity { &self.executable_identity }
}

impl CommandProposal {
    pub fn validate(self, workspace: &Path) -> Result<ValidatedCommand, &'static str> {
        match (self.version, &self.env) {
            (1, None) | (2, Some(_)) => {},
            (1 | 2, _) => return Err("environment does not match command proposal version"),
            _ => return Err("unsupported command proposal version"),
        }
        let env = self.env.unwrap_or_default();
        validate_environment(&env)?;
        if self.argv.is_empty() || self.argv.len() > 128 || self.argv[0].is_empty()
            || self.argv.iter().any(|s| s.chars().count() > 8192 || s.contains('\0')) {
            return Err("invalid command arguments");
        }
        if self.cwd.is_empty() || self.cwd.chars().count() > 4096 || self.cwd.contains('\0') {
            return Err("invalid command working directory");
        }
        if !(1000..=3_600_000).contains(&self.timeout_ms) { return Err("invalid command timeout"); }
        if !(1024..=1_048_576).contains(&self.output_limit_bytes) { return Err("invalid command output limit"); }
        let root = workspace.canonicalize().map_err(|_| "workspace cannot be resolved")?;
        let requested = Path::new(&self.cwd);
        let cwd = if requested.is_absolute() { requested.to_path_buf() } else { root.join(requested) }
            .canonicalize().map_err(|_| "command working directory cannot be resolved")?;
        if !root.is_dir() || !cwd.is_dir() || !cwd.starts_with(&root) {
            return Err("command working directory must be inside the workspace");
        }
        let mut argv = self.argv;
        #[cfg(windows)]
        { argv[0] = executable::resolve(&argv[0], &cwd, &env)?; }
        #[cfg(windows)]
        let executable_identity = executable::guard(&argv[0]).map_err(|_| "executable cannot be checked")?.1;
        Ok(ValidatedCommand { argv, workspace: root, cwd, timeout_ms: self.timeout_ms,
                              output_limit_bytes: self.output_limit_bytes, env,
                              #[cfg(windows)] executable_identity })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn proposal() -> CommandProposal {
        CommandProposal { version: 1, argv: vec!["python".into(), "-c".into(), "print('hi')".into(), "".into()],
                          cwd: "tests".into(), timeout_ms: 10_000, output_limit_bytes: 4096, env: None }
    }

    #[test]
    fn validates_without_executing_and_rejects_escape() {
        let unique = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        let base = std::env::temp_dir().join(format!("cofai-command-{}-{unique}", std::process::id()));
        let root = base.join("workspace");
        std::fs::create_dir_all(root.join("tests")).unwrap();
        std::fs::create_dir_all(base.join("outside")).unwrap();
        let valid = proposal().validate(&root).unwrap();
        assert_eq!(valid.argv()[3], "");
        assert_eq!(valid.cwd(), root.join("tests").canonicalize().unwrap());
        let mut bad = proposal();
        bad.cwd = "../outside".into();
        assert!(bad.validate(&root).is_err());
        let mut bad = proposal();
        bad.argv[0].clear();
        assert!(bad.validate(&root).is_err());
        let mut bad = proposal();
        bad.timeout_ms = 999;
        assert!(bad.validate(&root).is_err());
        std::fs::remove_dir(base.join("outside")).unwrap();
        std::fs::remove_dir(root.join("tests")).unwrap();
        std::fs::remove_dir(&root).unwrap();
        std::fs::remove_dir(base).unwrap();
    }

    #[test]
    fn environment_contract_is_versioned_bounded_and_redacts_debug() {
        let root = std::env::current_dir().unwrap();
        let env = vec![EnvironmentOverride { name: "COFAI_TEST".into(), value: "sensitive-value-41".into() },
                       EnvironmentOverride { name: "EMPTY".into(), value: "".into() }];
        let mut input = proposal();
        input.cwd = ".".into();
        input.version = 2;
        input.env = Some(env.clone());
        assert!(!format!("{input:?}").contains("sensitive-value-41"));
        let validated = input.clone().validate(&root).unwrap();
        assert_eq!(validated.env(), &env);
        assert!(!format!("{validated:?}").contains("sensitive-value-41"));
        let mut bad = input.clone();
        bad.version = 1;
        assert!(bad.validate(&root).is_err());
        let mut bad = input.clone();
        bad.env = None;
        assert!(bad.validate(&root).is_err());
        let mut bad = input.clone();
        bad.env.as_mut().unwrap().push(EnvironmentOverride { name: "cofai_test".into(), value: "different".into() });
        assert!(bad.validate(&root).is_err());
        for invalid in ["", "A=B", "BAD\0NAME", "NEW\nLINE"] {
            let mut bad = input.clone();
            bad.env.as_mut().unwrap()[0].name = invalid.into();
            assert!(bad.validate(&root).is_err());
        }
        let mut bad = input.clone();
        bad.env.as_mut().unwrap()[0].value = "a\0b".into();
        assert!(bad.validate(&root).is_err());
        let mut bad = input.clone();
        bad.env = Some((0..129).map(|n| EnvironmentOverride { name: format!("X{n}"), value: "".into() }).collect());
        assert!(bad.validate(&root).is_err());
        let mut bad = input.clone();
        bad.env = Some((0..9).map(|n| EnvironmentOverride { name: format!("X{n}"), value: "x".repeat(8192) }).collect());
        assert!(bad.validate(&root).is_err());
        let raw = serde_json::json!({"version": 1, "argv": ["python"], "cwd": ".", "timeout_ms": 10000,
                                     "output_limit_bytes": 4096, "env": null});
        assert!(serde_json::from_value::<CommandProposal>(raw).is_err());
    }
}
