//! A filesystem handoff to a separately user-launched, interactive verification host.
//! Queue contents and reports are untrusted evidence, never execution authority.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{fs::{self, OpenOptions}, io::{self, Read, Write, IsTerminal}, path::{Path, PathBuf},
    process::{Command, Stdio}, time::{Duration, Instant, SystemTime, UNIX_EPOCH}};

type Result<T> = std::result::Result<T, String>;
const MAX_JSON: u64 = 16 * 1024;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
struct Request { version: u32, id: String, check: String }

#[derive(Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct State { version: u32, state: String }

fn err(error: impl std::fmt::Display) -> String { error.to_string() }
fn valid_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 80 && id.bytes().all(|b| b.is_ascii_digit() || b == b'-')
}
fn script_name(check: &str) -> Result<&'static str> {
    match check {
        "kiro-startup" => Ok("probe-kiro-startup.py"),
        "codex-startup" => Ok("probe-codex-startup.py"),
        _ => Err("unsupported startup check".into()),
    }
}

// Inspect lexical ancestors too: canonicalizing first would hide a junction.
fn safe_existing(path: &Path, directory: bool) -> Result<()> {
    if !path.is_absolute() || path.components().any(|c| matches!(c, std::path::Component::ParentDir)) {
        return Err("absolute paths without parent traversal are required".into());
    }
    for ancestor in path.ancestors() {
        let metadata = fs::symlink_metadata(ancestor).map_err(err)?;
        #[cfg(windows)]
        {
            use std::os::windows::fs::MetadataExt;
            if metadata.file_attributes() & 0x400 != 0 { return Err("reparse paths are not allowed".into()); }
        }
        if metadata.file_type().is_symlink() { return Err("symlink paths are not allowed".into()); }
        if ancestor == path {
            if (directory && !metadata.is_dir()) || (!directory && !metadata.is_file()) {
                return Err("unexpected filesystem object".into());
            }
        } else if !metadata.is_dir() { return Err("path ancestor is not a directory".into()); }
    }
    Ok(())
}
fn root_path(root: &Path) -> Result<PathBuf> {
    safe_existing(root, true)?;
    root.canonicalize().map_err(err)
}
fn queue(root: &Path, create: bool) -> Result<PathBuf> {
    let mut path = root.to_path_buf();
    for part in [".tools", "verification-handoff"] {
        path.push(part);
        if create {
            match fs::create_dir(&path) {
                Ok(()) => (),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
                Err(e) => return Err(err(e)),
            }
        }
        safe_existing(&path, true)?;
    }
    Ok(path)
}
fn job(root: &Path, id: &str) -> Result<PathBuf> {
    if !valid_id(id) { return Err("invalid request id".into()); }
    let path = queue(root, false)?.join(id);
    safe_existing(&path, true)?;
    Ok(path)
}
fn read_json<T: serde::de::DeserializeOwned>(path: &Path) -> Result<T> {
    safe_existing(path, false)?;
    let file = fs::File::open(path).map_err(err)?;
    if !file.metadata().map_err(err)?.is_file() || file.metadata().map_err(err)?.len() > MAX_JSON {
        return Err("JSON must be a regular file of at most 16 KiB".into());
    }
    let mut bytes = Vec::new();
    file.take(MAX_JSON + 1).read_to_end(&mut bytes).map_err(err)?;
    if bytes.len() as u64 > MAX_JSON { return Err("JSON exceeds 16 KiB".into()); }
    serde_json::from_slice(&bytes).map_err(err)
}
fn create_json(path: &Path, value: &impl Serialize) -> Result<()> {
    safe_existing(path.parent().ok_or("missing parent")?, true)?;
    let bytes = serde_json::to_vec(value).map_err(err)?;
    if bytes.len() as u64 > MAX_JSON { return Err("JSON exceeds 16 KiB".into()); }
    let mut file = OpenOptions::new().write(true).create_new(true).open(path).map_err(err)?;
    file.write_all(&bytes).map_err(err)?;
    file.sync_all().map_err(err)
}
fn request_at(directory: &Path, id: &str) -> Result<Request> {
    let request: Request = read_json(&directory.join("request.json"))?;
    if request.version != 1 || request.id != id || !valid_id(&request.id) {
        return Err("invalid request contract".into());
    }
    script_name(&request.check)?;
    Ok(request)
}
fn mark(directory: &Path, state: &str) -> Result<()> {
    create_json(&directory.join(format!("{state}.json")), &State { version: 1, state: state.into() })
}
fn present(path: &Path) -> Result<bool> {
    match fs::symlink_metadata(path) {
        Ok(_) => { safe_existing(path, false)?; Ok(true) },
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(false),
        Err(e) => Err(err(e)),
    }
}
fn claim(directory: &Path, request: &Request) -> Result<()> {
    // Never reclaim, even after a crash. A user must create a fresh request.
    create_json(&directory.join("claimed.json"), request)
}

