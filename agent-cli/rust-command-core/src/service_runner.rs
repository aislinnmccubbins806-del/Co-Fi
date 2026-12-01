//! Session-scoped asynchronous command runs for the private backend service.
#![cfg(windows)]

use std::collections::HashMap;
use std::sync::{mpsc, Arc, Mutex};
use std::sync::atomic::{AtomicBool, Ordering};

use cofai_command_core::input_ledger::{InputLedger, InputState};
use cofai_command_core::permissions::{ApprovedInput, CommandGate, Completion, InputCompletion, Status};
use cofai_command_core::runner::{run_approved_with_input, run_approved_with_output, CommandResult, Outcome, RunEvent};
use serde_json::{json, Value};

const MAX_RUNS: usize = 16;
const MAX_PER_SESSION: usize = 4;
const MAX_CHUNK: usize = 8192;

#[derive(Default)]
struct Output { stdout: Vec<u8>, stderr: Vec<u8>, combined: Vec<u8>, truncated: bool, started: bool }

struct Finished { result: Result<CommandResult, String>, audit_recorded: bool }

struct Run {
    id: u64,
    gate: Arc<CommandGate>,
    cancel: Arc<AtomicBool>,
    output: Arc<Mutex<Output>>,
    receiver: mpsc::Receiver<Finished>,
    finished: Option<Finished>,
    input: Option<mpsc::SyncSender<ApprovedInput>>,
    ledger: Arc<Mutex<InputLedger>>,
}

impl Run {
    fn refresh(&mut self) {
        if self.finished.is_some() { return; }
        match self.receiver.try_recv() {
            Ok(finished) => self.finished = Some(finished),
            Err(mpsc::TryRecvError::Empty) => {},
            Err(mpsc::TryRecvError::Disconnected) => {
                if let Ok(mut ledger) = self.ledger.lock() { ledger.close(); }
                let recorded = self.gate.finish(self.id, Completion::Unknown).is_ok();
                self.finished = Some(Finished { result: Err("runner disconnected; outcome unknown".into()),
                                                audit_recorded: recorded });
            }
        }
    }
}

#[derive(Default)]
pub struct RunManager { runs: HashMap<(String, u64), Run> }

