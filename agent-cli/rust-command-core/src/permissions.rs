//! Per-agent command permission decisions. Nothing here starts a process.
use std::collections::{HashMap, HashSet, VecDeque};
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use serde::Serialize;

use crate::{CommandProposal, ValidatedCommand};

const MAX_PENDING: usize = 64;
const MAX_AUDIT: usize = 200;
static NEXT_PROPOSAL_ID: AtomicU64 = AtomicU64::new(1);
static NEXT_INPUT_ID: AtomicU64 = AtomicU64::new(1);
const MAX_INPUT_BYTES: usize = 8192;
const MAX_PENDING_INPUT_BYTES: usize = 65_536;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum Mode { Ask, Automatic, UserOnly }

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum Origin { Agent, User }

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum Status { Pending, Approved, Denied }

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Completion { Exited(i32), StartFailed, Cancelled, TimedOut, Unknown }

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
/// PipeWritten confirms only that the OS pipe accepted all bytes, not that
/// the child read, understood, or acted on them.
pub enum InputCompletion { PipeWritten, Unknown }

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct Proposal { pub id: u64, pub status: Status }

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct AuditEvent {
    pub sequence: u64,
    pub action: &'static str,
    pub proposal_id: Option<u64>,
    /// Command receiving this input, when proposal_id identifies an input.
    pub command_id: Option<u64>,
    pub mode: Mode,
    pub origin: Option<Origin>,
    pub exit_code: Option<i32>,
}

struct Entry { command: ValidatedCommand, status: Status, origin: Origin, input_pipe: bool }
struct InputEntry { run_id: u64, bytes: Vec<u8>, status: Status }

/// Sensitive bytes returned only to the trusted review path. The UI must
/// escape terminal control characters before displaying them and must not
/// put them in ordinary activity or audit records.
pub struct InputReview { run_id: u64, bytes: Vec<u8> }
impl InputReview {
    pub fn run_id(&self) -> u64 { self.run_id }
    pub fn bytes(&self) -> &[u8] { &self.bytes }

    /// Byte-accurate, single-line terminal-safe representation for review.
    /// Non-ASCII bytes are escaped too, avoiding terminal controls and
    /// bidirectional or invisible characters regardless of encoding.
    pub fn escaped(&self) -> String {
        use std::fmt::Write;
        let mut text = String::with_capacity(self.bytes.len());
        for &byte in &self.bytes {
            match byte {
                b'\\' => text.push_str("\\\\"),
                b'\n' => text.push_str("\\n"),
                b'\r' => text.push_str("\\r"),
                b'\t' => text.push_str("\\t"),
                0x20..=0x7e => text.push(char::from(byte)),
                _ => { let _ = write!(text, "\\x{byte:02X}"); }
            }
        }
        text
    }
}
impl std::fmt::Debug for InputReview {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("InputReview").field("run_id", &self.run_id)
            .field("bytes", &"[redacted]").finish()
    }
}

/// One-use input authority. It is not Clone or Debug and never logs the bytes.
pub struct ApprovedInput { id: u64, run_id: u64, bytes: Vec<u8>, generation: u64, gate: Arc<Mutex<State>> }
impl ApprovedInput {
    pub fn id(&self) -> u64 { self.id }
    pub fn run_id(&self) -> u64 { self.run_id }
    /// Claim delivery atomically against revocation. Once claimed, an in-flight
    /// OS write cannot be retracted and cancellation must terminate the job.
    pub fn claim(self) -> Result<Vec<u8>, &'static str> {
        let mut state = self.gate.lock().map_err(|_| "permission state unavailable")?;
        if state.closed || state.generation != self.generation || !state.input_enabled.contains(&self.run_id)
            || state.input_writing.get(&self.id) != Some(&(self.run_id, false)) {
            return Err("input authorization was revoked");
        }
        state.input_writing.insert(self.id, (self.run_id, true));
        drop(state);
        Ok(self.bytes)
    }
}

/// One-use authority produced by consuming an approved proposal.
/// This is an application permission decision, not an OS security boundary.
pub struct ApprovedCommand {
    pub(crate) command: ValidatedCommand,
    pub(crate) proposal_id: u64,
    pub(crate) input_pipe: bool,
}

impl ApprovedCommand {
    pub fn proposal_id(&self) -> u64 { self.proposal_id }
}