/// Stage a fixed check only. This function never starts a process.
pub fn request(root: &Path, check: &str) -> Result<Value> {
    script_name(check)?;
    let root = root_path(root)?;
    let queue = queue(&root, true)?;
    let stamp = SystemTime::now().duration_since(UNIX_EPOCH).map_err(err)?.as_nanos();
    let id = format!("{}-{stamp}", std::process::id());
    let directory = queue.join(&id);
    fs::create_dir(&directory).map_err(err)?;
    let request = Request { version: 1, id: id.clone(), check: check.into() };
    create_json(&directory.join("request.json"), &request)?;
    Ok(json!({"version":1,"id":id,"check":check,"state":"pending","report_path":directory.join("report.json")}))
}

fn inspected_report(directory: &Path, request: &Request) -> Result<Value> {
    let report: Value = read_json(&directory.join("report.json"))?;
    let inspected = crate::verification::inspect(report).map_err(err)?;
    let (check, provider) = if request.check == "kiro-startup" { ("acp_startup", "kiro") } else { ("codex_startup", "codex") };
    if inspected["check"] != check || inspected["provider"] != provider {
        return Err("report does not match requested startup check".into());
    }
    Ok(inspected)
}
/// Status is imported filesystem evidence, not proof of execution or identity.
pub fn status(root: &Path, id: &str) -> Result<Value> {
    let root = root_path(root)?;
    let directory = job(&root, id)?;
    let request = request_at(&directory, id)?;
    let mut state = "pending";
    let claimed = present(&directory.join("claimed.json"))?;
    if claimed {
        let frozen: Request = read_json(&directory.join("claimed.json"))?;
        if frozen != request { return Err("request changed after claim".into()); }
        state = "unknown";
    }
    let mut observed = Vec::new();
    for candidate in ["started", "denied", "completed", "failed", "unknown"] {
        let path = directory.join(format!("{candidate}.json"));
        if present(&path)? {
            let record: State = read_json(&path)?;
            if record.version != 1 || record.state != candidate { return Err("invalid state record".into()); }
            observed.push(candidate);
            state = candidate;
        }
    }
    let started = observed.contains(&"started");
    let terminal_count = observed.iter().filter(|value| **value != "started").count();
    if (!claimed && !observed.is_empty()) || terminal_count > 1
        || (started && observed.contains(&"denied"))
        || (!started && (observed.contains(&"completed") || observed.contains(&"failed"))) {
        return Err("inconsistent verification state records; outcome cannot be confirmed".into());
    }
    let mut result = json!({"version":1,"id":id,"check":request.check,"state":state,
        "report_path":directory.join("report.json"),"evidence":"untrusted_local_handoff",
        "notice":"Startup reports are imported evidence, not authenticated proof; started does not prove a process is still running. Claimed requests are never replayed."});
    if state == "completed" || (state == "failed" && present(&directory.join("report.json"))?) {
        result["report"] = inspected_report(&directory, &request)?;
        if state == "completed" && result["report"]["startup_status"] != "passed" {
            return Err("completed marker conflicts with startup report".into());
        }
    }
    Ok(result)
}

