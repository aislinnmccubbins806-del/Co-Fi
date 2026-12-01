//! Windows command worker and bounded output collection.
//!
//! The service passes a consumed approval, not an unreviewed proposal. The
//! opt-in hub uses this runner through the service. It is not a sandbox.
use std::io::{self, BufRead, BufReader, Read, Write};
use std::collections::HashSet;
use std::fs::{File, OpenOptions};
use std::os::windows::fs::{MetadataExt, OpenOptionsExt};
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{mpsc, Arc, Mutex};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};
use serde::{Deserialize, Serialize};

use crate::permissions::{ApprovedCommand, ApprovedInput};
use crate::windows_job::{WindowsJob, TERMINATED_EXIT_CODE};
use crate::{validate_environment, EnvironmentOverride};

const MAX_SPEC: u64 = 1_048_576;
const MAX_FRAME: u64 = 16_384;
const MAX_INPUT_FRAME: u64 = 65_536;
const MAX_INPUT_RESULTS: usize = 4096;
const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const SHARE_READ_WRITE: u32 = 0x0000_0003;
const FILE_FLAG_OPEN_REPARSE_POINT: u32 = 0x0020_0000;
const FILE_FLAG_BACKUP_SEMANTICS: u32 = 0x0200_0000;
const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x0000_0400;

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(tag = "kind", content = "detail", rename_all = "snake_case")]
pub enum Outcome {
    Exited(i32),
    StartFailed(String),
    Cancelled,
    TimedOut,
    Unknown(String),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CommandResult {
    pub proposal_id: u64,
    pub outcome: Outcome,
    pub stdout: Vec<u8>,
    pub stderr: Vec<u8>,
    /// The combined byte limit was exceeded; retained output is a prefix.
    pub truncated: bool,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct WorkerSpec { argv: Vec<String>, workspace: PathBuf, cwd: PathBuf, env: Vec<EnvironmentOverride>, interactive: bool,
    executable_identity: crate::executable::ExecutableIdentity }

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct InputFrame { id: u64, bytes: Vec<u8> }

#[derive(Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case", deny_unknown_fields)]
enum WorkerFrame {
    Started,
    Output { stream: String, bytes: Vec<u8> },
    Exited { code: Option<i32> },
    StartFailed { message: String },
    StreamFailed,
    /// True means all bytes were accepted by the child stdin pipe; it does
    /// not establish that the child consumed or acted on them.
    InputResult { id: u64, written: bool },
}

pub enum RunEvent<'a> {
    Started,
    Output { stream: &'a str, bytes: &'a [u8], truncated: bool },
    /// A true value confirms pipe acceptance only, not child consumption.
    InputResult { id: u64, written: bool },
}

fn worker_outcome(protocol_error: Option<&str>, exit_code: Option<i32>, success: bool,
                  stop_reason: Option<&str>, terminal: Option<Outcome>) -> Outcome {
    if let Some(error) = protocol_error {
        Outcome::Unknown(error.into())
    } else if exit_code == Some(TERMINATED_EXIT_CODE as i32) {
        // A terminal frame proves the child already reported an outcome. A
        // later request to stop the worker must not replace that observation.
        match stop_reason {
            Some("cancel") => terminal.unwrap_or(Outcome::Cancelled),
            Some("timeout") => terminal.unwrap_or(Outcome::TimedOut),
            _ => Outcome::Unknown("worker terminated without a known reason".into()),
        }
    } else if success {
        terminal.unwrap_or(Outcome::Unknown("worker exited without a command result".into()))
    } else {
        Outcome::Unknown("worker failed before reporting a command result".into())
    }
}

fn send_frame(output: &Arc<Mutex<io::Stdout>>, frame: &WorkerFrame) -> io::Result<()> {
    let mut out = output.lock().map_err(|_| io::Error::other("worker output lock poisoned"))?;
    serde_json::to_writer(&mut *out, frame)?;
    out.write_all(b"\n")?;
    out.flush()
}

fn pump<R: Read>(mut input: R, output: Arc<Mutex<io::Stdout>>, stream: &'static str) -> io::Result<()> {
    let mut bytes = [0_u8; 2048];
    loop {
        let count = input.read(&mut bytes)?;
        if count == 0 { return Ok(()); }
        send_frame(&output, &WorkerFrame::Output { stream: stream.into(), bytes: bytes[..count].to_vec() })?;
    }
}

/// Hold the final approved directory without delete sharing through spawn.
/// Ancestor paths can still change; this is not a filesystem sandbox.
fn open_approved_directory(path: &Path) -> io::Result<File> {
    let file = OpenOptions::new().read(true).share_mode(SHARE_READ_WRITE)
        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT).open(path)?;
    let metadata = file.metadata()?;
    if !metadata.is_dir() || metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0
        || path.canonicalize()?.as_path() != path {
        return Err(io::Error::other("approved directory unavailable or changed"));
    }
    Ok(file)
}