struct State {
    mode: Mode,
    generation: u64,
    closed: bool,
    pending: HashMap<u64, Entry>,
    running: HashMap<u64, (Origin, bool, bool)>,
    input_enabled: HashSet<u64>,
    input_pending: HashMap<u64, InputEntry>,
    // (run ID, delivery claimed). Claimed OS writes are irreversible.
    input_writing: HashMap<u64, (u64, bool)>,
    audit: VecDeque<AuditEvent>,
    sequence: u64,
}

impl State {
    fn record(&mut self, action: &'static str, id: Option<u64>, origin: Option<Origin>) {
        self.sequence = self.sequence.saturating_add(1);
        if self.audit.len() == MAX_AUDIT { self.audit.pop_front(); }
        self.audit.push_back(AuditEvent { sequence: self.sequence, action, proposal_id: id, command_id: None,
                                          mode: self.mode, origin, exit_code: None });
    }

    fn record_input(&mut self, action: &'static str, id: u64, run_id: u64) {
        self.record(action, Some(id), Some(Origin::Agent));
        if let Some(last) = self.audit.back_mut() { last.command_id = Some(run_id); }
    }

    fn invalidate(&mut self, action: &'static str) {
        let pending: Vec<_> = self.pending.drain().map(|(id, entry)| (id, entry.origin)).collect();
        for (id, origin) in pending { self.record(action, Some(id), Some(origin)); }
        let inputs: Vec<_> = self.input_pending.drain().map(|(id, entry)| (id, entry.run_id)).collect();
        for (id, run_id) in inputs { self.record_input("input_invalidated", id, run_id); }
    }

    fn disable_input(&mut self, run_id: u64) {
        self.input_enabled.remove(&run_id);
        let ids: Vec<_> = self.input_pending.iter().filter_map(|(id, entry)| (entry.run_id == run_id).then_some(*id)).collect();
        for id in ids {
            self.input_pending.remove(&id);
            self.record_input("input_invalidated", id, run_id);
        }
    }
}

/// One gate belongs to one agent session. The trusted caller determines origin.
/// A validated or approved proposal is not a process sandbox or authorization
/// to bypass provider, operating-system, or host restrictions.
pub struct CommandGate { state: Arc<Mutex<State>> }

impl Default for CommandGate {
    fn default() -> Self {
        Self { state: Arc::new(Mutex::new(State { mode: Mode::Ask, generation: 0, closed: false,
              pending: HashMap::new(), running: HashMap::new(), input_enabled: HashSet::new(),
              input_pending: HashMap::new(), input_writing: HashMap::new(), audit: VecDeque::new(), sequence: 0 })) }
    }
}