/// Bounded read-only inventory; never creates a queue, claims or launches work.
pub fn list(root: &Path) -> Result<Value> {
    let root = root_path(root)?;
    let mut directory = root.clone();
    for component in [".tools", "verification-handoff"] {
        directory.push(component);
        match fs::symlink_metadata(&directory) {
            Err(e) if e.kind() == io::ErrorKind::NotFound =>
                return Ok(json!({"requests":[],"truncated":false,"evidence":"untrusted_local_handoff"})),
            Err(e) => return Err(err(e)),
            Ok(_) => safe_existing(&directory, true)?,
        }
    }
    let mut entries = Vec::new();
    let mut truncated = false;
    for (index, entry) in fs::read_dir(&directory).map_err(err)?.enumerate() {
        if index >= 1000 { truncated = true; break; }
        let entry = entry.map_err(err)?;
        let Some(id) = entry.file_name().to_str().map(str::to_owned) else { continue; };
        if !valid_id(&id) { continue; }
        entries.push(id);
    }
    entries.sort();
    if entries.len() > 50 { entries.truncate(50); truncated = true; }
    let requests: Vec<Value> = entries.into_iter().map(|id| {
        match status(&root, &id) {
            Ok(value) => json!({"id":id,"check":value["check"],"state":value["state"]}),
            // Do not echo malformed content or mistake unreadable evidence for
            // pending work. Other valid requests remain discoverable.
            Err(_) => json!({"id":id,"state":"invalid","notice":"Request evidence could not be validated"}),
        }
    }).collect();
    Ok(json!({"requests":requests,"truncated":truncated,"evidence":"untrusted_local_handoff"}))
}

fn argv(probe_root: &Path, directory: &Path, check: &str, python: &Path) -> Result<Vec<String>> {
    // Only the user-launched host selects this resource root; request JSON has
    // no executable or script-location field. Recheck it after human review.
    let probe_root = root_path(probe_root)?;
    if !python.is_absolute() { return Err("PYTHON must be an absolute executable path".into()); }
    safe_existing(python, false)?;
    #[cfg(windows)]
    if !python.extension().and_then(|ext| ext.to_str()).is_some_and(|ext| ext.eq_ignore_ascii_case("exe")) {
        return Err("PYTHON must be an .exe, not a shell script".into());
    }
    let script = probe_root.join("scripts").join(script_name(check)?);
    safe_existing(&script, false)?;
    if present(&directory.join("report.json"))? { return Err("report already exists; create a new request".into()); }
    let mut args = vec![python.to_string_lossy().into_owned(), "-I".into(), script.to_string_lossy().into_owned(),
        "--timeout".into(), "15".into(), "--report".into(), directory.join("report.json").to_string_lossy().into_owned()];
    if check == "kiro-startup" { args.extend(["--engine".into(), "v1".into()]); }
    Ok(args)
}

#[cfg(windows)]
fn own_process() -> Result<&'static crate::windows_job::WindowsJob> {
    let job = crate::windows_job::WindowsJob::new().map_err(err)?;
    job.assign_current_process().map_err(err)?;
    // This process belongs to the job. Windows closes the handle on process exit,
    // including Ctrl+C, killing descendants. Dropping it here would kill us too.
    Ok(Box::leak(Box::new(job)))
}

/// Internal worker still performs the full human review. It is not an execute mode.
/// A separate process gives every reviewed probe its own kill-on-close job.
pub fn review_worker(root: &Path, python: &Path, id: &str) -> Result<()> {
    review_worker_with_probes(root, python, id, root)
}