/// Guard the workspace and each approved descendant through process creation.
/// Paths above the workspace and changes after launch are not protected.
fn open_approved_directories(workspace: &Path, cwd: &Path) -> io::Result<Vec<File>> {
    if !workspace.is_absolute() || !cwd.is_absolute() {
        return Err(io::Error::other("approved directory is not absolute"));
    }
    let relative = cwd.strip_prefix(workspace).map_err(|_| io::Error::other("working directory outside workspace"))?;
    let mut current = workspace.to_path_buf();
    let mut guards = vec![open_approved_directory(&current)?];
    for part in relative.components() {
        let std::path::Component::Normal(name) = part else {
            return Err(io::Error::other("invalid approved directory"));
        };
        if guards.len() >= 256 { return Err(io::Error::other("approved directory path is too deep")); }
        current.push(name);
        guards.push(open_approved_directory(&current)?);
    }
    Ok(guards)
}

/// Entry point for the backend's private worker process. The trusted parent
/// starts it waiting on stdin, places it in a job, and only then sends a spec.
pub fn worker_main() -> io::Result<()> {
    let mut input = io::stdin();
    let mut header = [0u8; 4];
    input.read_exact(&mut header)?;
    let size = u32::from_le_bytes(header) as usize;
    if size as u64 > MAX_SPEC { return Err(io::Error::other("worker input too large")); }
    let mut bytes = vec![0u8; size];
    input.read_exact(&mut bytes)?;
    let spec: WorkerSpec = serde_json::from_slice(&bytes)?;
    if spec.argv.is_empty() || spec.argv[0].is_empty() || spec.argv.len() > 128
        || spec.argv.iter().any(|value| value.len() > 32768 || value.contains('\0'))
        || !spec.workspace.is_absolute() || !spec.cwd.is_absolute() || validate_environment(&spec.env).is_err() {
        return Err(io::Error::other("invalid worker command"));
    }
    let output = Arc::new(Mutex::new(io::stdout()));
    let directory_guard = match open_approved_directories(&spec.workspace, &spec.cwd) {
        Ok(guard) => guard,
        Err(_) => {
            send_frame(&output, &WorkerFrame::StartFailed { message: "Approved working directory unavailable or changed".into() })?;
            return Ok(());
        }
    };
    let executable_guard = match crate::executable::guard(&spec.argv[0]) {
        Ok((guard, identity)) if identity == spec.executable_identity => guard,
        _ => {
            send_frame(&output, &WorkerFrame::StartFailed { message: "Approved executable unavailable or changed".into() })?;
            return Ok(());
        }
    };
    let stdin = if spec.interactive { Stdio::piped() } else { Stdio::null() };
    let spawned = Command::new(&spec.argv[0]).args(&spec.argv[1..]).current_dir(&spec.cwd)
        .envs(spec.env.iter().map(|entry| (&entry.name, &entry.value)))
        .stdin(stdin).stdout(Stdio::piped()).stderr(Stdio::piped())
        .creation_flags(CREATE_NO_WINDOW).spawn();
    drop(directory_guard);
    drop(executable_guard);
    let mut child = match spawned {
            Ok(child) => child,
            Err(error) => {
                send_frame(&output, &WorkerFrame::StartFailed { message: error.to_string() })?;
                return Ok(());
            }
        };
    send_frame(&output, &WorkerFrame::Started)?;
    if spec.interactive {
        let mut child_stdin = child.stdin.take().ok_or_else(|| io::Error::other("missing command stdin"))?;
        let write_output = Arc::clone(&output);
        std::thread::spawn(move || {
            loop {
                let mut header = [0u8; 4];
                if input.read_exact(&mut header).is_err() { break; }
                let len = u32::from_le_bytes(header) as usize;
                if len == 0 || len as u64 > MAX_INPUT_FRAME { break; }
                let mut bytes = vec![0u8; len];
                if input.read_exact(&mut bytes).is_err() { break; }
                let frame: InputFrame = match serde_json::from_slice(&bytes) { Ok(frame) => frame, Err(_) => break };
                if frame.bytes.is_empty() || frame.bytes.len() > 8192 { break; }
                let written = child_stdin.write_all(&frame.bytes).and_then(|_| child_stdin.flush()).is_ok();
                if send_frame(&write_output, &WorkerFrame::InputResult { id: frame.id, written }).is_err() || !written { break; }
            }
        });
    }
    let stdout = child.stdout.take().ok_or_else(|| io::Error::other("missing command stdout"))?;
    let stderr = child.stderr.take().ok_or_else(|| io::Error::other("missing command stderr"))?;
    let out = Arc::clone(&output);
    let err = Arc::clone(&output);
    let stdout_thread = std::thread::spawn(move || pump(stdout, out, "stdout"));
    let stderr_thread = std::thread::spawn(move || pump(stderr, err, "stderr"));
    let status = child.wait()?;
    let good_stdout = matches!(stdout_thread.join(), Ok(Ok(())));
    let good_stderr = matches!(stderr_thread.join(), Ok(Ok(())));
    if !good_stdout || !good_stderr { return send_frame(&output, &WorkerFrame::StreamFailed); }
    send_frame(&output, &WorkerFrame::Exited { code: status.code() })
}