impl CommandGate {
    pub fn mode(&self) -> Result<Mode, &'static str> {
        Ok(self.state.lock().map_err(|_| "permission state unavailable")?.mode)
    }

    /// Called only in response to an explicit user policy choice.
    pub fn set_mode(&self, mode: Mode) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        if state.closed { return Err("command permissions are closed"); }
        if state.mode != mode {
            if state.input_writing.values().any(|(_, claimed)| *claimed) {
                return Err("wait for active input delivery before changing permissions");
            }
            let next_generation = state.generation.checked_add(1).ok_or("policy generation exhausted")?;
            state.invalidate("invalidated_by_policy_change");
            state.mode = mode;
            state.generation = next_generation;
            state.record("mode_changed", None, None);
        }
        Ok(())
    }

    /// Change policy only when no unconsumed proposals can be invalidated.
    /// The hub uses this to preserve reviewable provider requests.
    pub fn set_mode_when_idle(&self, mode: Mode) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        if state.closed { return Err("command permissions are closed"); }
        if state.mode != mode {
            if !state.pending.is_empty() { return Err("resolve pending command requests before changing permissions"); }
            if !state.input_pending.is_empty() || !state.input_writing.is_empty() { return Err("resolve pending input requests before changing permissions"); }
            state.generation = state.generation.checked_add(1).ok_or("policy generation exhausted")?;
            state.mode = mode;
            state.record("mode_changed", None, None);
        }
        Ok(())
    }

    pub fn propose_agent(&self, proposal: CommandProposal, workspace: &Path) -> Result<Proposal, &'static str> {
        self.propose(proposal, workspace, Origin::Agent, false)
    }

    /// Separate reviewed command request for a writable stdin pipe.
    pub fn propose_agent_with_input(&self, proposal: CommandProposal, workspace: &Path) -> Result<Proposal, &'static str> {
        self.propose(proposal, workspace, Origin::Agent, true)
    }

    /// Reserved for a command directly submitted by the user through the hub.
    pub fn propose_user(&self, proposal: CommandProposal, workspace: &Path) -> Result<Proposal, &'static str> {
        self.propose(proposal, workspace, Origin::User, false)
    }

    fn propose(&self, proposal: CommandProposal, workspace: &Path, origin: Origin, input_pipe: bool) -> Result<Proposal, &'static str> {
        self.propose_validating(origin, input_pipe, || proposal.validate(workspace))
    }

    fn propose_validating<F>(&self, origin: Origin, input_pipe: bool, validate: F) -> Result<Proposal, &'static str>
    where F: FnOnce() -> Result<ValidatedCommand, &'static str> {
        let generation = {
            let state = self.state.lock().map_err(|_| "permission state unavailable")?;
            if state.closed { return Err("command permissions are closed"); }
            state.generation
        };
        let command = validate()?;
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        if state.closed || state.generation != generation {
            return Err("command policy changed while validating; submit a new proposal");
        }
        let id = NEXT_PROPOSAL_ID.fetch_update(Ordering::Relaxed, Ordering::Relaxed, |n| n.checked_add(1))
            .map_err(|_| "proposal identifiers exhausted")?;
        if origin == Origin::Agent && state.mode == Mode::UserOnly {
            state.record("requested", Some(id), Some(origin));
            state.record("denied_by_policy", Some(id), Some(origin));
            return Ok(Proposal { id, status: Status::Denied });
        }
        if state.pending.len() >= MAX_PENDING { return Err("too many pending command proposals"); }
        let status = if origin == Origin::Agent && state.mode == Mode::Ask { Status::Pending } else { Status::Approved };
        state.pending.insert(id, Entry { command, status, origin, input_pipe });
        state.record("requested", Some(id), Some(origin));
        if status == Status::Approved {
            state.record(if origin == Origin::Agent { "approved_by_policy" } else { "approved_by_user_submission" },
                         Some(id), Some(origin));
        }
        Ok(Proposal { id, status })
    }

    pub fn inspect(&self, id: u64) -> Result<(ValidatedCommand, Status), &'static str> {
        let (command, status, _) = self.inspect_details(id)?;
        Ok((command, status))
    }

    pub fn inspect_details(&self, id: u64) -> Result<(ValidatedCommand, Status, bool), &'static str> {
        let state = self.state.lock().map_err(|_| "permission state unavailable")?;
        let entry = state.pending.get(&id).ok_or("unknown or unavailable command proposal")?;
        Ok((entry.command.clone(), entry.status, entry.input_pipe))
    }

    pub fn decide(&self, id: u64, allow: bool) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        let entry = state.pending.get_mut(&id).ok_or("unknown or unavailable command proposal")?;
        if entry.status != Status::Pending { return Err("command proposal is not pending"); }
        let origin = entry.origin;
        if allow { entry.status = Status::Approved; } else { state.pending.remove(&id); }
        state.record(if allow { "approved" } else { "denied" }, Some(id), Some(origin));
        Ok(())
    }

    /// Withdraw one unconsumed proposal without affecting other requests.
    /// This races atomically with consume; an already-running command must be
    /// cancelled through the runner instead.
    pub fn withdraw(&self, id: u64) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        let entry = state.pending.remove(&id).ok_or("unknown or already consumed command proposal")?;
        state.record("withdrawn", Some(id), Some(entry.origin));
        Ok(())
    }

    /// Atomically consume one approval. This does not launch the command.
    pub fn consume(&self, id: u64) -> Result<ApprovedCommand, &'static str> {
        self.consume_for_input(id, false)
    }

    pub fn consume_for_input(&self, id: u64, input_pipe: bool) -> Result<ApprovedCommand, &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        if state.pending.get(&id).map(|e| e.status) != Some(Status::Approved) {
            return Err("command proposal is not approved or is unavailable");
        }
        if state.running.len() >= MAX_PENDING { return Err("too many active commands"); }
        if state.pending.get(&id).map(|entry| entry.input_pipe) != Some(input_pipe) {
            return Err("command input mode does not match approval");
        }
        let entry = state.pending.remove(&id).ok_or("command proposal is unavailable")?;
        state.running.insert(id, (entry.origin, false, input_pipe));
        state.record("approval_consumed", Some(id), Some(entry.origin));
        Ok(ApprovedCommand { command: entry.command, proposal_id: id, input_pipe })
    }

    /// Record a worker-confirmed child start, not just a request to launch.
    pub fn started(&self, id: u64) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        let entry = state.running.get_mut(&id).ok_or("unknown command")?;
        if entry.1 { return Err("command start already recorded"); }
        entry.1 = true;
        let origin = entry.0;
        state.record("started", Some(id), Some(origin));
        Ok(())
    }

    /// Trusted integration calls this only after explicit user opt-in for a
    /// confirmed running process. This grants no permission for input writes.
    pub fn enable_input(&self, run_id: u64) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        if state.closed || state.running.get(&run_id).map(|entry| (entry.1, entry.2)) != Some((true, true)) {
            return Err("command is not running");
        }
        if !state.input_enabled.insert(run_id) { return Err("command input is already enabled"); }
        state.record("input_enabled", Some(run_id), None);
        Ok(())
    }

    /// Called before requesting command cancellation; in-flight writes cannot
    /// be retracted and the runner must stop the process to unblock them.
    pub fn disable_input(&self, run_id: u64) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        if !state.running.contains_key(&run_id) { return Err("unknown command"); }
        state.disable_input(run_id);
        Ok(())
    }

    pub fn propose_agent_input(&self, run_id: u64, bytes: Vec<u8>) -> Result<Proposal, &'static str> {
        if bytes.is_empty() || bytes.len() > MAX_INPUT_BYTES { return Err("invalid input size"); }
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        if state.closed || !state.input_enabled.contains(&run_id) || state.running.get(&run_id).map(|entry| entry.1) != Some(true) {
            return Err("command input is unavailable");
        }
        let id = NEXT_INPUT_ID.fetch_update(Ordering::Relaxed, Ordering::Relaxed, |n| n.checked_add(1))
            .map_err(|_| "input identifiers exhausted")?;
        if state.mode == Mode::UserOnly {
            state.record_input("input_requested", id, run_id);
            state.record_input("input_denied_by_policy", id, run_id);
            return Ok(Proposal { id, status: Status::Denied });
        }
        let total: usize = state.input_pending.values().map(|entry| entry.bytes.len()).sum();
        if state.input_pending.len() >= MAX_PENDING || total.saturating_add(bytes.len()) > MAX_PENDING_INPUT_BYTES {
            return Err("too many pending input requests");
        }
        let status = if state.mode == Mode::Ask { Status::Pending } else { Status::Approved };
        state.input_pending.insert(id, InputEntry { run_id, bytes, status });
        state.record_input("input_requested", id, run_id);
        if status == Status::Approved { state.record_input("input_approved_by_policy", id, run_id); }
        Ok(Proposal { id, status })
    }

    /// Return only metadata, never the input contents.
    pub fn inspect_input(&self, id: u64) -> Result<(u64, usize, Status), &'static str> {
        let state = self.state.lock().map_err(|_| "permission state unavailable")?;
        let entry = state.input_pending.get(&id).ok_or("unknown input request")?;
        Ok((entry.run_id, entry.bytes.len(), entry.status))
    }

    /// Retrieve the exact pending bytes for an explicit user review. This is
    /// not approval: the caller must still decide the same single-use ID.
    /// Never expose this operation directly to an agent or record its result.
    pub fn review_input(&self, id: u64) -> Result<InputReview, &'static str> {
        let state = self.state.lock().map_err(|_| "permission state unavailable")?;
        let entry = state.input_pending.get(&id).ok_or("unknown input request")?;
        if entry.status != Status::Pending { return Err("input request is not pending review"); }
        Ok(InputReview { run_id: entry.run_id, bytes: entry.bytes.clone() })
    }

    pub fn decide_input(&self, id: u64, allow: bool) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        let entry = state.input_pending.get_mut(&id).ok_or("unknown input request")?;
        if entry.status != Status::Pending { return Err("input request is not pending"); }
        let run_id = entry.run_id;
        if allow { entry.status = Status::Approved; } else { state.input_pending.remove(&id); }
        state.record_input(if allow { "input_approved" } else { "input_denied" }, id, run_id);
        Ok(())
    }

    pub fn withdraw_input(&self, id: u64) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        let entry = state.input_pending.remove(&id).ok_or("unknown or already consumed input")?;
        state.record_input("input_withdrawn", id, entry.run_id);
        Ok(())
    }

    /// The caller must retain the returned authority until a writer reports
    /// an actual outcome. A successful consume does not mean bytes were sent.
    pub fn consume_input(&self, id: u64) -> Result<ApprovedInput, &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        let entry = state.input_pending.get(&id).ok_or("unknown input request")?;
        if entry.status != Status::Approved || !state.input_enabled.contains(&entry.run_id) {
            return Err("input is not approved or is unavailable");
        }
        if state.input_writing.values().any(|(run, _)| *run == entry.run_id) { return Err("command input is busy"); }
        let entry = state.input_pending.remove(&id).ok_or("unknown input request")?;
        state.input_writing.insert(id, (entry.run_id, false));
        state.record_input("input_consumed", id, entry.run_id);
        Ok(ApprovedInput { id, run_id: entry.run_id, bytes: entry.bytes,
                           generation: state.generation, gate: Arc::clone(&self.state) })
    }

    pub fn finish_input(&self, id: u64, result: InputCompletion) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        let &(run_id, claimed) = state.input_writing.get(&id).ok_or("unknown or finished input")?;
        if result == InputCompletion::PipeWritten && !claimed { return Err("input was not sent"); }
        state.input_writing.remove(&id).ok_or("unknown or finished input")?;
        state.record_input(match result { InputCompletion::PipeWritten => "input_pipe_written", InputCompletion::Unknown => "input_outcome_unknown" }, id, run_id);
        Ok(())
    }

    /// Record only a runner-observed outcome; cancellation requests alone are
    /// not completion. This is called by trusted backend lifecycle code.
    pub fn finish(&self, id: u64, outcome: Completion) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        let &(origin, started, _) = state.running.get(&id).ok_or("unknown or already finished command")?;
        if matches!(outcome, Completion::Exited(_)) && !started {
            return Err("cannot record exit before command start");
        }
        state.disable_input(id);
        let inputs: Vec<_> = state.input_writing.iter().filter_map(|(input_id, (run_id, _))| (*run_id == id).then_some(*input_id)).collect();
        for input_id in inputs {
            state.input_writing.remove(&input_id);
            state.record_input("input_outcome_unknown", input_id, id);
        }
        state.running.remove(&id);
        let (action, exit_code) = match outcome {
            Completion::Exited(code) => ("exited", Some(code)),
            Completion::StartFailed => ("start_failed", None),
            Completion::Cancelled => ("cancelled", None),
            Completion::TimedOut => ("timed_out", None),
            Completion::Unknown => ("outcome_unknown", None),
        };
        state.record(action, Some(id), Some(origin));
        if let Some(last) = state.audit.back_mut() { last.exit_code = exit_code; }
        Ok(())
    }

    pub fn audit(&self) -> Result<Vec<AuditEvent>, &'static str> {
        Ok(self.state.lock().map_err(|_| "permission state unavailable")?.audit.iter().cloned().collect())
    }

    pub fn close(&self) -> Result<(), &'static str> {
        let mut state = self.state.lock().map_err(|_| "permission state unavailable")?;
        if !state.closed {
            state.invalidate("invalidated_by_close");
            state.input_enabled.clear();
            let writing: Vec<_> = state.input_writing.drain().map(|(id, (run_id, _))| (id, run_id)).collect();
            for (id, run_id) in writing { state.record_input("input_outcome_unknown", id, run_id); }
            state.closed = true;
            state.generation = state.generation.saturating_add(1);
            state.record("closed", None, None);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{mpsc, Arc};

    fn proposal() -> CommandProposal {
        CommandProposal { version: 1, argv: vec!["python".into(), "private argument".into()],
                          cwd: ".".into(), timeout_ms: 10000, output_limit_bytes: 4096, env: None }
    }

    #[test]
    fn approval_is_scoped_single_use_and_does_not_log_arguments() {
        let root = std::env::current_dir().unwrap();
        let gate = Arc::new(CommandGate::default());
        let other = CommandGate::default();
        let pending = gate.propose_agent(proposal(), &root).unwrap();
        assert_eq!(pending.status, Status::Pending);
        assert!(other.decide(pending.id, true).is_err());
        assert!(gate.consume(pending.id).is_err());
        gate.decide(pending.id, true).unwrap();
        let a = Arc::clone(&gate);
        let b = Arc::clone(&gate);
        let first = std::thread::spawn(move || a.consume(pending.id).is_ok());
        let second = std::thread::spawn(move || b.consume(pending.id).is_ok());
        assert_ne!(first.join().unwrap(), second.join().unwrap());
        assert!(gate.finish(pending.id, Completion::Exited(7)).is_err());
        gate.started(pending.id).unwrap();
        gate.finish(pending.id, Completion::Exited(7)).unwrap();
        assert!(gate.finish(pending.id, Completion::Exited(7)).is_err());
        assert_eq!(gate.audit().unwrap().last().unwrap().exit_code, Some(7));
        assert!(!format!("{:?}", gate.audit().unwrap()).contains("private argument"));
    }

    #[test]
    fn modes_and_policy_changes_fail_closed() {
        let root = std::env::current_dir().unwrap();
        let gate = CommandGate::default();
        let pending = gate.propose_agent(proposal(), &root).unwrap();
        gate.decide(pending.id, true).unwrap();
        gate.set_mode(Mode::Automatic).unwrap();
        assert!(gate.consume(pending.id).is_err());
        let auto = gate.propose_agent(proposal(), &root).unwrap();
        assert_eq!(auto.status, Status::Approved);
        gate.consume(auto.id).unwrap();
        gate.set_mode(Mode::UserOnly).unwrap();
        let denied = gate.propose_agent(proposal(), &root).unwrap();
        assert_eq!(denied.status, Status::Denied);
        assert!(gate.inspect(denied.id).is_err());
        let user = gate.propose_user(proposal(), &root).unwrap();
        assert_eq!(user.status, Status::Approved);
        gate.close().unwrap();
        assert!(gate.consume(user.id).is_err());
        assert!(gate.propose_agent(proposal(), &root).is_err());
        let actions: Vec<_> = gate.audit().unwrap().into_iter().map(|e| e.action).collect();
        assert!(actions.contains(&"invalidated_by_policy_change"));
        assert!(actions.contains(&"invalidated_by_close"));
    }

    #[test]
    fn idle_policy_change_preserves_pending_decisions() {
        let root = std::env::current_dir().unwrap();
        let gate = CommandGate::default();
        let proposal = gate.propose_agent(proposal(), &root).unwrap();
        assert!(gate.set_mode_when_idle(Mode::Automatic).is_err());
        assert_eq!(gate.mode().unwrap(), Mode::Ask);
        assert_eq!(gate.inspect(proposal.id).unwrap().1, Status::Pending);
        gate.decide(proposal.id, false).unwrap();
        gate.set_mode_when_idle(Mode::Automatic).unwrap();
        assert_eq!(gate.mode().unwrap(), Mode::Automatic);
    }

    #[test]
    fn withdrawal_is_scoped_and_races_atomically_with_consumption() {
        let root = std::env::current_dir().unwrap();
        let gate = Arc::new(CommandGate::default());
        gate.set_mode(Mode::Automatic).unwrap();
        let first = gate.propose_agent(proposal(), &root).unwrap();
        let second = gate.propose_agent(proposal(), &root).unwrap();
        let other = CommandGate::default();
        assert!(other.withdraw(first.id).is_err());
        gate.withdraw(first.id).unwrap();
        assert!(gate.consume(first.id).is_err());
        assert!(gate.inspect(second.id).is_ok());
        let a = Arc::clone(&gate);
        let b = Arc::clone(&gate);
        let withdrawal = std::thread::spawn(move || a.withdraw(second.id).is_ok());
        let consumption = std::thread::spawn(move || b.consume(second.id).is_ok());
        assert_ne!(withdrawal.join().unwrap(), consumption.join().unwrap());
        assert!(gate.withdraw(second.id).is_err());
        assert!(gate.audit().unwrap().iter().any(|event| event.action == "withdrawn" && event.proposal_id == Some(first.id)));
    }

    #[test]
    fn bounded_proposals_and_audit_reject_overflow() {
        let root = std::env::current_dir().unwrap();
        let gate = CommandGate::default();
        let mut proposals = Vec::new();
        for _ in 0..MAX_PENDING {
            proposals.push(gate.propose_agent(proposal(), &root).unwrap());
        }
        assert!(gate.propose_agent(proposal(), &root).is_err());
        gate.set_mode(Mode::UserOnly).unwrap();
        assert!(gate.decide(proposals[0].id, true).is_err());
        for _ in 0..MAX_AUDIT {
            assert_eq!(gate.propose_agent(proposal(), &root).unwrap().status, Status::Denied);
        }
        let audit = gate.audit().unwrap();
        assert_eq!(audit.len(), MAX_AUDIT);
        assert!(audit.windows(2).all(|pair| pair[0].sequence < pair[1].sequence));
    }

    #[test]
    fn policy_change_during_validation_does_not_approve_old_request() {
        let gate = Arc::new(CommandGate::default());
        let worker_gate = Arc::clone(&gate);
        let root = std::env::current_dir().unwrap();
        let (entered_tx, entered_rx) = mpsc::channel();
        let (release_tx, release_rx) = mpsc::channel();
        let worker = std::thread::spawn(move || worker_gate.propose_validating(Origin::Agent, false, || {
            entered_tx.send(()).unwrap();
            release_rx.recv().unwrap();
            proposal().validate(&root)
        }));
        entered_rx.recv().unwrap();
        gate.set_mode(Mode::Automatic).unwrap();
        release_tx.send(()).unwrap();
        assert!(worker.join().unwrap().is_err());
        assert_eq!(gate.audit().unwrap().iter().filter(|event| event.action == "requested").count(), 0);
    }

    fn started_command(gate: &CommandGate, root: &Path) -> u64 {
        let request = gate.propose_agent_with_input(proposal(), root).unwrap();
        gate.decide(request.id, true).unwrap();
        gate.consume_for_input(request.id, true).unwrap();
        gate.started(request.id).unwrap();
        request.id
    }

    #[test]
    fn command_approval_binds_input_pipe_mode() {
        let root = std::env::current_dir().unwrap();
        let gate = CommandGate::default();
        let plain = gate.propose_agent(proposal(), &root).unwrap();
        gate.decide(plain.id, true).unwrap();
        assert!(!gate.inspect_details(plain.id).unwrap().2);
        assert!(gate.consume_for_input(plain.id, true).is_err());
        gate.consume(plain.id).unwrap();
        gate.started(plain.id).unwrap();
        assert!(gate.enable_input(plain.id).is_err());
        let piped = gate.propose_agent_with_input(proposal(), &root).unwrap();
        gate.decide(piped.id, true).unwrap();
        assert!(gate.inspect_details(piped.id).unwrap().2);
        assert!(gate.consume(piped.id).is_err());
        gate.consume_for_input(piped.id, true).unwrap();
        gate.started(piped.id).unwrap();
        gate.enable_input(piped.id).unwrap();
    }

    #[test]
    fn agent_input_is_explicitly_enabled_scoped_and_single_use() {
        let root = std::env::current_dir().unwrap();
        let gate = CommandGate::default();
        let other = CommandGate::default();
        let run = started_command(&gate, &root);
        let _other_run = started_command(&other, &root);
        assert!(gate.propose_agent_input(run, b"before opt-in".to_vec()).is_err());
        gate.enable_input(run).unwrap();
        assert!(other.enable_input(run).is_err());
        let request = gate.propose_agent_input(run, b"secret-input-value".to_vec()).unwrap();
        assert_eq!(request.status, Status::Pending);
        assert_eq!(gate.inspect_input(request.id).unwrap(), (run, 18, Status::Pending));
        assert!(other.inspect_input(request.id).is_err());
        assert!(other.review_input(request.id).is_err());
        let review = gate.review_input(request.id).unwrap();
        assert_eq!(review.run_id(), run);
        assert_eq!(review.bytes(), b"secret-input-value");
        assert!(!format!("{review:?}").contains("secret-input-value"));
        assert!(gate.consume_input(request.id).is_err());
        gate.decide_input(request.id, true).unwrap();
        assert!(gate.review_input(request.id).is_err());
        let permit = gate.consume_input(request.id).unwrap();
        assert!(gate.finish_input(request.id, InputCompletion::PipeWritten).is_err());
        assert_eq!(permit.run_id(), run);
        assert_eq!(permit.id(), request.id);
        assert_eq!(permit.claim().unwrap(), b"secret-input-value");
        assert!(gate.consume_input(request.id).is_err());
        assert!(gate.set_mode(Mode::UserOnly).is_err());
        assert_eq!(gate.mode().unwrap(), Mode::Ask);
        assert!(gate.set_mode_when_idle(Mode::Automatic).is_err());
        gate.finish_input(request.id, InputCompletion::PipeWritten).unwrap();
        assert!(gate.finish_input(request.id, InputCompletion::PipeWritten).is_err());
        let audit = gate.audit().unwrap();
        assert!(audit.iter().any(|event| event.action == "input_enabled"
            && event.proposal_id == Some(run) && event.command_id.is_none()));
        // Command and input IDs come from separate namespaces and may be equal.
        // Input events carry the owning command ID; input_enabled is a command event.
        let events: Vec<_> = audit.into_iter().filter(|event| event.proposal_id == Some(request.id)
            && event.command_id == Some(run) && event.action.starts_with("input_")).collect();
        assert_eq!(events.iter().map(|event| event.action).collect::<Vec<_>>(),
            vec!["input_requested", "input_approved", "input_consumed", "input_pipe_written"]);
        assert!(events.iter().all(|event| event.command_id == Some(run)));
        assert!(!format!("{:?}", gate.audit().unwrap()).contains("secret-input-value"));
    }

    #[test]
    fn input_review_escapes_terminal_controls_and_preserves_bytes() {
        let review = InputReview { run_id: 7, bytes: b"say\\\n\t\x1b[2J\x00\xc3\xa9".to_vec() };
        assert_eq!(review.escaped(), "say\\\\\\n\\t\\x1B[2J\\x00\\xC3\\xA9");
        assert!(!review.escaped().contains('\x1b'));
    }

    #[test]
    fn input_modes_bounds_and_invalidation_follow_the_command() {
        let root = std::env::current_dir().unwrap();
        let gate = CommandGate::default();
        let run = started_command(&gate, &root);
        gate.enable_input(run).unwrap();
        assert!(gate.propose_agent_input(run, vec![]).is_err());
        assert!(gate.propose_agent_input(run, vec![0; MAX_INPUT_BYTES + 1]).is_err());
        let pending = gate.propose_agent_input(run, b"pending".to_vec()).unwrap();
        gate.set_mode(Mode::Automatic).unwrap();
        assert!(gate.decide_input(pending.id, true).is_err());
        assert!(gate.review_input(pending.id).is_err());
        let automatic = gate.propose_agent_input(run, b"auto".to_vec()).unwrap();
        assert_eq!(automatic.status, Status::Approved);
        assert!(gate.review_input(automatic.id).is_err());
        let permit = gate.consume_input(automatic.id).unwrap();
        let second = gate.propose_agent_input(run, b"next".to_vec()).unwrap();
        assert!(gate.consume_input(second.id).is_err());
        gate.disable_input(run).unwrap();
        assert!(gate.inspect_input(second.id).is_err());
        assert!(gate.propose_agent_input(run, b"late".to_vec()).is_err());
        gate.finish_input(permit.id(), InputCompletion::Unknown).unwrap();
        gate.enable_input(run).unwrap();
        gate.set_mode(Mode::UserOnly).unwrap();
        let denied = gate.propose_agent_input(run, b"denied".to_vec()).unwrap();
        assert_eq!(denied.status, Status::Denied);
        assert!(gate.inspect_input(denied.id).is_err());
        gate.set_mode(Mode::Ask).unwrap();
        let ending = gate.propose_agent_input(run, b"unstarted".to_vec()).unwrap();
        gate.finish(run, Completion::Exited(0)).unwrap();
        assert!(gate.inspect_input(ending.id).is_err());
        let events = gate.audit().unwrap();
        for id in [pending.id, automatic.id, second.id, denied.id, ending.id] {
            let related: Vec<_> = events.iter().filter(|event| event.proposal_id == Some(id)
                && event.action.starts_with("input_") && event.action != "input_enabled").collect();
            assert!(!related.is_empty());
            assert!(related.iter().all(|event| event.command_id == Some(run)));
        }
        assert!(gate.enable_input(run).is_err());
    }

    #[test]
    fn unclaimed_input_authority_is_revoked_by_cancel_or_policy_change() {
        let root = std::env::current_dir().unwrap();
        let gate = CommandGate::default();
        let run = started_command(&gate, &root);
        gate.enable_input(run).unwrap();
        let pending = gate.propose_agent_input(run, b"first".to_vec()).unwrap();
        gate.decide_input(pending.id, true).unwrap();
        let permit = gate.consume_input(pending.id).unwrap();
        gate.disable_input(run).unwrap();
        assert!(permit.claim().is_err());
        gate.finish_input(pending.id, InputCompletion::Unknown).unwrap();
        gate.enable_input(run).unwrap();
        let pending = gate.propose_agent_input(run, b"second".to_vec()).unwrap();
        gate.decide_input(pending.id, true).unwrap();
        let permit = gate.consume_input(pending.id).unwrap();
        gate.set_mode(Mode::UserOnly).unwrap();
        assert!(permit.claim().is_err());
        gate.finish_input(pending.id, InputCompletion::Unknown).unwrap();
    }
}