/// Installed resources may live outside the queue/workspace. This entry point
/// retains the same interactive review and one-shot claim as the default worker.
pub fn review_worker_with_probes(root: &Path, python: &Path, id: &str, probe_root: &Path) -> Result<()> {
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
        return Err("verification review requires a human terminal (no redirected input/output)".into());
    }
    #[cfg(not(windows))]
    { let _ = (root, python, id, probe_root); Err("process ownership is unavailable on this platform; nothing launched".into()) }
    #[cfg(windows)]
    {
        let ownership = own_process()?;
        let root = root_path(root)?;
        let probe_root = root_path(probe_root)?;
        let directory = job(&root, id)?;
        let frozen = request_at(&directory, id)?;
        claim(&directory, &frozen)?;
        let result = (|| -> Result<()> {
            let args = argv(&probe_root, &directory, &frozen.check, python)?;
            println!("\nFrozen request: {}", serde_json::to_string(&frozen).map_err(err)?);
            println!("Trust required: this runs the selected probe resource root's Python scripts and the user's provider registry in the normal user profile. They are executable code, not sandboxed. No model prompts are requested. Review the probe resources and provider configuration yourself.");
            println!("Probe resources: {}", serde_json::to_string(&probe_root).map_err(err)?);
            println!("cwd: {}", serde_json::to_string(&root).map_err(err)?);
            println!("Exact argv (no shell): {}", serde_json::to_string(&args).map_err(err)?);
            println!("Type RUN {id} to run once, or DENY {id} to decline:");
            io::stdout().flush().map_err(err)?;
            let mut answer = String::new();
            io::stdin().take(256).read_line_limited(&mut answer)?;
            if answer.trim_end_matches(['\r', '\n']) == format!("DENY {id}") {
                return mark(&directory, "denied");
            }
            if answer.trim_end_matches(['\r', '\n']) != format!("RUN {id}") {
                return Err("no matching explicit RUN decision; request remains claimed and will not run".into());
            }
            safe_existing(&directory, true)?;
            if request_at(&directory, id)? != frozen { return Err("request changed during review".into()); }
            if argv(&probe_root, &directory, &frozen.check, python)? != args { return Err("command changed during review".into()); }
            mark(&directory, "started")?;
            let mut child = Command::new(&args[0]).args(&args[1..]).current_dir(&root)
                .stdin(Stdio::null()).stdout(Stdio::inherit()).stderr(Stdio::inherit()).spawn().map_err(err)?;
            let deadline = Instant::now() + Duration::from_secs(60);
            let exit = loop {
                if let Some(exit) = child.try_wait().map_err(err)? { break exit; }
                if Instant::now() >= deadline {
                    let _ = mark(&directory, "unknown");
                    eprintln!("Startup probe exceeded 60 seconds; outcome unknown, no retry.");
                    // Includes this worker and all inherited provider descendants.
                    ownership.terminate().map_err(err)?;
                    return Err("timeout; process tree termination requested".into());
                }
                std::thread::sleep(Duration::from_millis(100));
            };
            match inspected_report(&directory, &frozen) {
                Ok(report) => {
                    let state = if exit.success() && report["startup_status"] == "passed" { "completed" } else { "failed" };
                    mark(&directory, state)?;
                    println!("{}", json!({"id":id,"state":state,"report":report,
                        "notice":"Untrusted imported startup evidence; not authenticated proof."}));
                },
                Err(error) => { mark(&directory, "failed")?; eprintln!("No valid bounded startup report: {error}"); },
            }
            Ok(())
        })();
        if result.is_err() { let _ = mark(&directory, "unknown"); }
        result
    }
}