fn collect_frame(frame: WorkerFrame, result: &mut CommandResult, limit: usize,
                 terminal: &mut Option<Outcome>, started: &mut bool,
                 input_results: &mut HashSet<u64>,
                 observer: &mut dyn FnMut(RunEvent<'_>)) -> Result<(), &'static str> {
    if terminal.is_some() && !matches!(frame, WorkerFrame::InputResult { .. }) { return Err("worker sent activity after completion"); }
    match frame {
        WorkerFrame::Started => {
            if *started { return Err("worker reported duplicate starts"); }
            *started = true;
            observer(RunEvent::Started);
        }
        WorkerFrame::Output { stream, bytes } => {
            if !*started { return Err("worker sent output before command start"); }
            if bytes.len() > 2048 { return Err("worker output frame is too large"); }
            let retained = result.stdout.len() + result.stderr.len();
            let take = bytes.len().min(limit.saturating_sub(retained));
            match stream.as_str() {
                "stdout" => result.stdout.extend_from_slice(&bytes[..take]),
                "stderr" => result.stderr.extend_from_slice(&bytes[..take]),
                _ => return Err("worker sent an unknown stream"),
            }
            let was_truncated = result.truncated;
            result.truncated |= take < bytes.len();
            if take > 0 || result.truncated != was_truncated {
                observer(RunEvent::Output { stream: &stream, bytes: &bytes[..take], truncated: result.truncated });
            }
        }
        WorkerFrame::Exited { code: Some(code) } if *started => *terminal = Some(Outcome::Exited(code)),
        WorkerFrame::Exited { code: None } if *started => *terminal = Some(Outcome::Unknown("command exit status unavailable".into())),
        WorkerFrame::Exited { .. } => return Err("worker reported exit before command start"),
        WorkerFrame::StartFailed { message } if !*started && message.len() <= 4096 => *terminal = Some(Outcome::StartFailed(message)),
        WorkerFrame::StartFailed { .. } | WorkerFrame::StreamFailed => return Err("worker could not report command output"),
        WorkerFrame::InputResult { id, written } if *started => {
            if input_results.len() >= MAX_INPUT_RESULTS { return Err("command input result limit reached"); }
            if !input_results.insert(id) { return Err("worker repeated an input result"); }
            observer(RunEvent::InputResult { id, written });
            if !written { return Err("command input outcome is unknown"); }
        }
        WorkerFrame::InputResult { .. } => return Err("worker reported input before command start"),
    }
    Ok(())
}

/// Run an already-consumed approval. The caller must supply the path of this
/// trusted backend executable, never a path supplied by an agent. Cancellation
/// and timeouts use the job; no shell is inserted into the argument array.
pub fn run_approved(approved: ApprovedCommand, worker_executable: &Path,
                    cancel: &AtomicBool) -> io::Result<CommandResult> {
    run_approved_with_output(approved, worker_executable, cancel, |_| {})
}

/// As above, with bounded retained output reported to a trusted observer.
pub fn run_approved_with_output<F>(approved: ApprovedCommand, worker_executable: &Path,
                                  cancel: &AtomicBool, mut observer: F) -> io::Result<CommandResult>
where F: FnMut(RunEvent<'_>) {
    run_inner(approved, worker_executable, cancel, None, &mut observer)
}

/// Explicit opt-in for a trusted caller; no provider exposes this.
/// The caller must bound the sender queue and authorize each ApprovedInput.
pub fn run_approved_with_input<F>(approved: ApprovedCommand, worker_executable: &Path,
                                  cancel: &AtomicBool, input: mpsc::Receiver<ApprovedInput>, mut observer: F) -> io::Result<CommandResult>
where F: FnMut(RunEvent<'_>) {
    run_inner(approved, worker_executable, cancel, Some(input), &mut observer)
}

fn run_inner(approved: ApprovedCommand, worker_executable: &Path, cancel: &AtomicBool,
             input_rx: Option<mpsc::Receiver<ApprovedInput>>,
             observer: &mut dyn FnMut(RunEvent<'_>)) -> io::Result<CommandResult> {
    if approved.input_pipe != input_rx.is_some() {
        return Err(io::Error::other("runner input mode does not match command approval"));
    }
    let proposal_id = approved.proposal_id;
    let command = approved.command;
    let mut result = CommandResult { proposal_id, outcome: Outcome::Unknown("worker did not report an outcome".into()),
                                     stdout: Vec::new(), stderr: Vec::new(), truncated: false };
    if cancel.load(Ordering::Acquire) { result.outcome = Outcome::Cancelled; return Ok(result); }
    let spec = WorkerSpec { argv: command.argv().to_vec(), workspace: command.workspace().to_path_buf(), cwd: command.cwd().to_path_buf(), env: command.env().to_vec(),
                            interactive: input_rx.is_some(), executable_identity: command.executable_identity().clone() };
    // Check the actual serialized size before starting the worker. Valid JSON
    // strings may expand substantially due to escaping.
    let encoded_spec = serde_json::to_vec(&spec)?;
    if encoded_spec.len() as u64 > MAX_SPEC { return Err(io::Error::other("worker command specification exceeds limit")); }
    let job = WindowsJob::new()?;
    let mut worker = Command::new(worker_executable).arg("--command-worker")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null())
        .creation_flags(CREATE_NO_WINDOW).spawn()?;
    if let Err(error) = job.assign_waiting_worker(&worker) {
        let _ = worker.kill();
        let _ = worker.wait();
        return Err(error);
    }
    let mut input = worker.stdin.take().ok_or_else(|| io::Error::other("missing worker input"))?;
    let release = (|| -> io::Result<()> {
        input.write_all(&(encoded_spec.len() as u32).to_le_bytes())?;
        input.write_all(&encoded_spec)?;
        input.flush()?;
        Ok(())
    })();
    if let Err(error) = release {
        let _ = job.terminate();
        let _ = worker.wait();
        return Err(error);
    }
    let writer_live = Arc::new(AtomicBool::new(true));
    let (write_errors, writer_errors) = mpsc::channel::<u64>();
    if let Some(input_rx) = input_rx {
        let live = Arc::clone(&writer_live);
        std::thread::spawn(move || {
            while live.load(Ordering::Acquire) {
                let permit = match input_rx.recv_timeout(Duration::from_millis(50)) {
                    Ok(permit) => permit,
                    Err(mpsc::RecvTimeoutError::Timeout) => continue,
                    Err(mpsc::RecvTimeoutError::Disconnected) => break,
                };
                let id = permit.id();
                if permit.run_id() != proposal_id { let _ = write_errors.send(id); break; }
                let bytes = match permit.claim() { Ok(bytes) => bytes, Err(_) => { let _ = write_errors.send(id); break; } };
                let frame = InputFrame { id, bytes };
                let result = serde_json::to_vec(&frame).map_err(io::Error::other).and_then(|encoded| {
                    if encoded.len() as u64 > MAX_INPUT_FRAME { return Err(io::Error::other("input frame too large")); }
                    input.write_all(&(encoded.len() as u32).to_le_bytes())?;
                    input.write_all(&encoded)?;
                    input.flush()
                });
                if result.is_err() { let _ = write_errors.send(id); break; }
            }
        });
    } else {
        drop(input);
    }
    let stdout = worker.stdout.take().ok_or_else(|| io::Error::other("missing worker output"))?;
    let (sender, receiver) = mpsc::sync_channel::<Result<WorkerFrame, &'static str>>(64);
    std::thread::spawn(move || {
        let mut reader = BufReader::new(stdout);
        loop {
            let mut line = Vec::new();
            let read = reader.by_ref().take(MAX_FRAME + 1).read_until(b'\n', &mut line);
            let item = match read {
                Ok(0) => break,
                Ok(n) if n as u64 <= MAX_FRAME && line.last() == Some(&b'\n') =>
                    serde_json::from_slice(&line).map_err(|_| "invalid worker output"),
                _ => Err("invalid or oversized worker output"),
            };
            let failed = item.is_err();
            if sender.send(item).is_err() || failed { break; }
        }
    });
    let started = Instant::now();
    let mut terminal = None;
    let mut command_started = false;
    let mut stop_reason = None;
    let mut protocol_error = None;
    let mut input_results = HashSet::new();
    let exit_status = loop {
        match receiver.recv_timeout(Duration::from_millis(20)) {
            Ok(Ok(frame)) => if let Err(error) = collect_frame(frame, &mut result, command.output_limit_bytes(), &mut terminal, &mut command_started, &mut input_results, observer) {
                protocol_error = Some(error);
            },
            Ok(Err(error)) => protocol_error = Some(error),
            Err(mpsc::RecvTimeoutError::Timeout) => {},
            Err(mpsc::RecvTimeoutError::Disconnected) => {
                if terminal.is_none() { protocol_error = Some("worker output closed without a result"); }
            },
        }
        if let Ok(id) = writer_errors.try_recv() {
            if input_results.len() < MAX_INPUT_RESULTS && input_results.insert(id) {
                observer(RunEvent::InputResult { id, written: false });
            }
            protocol_error = Some("command input outcome is unknown");
        }
        if let Some(status) = worker.try_wait()? { break status; }
        if protocol_error.is_some() || cancel.load(Ordering::Acquire)
            || started.elapsed() >= Duration::from_millis(command.timeout_ms()) {
            stop_reason = Some(if protocol_error.is_some() { "protocol" }
                               else if cancel.load(Ordering::Acquire) { "cancel" } else { "timeout" });
            job.terminate()?;
            break worker.wait()?;
        }
    };
    // Frames can arrive just after the worker exits. Drain the bounded channel
    // briefly; no output is accepted after its terminal result.
    while let Ok(frame) = receiver.recv_timeout(Duration::from_millis(100)) {
        match frame {
            Ok(frame) => if let Err(error) = collect_frame(frame, &mut result, command.output_limit_bytes(), &mut terminal, &mut command_started, &mut input_results, observer) {
                protocol_error = Some(error);
            },
            Err(error) => protocol_error = Some(error),
        }
    }
    drop(receiver);
    writer_live.store(false, Ordering::Release);
    result.outcome = worker_outcome(protocol_error, exit_status.code(), exit_status.success(), stop_reason, terminal);
    Ok(result)
}

#[cfg(test)]
mod outcome_tests {
    use super::*;

    #[test]
    fn approved_directory_handle_blocks_rename_until_released() {
        let unique = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let base = std::env::temp_dir().join(format!("cofai-cwd-{}-{unique}", std::process::id()));
        let directory = base.join("work");
        let moved = base.join("moved");
        std::fs::create_dir_all(&directory).unwrap();
        let canonical = directory.canonicalize().unwrap();
        let guard = open_approved_directory(&canonical).unwrap();
        assert!(std::fs::rename(&directory, &moved).is_err());
        drop(guard);
        std::fs::rename(&directory, &moved).unwrap();
        std::fs::remove_dir(&moved).unwrap();
        std::fs::remove_dir(&base).unwrap();
    }

    #[test]
    fn approved_path_guards_workspace_and_intermediate_directories() {
        let unique = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let base = std::env::temp_dir().join(format!("cofai-cwd-chain-{}-{unique}", std::process::id()));
        let workspace = base.join("workspace");
        let middle = workspace.join("middle");
        let leaf = middle.join("leaf");
        std::fs::create_dir_all(&leaf).unwrap();
        let guards = open_approved_directories(&workspace.canonicalize().unwrap(), &leaf.canonicalize().unwrap()).unwrap();
        assert_eq!(guards.len(), 3);
        assert!(std::fs::rename(&middle, workspace.join("other")).is_err());
        assert!(std::fs::rename(&workspace, base.join("other-workspace")).is_err());
        drop(guards);
        std::fs::rename(&middle, workspace.join("other")).unwrap();
        std::fs::remove_dir(workspace.join("other").join("leaf")).unwrap();
        std::fs::remove_dir(workspace.join("other")).unwrap();
        std::fs::remove_dir(&workspace).unwrap();
        std::fs::remove_dir(&base).unwrap();
    }

    #[test]
    fn observed_exit_wins_over_late_stop_but_invalid_protocol_stays_unknown() {
        for reason in ["cancel", "timeout"] {
            assert_eq!(worker_outcome(None, Some(TERMINATED_EXIT_CODE as i32), false, Some(reason),
                Some(Outcome::Exited(7))), Outcome::Exited(7));
            assert!(matches!(worker_outcome(Some("bad frame"), Some(TERMINATED_EXIT_CODE as i32), false,
                Some(reason), Some(Outcome::Exited(7))), Outcome::Unknown(_)));
        }
        assert_eq!(worker_outcome(None, Some(TERMINATED_EXIT_CODE as i32), false, Some("cancel"), None), Outcome::Cancelled);
        assert_eq!(worker_outcome(None, Some(TERMINATED_EXIT_CODE as i32), false, Some("timeout"), None), Outcome::TimedOut);
        assert!(matches!(worker_outcome(None, Some(TERMINATED_EXIT_CODE as i32), false, None,
            Some(Outcome::Exited(7))), Outcome::Unknown(_)));
    }
}