impl RunManager {
    pub fn start(&mut self, session: String, id: u64, gate: Arc<CommandGate>, input_enabled: bool) -> Result<Value, &'static str> {
        if self.runs.len() >= MAX_RUNS || self.runs.keys().filter(|(owner, _)| owner == &session).count() >= MAX_PER_SESSION {
            return Err("command run limit reached; release finished runs first");
        }
        if self.runs.contains_key(&(session.clone(), id)) { return Err("command run already exists"); }
        let executable = std::env::current_exe().map_err(|_| "backend executable unavailable")?;
        let approved = gate.consume_for_input(id, input_enabled)?;
        let cancel = Arc::new(AtomicBool::new(false));
        let output = Arc::new(Mutex::new(Output::default()));
        let worker_cancel = Arc::clone(&cancel);
        let worker_output = Arc::clone(&output);
        let worker_gate = Arc::clone(&gate);
        let ledger = Arc::new(Mutex::new(InputLedger::default()));
        let worker_ledger = Arc::clone(&ledger);
        let (input_sender, input_receiver) = if input_enabled {
            let (tx, rx) = mpsc::sync_channel(1);
            (Some(tx), Some(rx))
        } else { (None, None) };
        let (sender, receiver) = mpsc::channel();
        let spawned = std::thread::Builder::new().name(format!("cofai-command-{id}")).spawn(move || {
            let mut start_audit_recorded = true;
            let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                let mut observe = |event: RunEvent<'_>| {
                    match event {
                        RunEvent::Started => {
                            start_audit_recorded = worker_gate.started(id).is_ok();
                            if input_enabled && start_audit_recorded && !worker_cancel.load(Ordering::Acquire) {
                                start_audit_recorded = worker_gate.enable_input(id).is_ok();
                            }
                            if let Ok(mut buffer) = worker_output.lock() { buffer.started = true; }
                        }
                        RunEvent::Output { stream, bytes, truncated } => {
                            if let Ok(mut buffer) = worker_output.lock() {
                                if stream == "stdout" { buffer.stdout.extend_from_slice(bytes); }
                                else { buffer.stderr.extend_from_slice(bytes); }
                                buffer.combined.extend_from_slice(bytes);
                                buffer.truncated |= truncated;
                            }
                        }
                        RunEvent::InputResult { id: input_id, written } => {
                            if let Ok(mut ledger) = worker_ledger.lock() {
                                let completion = if written { InputCompletion::PipeWritten } else { InputCompletion::Unknown };
                                let state = if written { InputState::PipeWritten } else { InputState::Unknown };
                                if worker_gate.finish_input(input_id, completion).is_ok() {
                                    let _ = ledger.transition(input_id, state);
                                }
                            }
                        },
                    }
                };
                match input_receiver {
                    Some(rx) => run_approved_with_input(approved, &executable, &worker_cancel, rx, &mut observe),
                    None => run_approved_with_output(approved, &executable, &worker_cancel, &mut observe),
                }
            }));
            let result = match result {
                Ok(Ok(result)) => Ok(result),
                Ok(Err(_)) => Err("runner failed; outcome may be unknown".into()),
                Err(_) => Err("runner failed unexpectedly; outcome may be unknown".into()),
            };
            let completion = match &result {
                Ok(result) => match result.outcome {
                    Outcome::Exited(code) => Completion::Exited(code),
                    Outcome::StartFailed(_) => Completion::StartFailed,
                    Outcome::Cancelled => Completion::Cancelled,
                    Outcome::TimedOut => Completion::TimedOut,
                    Outcome::Unknown(_) => Completion::Unknown,
                },
                Err(_) => Completion::Unknown,
            };
            let audit_recorded = if let Ok(mut ledger) = worker_ledger.lock() {
                ledger.close();
                worker_gate.finish(id, completion).is_ok() && start_audit_recorded
            } else { let _ = worker_gate.finish(id, completion); false };
            let _ = sender.send(Finished { result, audit_recorded });
        });
        if spawned.is_err() {
            let _ = gate.finish(id, Completion::StartFailed);
            return Err("could not start command runner; approval was consumed");
        }
        self.runs.insert((session, id), Run { id, gate, cancel, output, receiver, finished: None, input: input_sender, ledger });
        Ok(json!({"state":"launch_requested", "proposal_id":id}))
    }

    fn get(&mut self, session: &str, id: u64) -> Result<&mut Run, &'static str> {
        let run = self.runs.get_mut(&(session.to_string(), id)).ok_or("unknown command run")?;
        run.refresh();
        Ok(run)
    }

    pub fn status(&mut self, session: &str, id: u64) -> Result<Value, &'static str> {
        let run = self.get(session, id)?;
        let output = run.output.lock().map_err(|_| "command output unavailable")?;
        let outcome = match &run.finished {
            None => return Ok(json!({"version":1, "state":if output.started { "running" } else { "launching" }, "stdout_bytes":output.stdout.len(),
                                      "stderr_bytes":output.stderr.len(), "truncated":output.truncated})),
            Some(finished) => match &finished.result {
                Ok(result) => json!(result.outcome),
                Err(message) => json!({"kind":"unknown", "detail":message}),
            },
        };
        Ok(json!({"version":1, "state":"finished", "outcome":outcome, "stdout_bytes":output.stdout.len(),
                   "stderr_bytes":output.stderr.len(), "truncated":output.truncated,
                   "audit_recorded":run.finished.as_ref().map(|f| f.audit_recorded).unwrap_or(false)}))
    }

    pub fn output(&mut self, session: &str, id: u64, stream: &str, offset: usize, limit: usize) -> Result<Value, &'static str> {
        if limit == 0 || limit > MAX_CHUNK { return Err("invalid output chunk limit"); }
        let run = self.get(session, id)?;
        let output = run.output.lock().map_err(|_| "command output unavailable")?;
        let bytes = match stream { "stdout" => &output.stdout, "stderr" => &output.stderr,
                                   "combined" => &output.combined,
                                   _ => return Err("unknown output stream") };
        if offset > bytes.len() { return Err("output offset exceeds retained bytes"); }
        let end = bytes.len().min(offset.saturating_add(limit));
        Ok(json!({"bytes": &bytes[offset..end], "next_offset":end,
                  "finished":run.finished.is_some(), "truncated":output.truncated}))
    }

    pub fn cancel(&mut self, session: &str, id: u64) -> Result<Value, &'static str> {
        let run = self.get(session, id)?;
        if run.finished.is_some() { return Err("command is no longer running"); }
        // A worker can finish between refresh and this call; finish itself
        // invalidates input in that case.
        let mut ledger = run.ledger.lock().map_err(|_| "input state unavailable")?;
        let _ = run.gate.disable_input(id);
        ledger.invalidate_unsent();
        run.cancel.store(true, Ordering::Release);
        Ok(json!({"state":"cancellation_requested"}))
    }

    /// Experimental trusted-front-end operations. Agent input never becomes a
    /// user-origin command, and each operation requires the owning run ID.
    pub fn input_propose(&mut self, session: &str, id: u64, bytes: Vec<u8>) -> Result<Value, &'static str> {
        let run = self.get(session, id)?;
        if run.finished.is_some() || run.input.is_none() || run.cancel.load(Ordering::Acquire) { return Err("command input is unavailable"); }
        let mut ledger = run.ledger.lock().map_err(|_| "input state unavailable")?;
        if !ledger.has_capacity() { return Err("input result limit reached; acknowledge completed requests"); }
        let proposal = run.gate.propose_agent_input(id, bytes)?;
        let state = match proposal.status { Status::Pending => InputState::Pending, Status::Approved => InputState::Approved, Status::Denied => InputState::Denied };
        ledger.insert(proposal.id, state)?;
        Ok(json!({"input_id":proposal.id, "state":state}))
    }

    pub fn input_review(&mut self, session: &str, id: u64, input_id: u64) -> Result<Value, &'static str> {
        let run = self.get(session, id)?;
        let ledger = run.ledger.lock().map_err(|_| "input state unavailable")?;
        if ledger.state(input_id)? != InputState::Pending { return Err("input request is not pending review"); }
        let review = run.gate.review_input(input_id)?;
        if review.run_id() != id { return Err("input request belongs to another command"); }
        Ok(json!({"input_id":input_id, "escaped":review.escaped(), "bytes":review.bytes().len()}))
    }

    pub fn input_decide(&mut self, session: &str, id: u64, input_id: u64, allow: bool) -> Result<Value, &'static str> {
        let run = self.get(session, id)?;
        let mut ledger = run.ledger.lock().map_err(|_| "input state unavailable")?;
        if ledger.state(input_id)? != InputState::Pending { return Err("input request is not pending review"); }
        run.gate.decide_input(input_id, allow)?;
        let state = if allow { InputState::Approved } else { InputState::Denied };
        ledger.transition(input_id, state)?;
        Ok(json!({"state":state}))
    }

    pub fn input_send(&mut self, session: &str, id: u64, input_id: u64) -> Result<Value, &'static str> {
        let run = self.get(session, id)?;
        let mut ledger = run.ledger.lock().map_err(|_| "input state unavailable")?;
        if ledger.state(input_id)? != InputState::Approved { return Err("input request is not approved"); }
        let sender = run.input.as_ref().ok_or("command input is unavailable")?;
        let permit = run.gate.consume_input(input_id)?;
        ledger.transition(input_id, InputState::Queued)?;
        if sender.try_send(permit).is_err() {
            let _ = run.gate.finish_input(input_id, InputCompletion::Unknown);
            ledger.transition(input_id, InputState::Unknown)?;
            return Ok(json!({"state":InputState::Unknown}));
        }
        Ok(json!({"state":InputState::Queued}))
    }

    pub fn input_withdraw(&mut self, session: &str, id: u64, input_id: u64) -> Result<Value, &'static str> {
        let run = self.get(session, id)?;
        let mut ledger = run.ledger.lock().map_err(|_| "input state unavailable")?;
        if !matches!(ledger.state(input_id)?, InputState::Pending | InputState::Approved) {
            return Err("input request cannot be withdrawn");
        }
        run.gate.withdraw_input(input_id)?;
        ledger.transition(input_id, InputState::Withdrawn)?;
        Ok(json!({"state":InputState::Withdrawn}))
    }

    pub fn input_status(&mut self, session: &str, id: u64, input_id: u64) -> Result<Value, &'static str> {
        let run = self.get(session, id)?;
        let mut ledger = run.ledger.lock().map_err(|_| "input state unavailable")?;
        let mut state = ledger.state(input_id)?;
        if matches!(state, InputState::Pending | InputState::Approved) && run.gate.inspect_input(input_id).is_err() {
            ledger.transition(input_id, InputState::Invalidated)?;
            state = InputState::Invalidated;
        }
        Ok(json!({"state":state}))
    }

    pub fn input_acknowledge(&mut self, session: &str, id: u64, input_id: u64) -> Result<Value, &'static str> {
        let run = self.get(session, id)?;
        run.ledger.lock().map_err(|_| "input state unavailable")?.acknowledge(input_id)?;
        Ok(json!({}))
    }

    pub fn release(&mut self, session: &str, id: u64) -> Result<Value, &'static str> {
        if self.get(session, id)?.finished.is_none() { return Err("command is still running"); }
        self.runs.remove(&(session.to_string(), id));
        Ok(json!({}))
    }

    pub fn prepare_close(&mut self, session: &str) -> bool {
        let mut active = false;
        for ((owner, _), run) in self.runs.iter_mut() {
            if owner == session {
                run.refresh();
                if run.finished.is_none() {
                    if let Ok(mut ledger) = run.ledger.lock() { ledger.invalidate_unsent(); }
                    let _ = run.gate.disable_input(run.id);
                    run.cancel.store(true, Ordering::Release);
                    active = true;
                }
            }
        }
        if !active { self.runs.retain(|(owner, _), _| owner != session); }
        !active
    }
}

impl Drop for RunManager {
    fn drop(&mut self) {
        for run in self.runs.values() { run.cancel.store(true, Ordering::Release); }
    }
}