// Read one bounded line without buffering past it, so a decision cannot consume
// later terminal input. No redirected/queued stdin is accepted by the host.
trait LimitedLine { fn read_line_limited(&mut self, output: &mut String) -> Result<()>; }
impl<R: Read> LimitedLine for R {
    fn read_line_limited(&mut self, output: &mut String) -> Result<()> {
        let mut bytes = Vec::new();
        let mut byte = [0];
        while self.read(&mut byte).map_err(err)? != 0 {
            bytes.push(byte[0]);
            if byte[0] == b'\n' { break; }
        }
        if !bytes.ends_with(b"\n") { return Err("review requires a complete bounded decision line".into()); }
        *output = String::from_utf8(bytes).map_err(err)?;
        Ok(())
    }
}

/// User-launched terminal supervisor. Every internal worker still reviews anew.
fn pending_requests(root: &Path, max_entries: usize) -> Result<Vec<String>> {
    let mut pending = Vec::new();
    for (index, entry) in fs::read_dir(queue(root, false)?).map_err(err)?.enumerate() {
        if index >= max_entries {
            return Err("verification queue exceeds the 1000-entry host limit; no request was selected. Stop hosts and archive reviewed terminal requests outside the queue; never remove active or unknown claims to retry them".into());
        }
        let entry = entry.map_err(err)?;
        let Some(id) = entry.file_name().to_str().map(str::to_owned) else { continue; };
        if !valid_id(&id) { continue; }
        let directory = job(root, &id)?;
        if !present(&directory.join("claimed.json"))? && request_at(&directory, &id).is_ok()
            && status(root, &id)?["state"] == "pending" {
            pending.push(id);
        }
    }
    pending.sort();
    Ok(pending)
}

pub fn host(root: &Path, python: &Path, once: bool) -> Result<()> {
    host_with_probes(root, python, root, once)
}

/// Select probe resources at host launch, independently of the queued workspace.
pub fn host_with_probes(root: &Path, python: &Path, probe_root: &Path, once: bool) -> Result<()> {
    if !io::stdin().is_terminal() || !io::stdout().is_terminal() {
        return Err("launch the verification host yourself in an interactive terminal".into());
    }
    #[cfg(not(windows))]
    { let _ = (root, python, probe_root, once); Err("process ownership is unavailable on this platform; nothing launched".into()) }
    #[cfg(windows)]
    {
        let _ownership = own_process()?; // No subprocess before ownership succeeds.
        let root = root_path(root)?;
        let probe_root = root_path(probe_root)?;
        safe_existing(python, false)?;
        queue(&root, true)?;
        let executable = std::env::current_exe().map_err(err)?;
        safe_existing(&executable, false)?;
        println!("Verification host: every request requires typed RUN ID or DENY ID. Ctrl+C stops this host and owned processes. No automatic approvals.");
        loop {
            let pending = pending_requests(&root, 1000)?;
            if let Some(id) = pending.first() {
                // The worker creates the claim atomically; competing hosts cannot replay it.
                let exit = Command::new(&executable).arg("--review-worker").arg(&root).arg(python).arg(id)
                    .arg("--probes").arg(&probe_root)
                    .current_dir(&root).stdin(Stdio::inherit()).stdout(Stdio::inherit()).stderr(Stdio::inherit())
                    .status().map_err(err)?;
                if !exit.success() { eprintln!("Review worker exited unsuccessfully; inspect status. Claimed requests will not be retried."); }
                if once { return Ok(()); }
            } else if once { println!("No pending requests."); return Ok(()); }
            std::thread::sleep(Duration::from_secs(1));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn fixture() -> PathBuf {
        static NEXT: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let root = std::env::temp_dir().join(format!("cofai-handoff-test-{}-{}-{}", std::process::id(),
            NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed),
            SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir(&root).unwrap(); root
    }
    #[test]
    fn selected_probe_resources_override_workspace_shadow_script() {
        let root = fixture();
        let resources = fixture();
        fs::create_dir(root.join("scripts")).unwrap();
        fs::create_dir(resources.join("scripts")).unwrap();
        let python = resources.join("python.exe");
        fs::write(&python, "fixture only; never executed").unwrap();
        for (check, name) in [("kiro-startup", "probe-kiro-startup.py"), ("codex-startup", "probe-codex-startup.py")] {
            fs::write(root.join("scripts").join(name), "workspace shadow").unwrap();
            fs::write(resources.join("scripts").join(name), "trusted resources fixture").unwrap();
            let staged = request(&root, check).unwrap();
            let directory = job(&root, staged["id"].as_str().unwrap()).unwrap();
            let args = argv(&resources, &directory, check, &python).unwrap();
            assert_eq!(args[1], "-I");
            assert_eq!(Path::new(&args[2]), resources.canonicalize().unwrap().join("scripts").join(name));
            assert_ne!(Path::new(&args[2]), root.canonicalize().unwrap().join("scripts").join(name));
            assert_eq!(Path::new(&args[6]), directory.join("report.json"));
            // Legacy default still selects ROOT/scripts when explicitly supplied.
            let legacy = argv(&root, &directory, check, &python).unwrap();
            assert_eq!(legacy[1], "-I");
            assert_eq!(Path::new(&legacy[2]), root.canonicalize().unwrap().join("scripts").join(name));
        }
        fs::remove_dir_all(root).unwrap();
        fs::remove_dir_all(resources).unwrap();
    }
    #[test]
    fn contradictory_or_unsupported_completion_is_rejected() {
        let root = fixture();
        let staged = request(&root, "kiro-startup").unwrap();
        let id = staged["id"].as_str().unwrap();
        let directory = job(&root, id).unwrap();
        mark(&directory, "completed").unwrap();
        assert!(status(&root, id).is_err()); // No claim or execution record.
        assert!(pending_requests(&root, 1000).is_err());
        claim(&directory, &request_at(&directory, id).unwrap()).unwrap();
        assert!(status(&root, id).is_err());
        mark(&directory, "started").unwrap();
        assert!(status(&root, id).is_err()); // No report.
        let mut report = json!({"version":1,"check":"acp_startup","provider":"kiro","scope":"local_process",
            "profile_lookup":"available","model_prompt_sent":false,
            "steps":(["process_start","initialize","session_new","cleanup"].map(|name| json!({"name":name,"status":"passed"})))});
        create_json(&directory.join("report.json"), &report).unwrap();
        assert_eq!(status(&root, id).unwrap()["state"], "completed");
        report["steps"][2]["status"] = json!("failed");
        fs::write(directory.join("report.json"), serde_json::to_vec(&report).unwrap()).unwrap();
        assert!(status(&root, id).is_err());
        mark(&directory, "denied").unwrap();
        assert!(status(&root, id).is_err());
        assert_eq!(list(&root).unwrap()["requests"][0]["state"], "invalid");
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn full_host_queue_fails_instead_of_silently_skipping_work() {
        let root = fixture();
        request(&root, "kiro-startup").unwrap();
        assert_eq!(pending_requests(&root, 1).unwrap().len(), 1);
        fs::write(queue(&root, false).unwrap().join("unrelated-file"), "ignored").unwrap();
        assert!(pending_requests(&root, 1).unwrap_err().contains("no request was selected"));
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn inventory_is_read_only_and_keeps_invalid_entries_visible() {
        let root = fixture();
        assert_eq!(list(&root).unwrap()["requests"], json!([]));
        assert!(!root.join(".tools").exists());
        let staged = request(&root, "kiro-startup").unwrap();
        let id = staged["id"].as_str().unwrap();
        let directory = job(&root, id).unwrap();
        let frozen = request_at(&directory, id).unwrap();
        claim(&directory, &frozen).unwrap();
        mark(&directory, "denied").unwrap();
        let invalid = queue(&root, false).unwrap().join("1-2");
        fs::create_dir(&invalid).unwrap();
        fs::write(invalid.join("request.json"), "not json").unwrap();
        let inventory = list(&root).unwrap();
        assert_eq!(inventory["requests"].as_array().unwrap().len(), 2);
        assert!(inventory["requests"].as_array().unwrap().iter().any(|v| v["id"] == id && v["state"] == "denied"));
        assert!(inventory["requests"].as_array().unwrap().iter().any(|v| v["state"] == "invalid"));
        assert_eq!(status(&root, id).unwrap()["state"], "denied");
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn inventory_marks_partial_results() {
        let root = fixture();
        let directory = queue(&root, true).unwrap();
        for i in 0..51 { fs::create_dir(directory.join(format!("1-{i}"))).unwrap(); }
        let inventory = list(&root).unwrap();
        assert_eq!(inventory["requests"].as_array().unwrap().len(), 50);
        assert_eq!(inventory["truncated"], true);
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn fixed_contract_and_one_shot_claim() {
        let root = fixture();
        assert!(request(&root, "arbitrary-command").is_err());
        let staged = request(&root, "kiro-startup").unwrap();
        let id = staged["id"].as_str().unwrap();
        assert_eq!(status(&root, id).unwrap()["state"], "pending");
        let directory = job(&root, id).unwrap();
        let frozen = request_at(&directory, id).unwrap();
        claim(&directory, &frozen).unwrap();
        assert!(claim(&directory, &frozen).is_err());
        assert_eq!(status(&root, id).unwrap()["state"], "unknown");
        mark(&directory, "denied").unwrap();
        assert_eq!(status(&root, id).unwrap()["state"], "denied");
        assert!(status(&root, "../escape").is_err());
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn extra_fields_and_oversized_json_are_rejected() {
        assert!(serde_json::from_value::<Request>(json!({"version":1,"id":"1-2","check":"kiro-startup","argv":["anything"]})).is_err());
        let root = fixture();
        let path = root.join("large.json");
        fs::write(&path, vec![b' '; MAX_JSON as usize + 1]).unwrap();
        assert!(read_json::<Value>(&path).is_err());
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn report_must_match_requested_provider_and_check() {
        let root = fixture();
        let staged = request(&root, "codex-startup").unwrap();
        let id = staged["id"].as_str().unwrap();
        let directory = job(&root, id).unwrap();
        let frozen = request_at(&directory, id).unwrap();
        let mut report = json!({"version":1,"check":"acp_startup","provider":"kiro",
            "scope":"local_process","model_prompt_sent":false,"profile_lookup":"unknown",
            "steps":(["process_start","initialize","session_new","cleanup"].map(|name|
                json!({"name":name,"status":"passed"})))});
        create_json(&directory.join("report.json"), &report).unwrap();
        assert!(inspected_report(&directory, &frozen).is_err());
        report["check"] = json!("codex_startup");
        report["steps"][2]["name"] = json!("thread_start");
        fs::write(directory.join("report.json"), serde_json::to_vec(&report).unwrap()).unwrap();
        assert!(inspected_report(&directory, &frozen).is_err()); // Provider still kiro.
        report["provider"] = json!("codex");
        fs::write(directory.join("report.json"), serde_json::to_vec(&report).unwrap()).unwrap();
        assert_eq!(inspected_report(&directory, &frozen).unwrap()["startup_status"], "passed");
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn decisions_must_be_bounded_complete_lines() {
        let mut line = String::new();
        assert!(b"RUN 1-2".as_slice().read_line_limited(&mut line).is_err());
        b"RUN 1-2\nignored".as_slice().read_line_limited(&mut line).unwrap();
        assert_eq!(line, "RUN 1-2\n");
    }
    #[cfg(unix)]
    #[test]
    fn rejects_linked_queue_and_files() {
        let root = fixture();
        fs::create_dir(root.join("outside")).unwrap();
        std::os::unix::fs::symlink(root.join("outside"), root.join(".tools")).unwrap();
        assert!(request(&root, "codex-startup").is_err());
        fs::remove_dir_all(root).unwrap();
    }
}
