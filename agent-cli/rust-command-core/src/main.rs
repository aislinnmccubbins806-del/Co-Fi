//! Private line-oriented interface for the trusted Cof-Ai front end.
//! It manages session-scoped proposals and Windows command runs. Experimental
//! input operations are reserved for the trusted front end, not providers.
use std::collections::HashMap;
use std::io::{self, BufRead, Read, Write};
use std::path::PathBuf;
use std::sync::Arc;

use cofai_command_core::permissions::{CommandGate, Mode};
use cofai_command_core::CommandProposal;
use serde::Deserialize;
use serde_json::{json, Value};

const MAX_LINE: u64 = 1_048_576;
#[cfg(windows)]
mod service_runner;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request { id: u64, method: String, params: Value }

struct Backend {
    workspace: PathBuf,
    sessions: HashMap<String, Arc<CommandGate>>,
    agent_tools: cofai_command_core::agent_tools::AgentTools,
    #[cfg(windows)]
    runs: service_runner::RunManager,
}

impl Backend {
    fn name(params: &Value) -> Result<String, &'static str> {
        let name = params.get("session").and_then(Value::as_str).ok_or("session is required")?;
        if name.is_empty() || name.len() > 40 || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_') {
            return Err("invalid session name");
        }
        Ok(name.to_ascii_lowercase())
    }

    fn gate(&self, params: &Value) -> Result<&CommandGate, &'static str> {
        self.sessions.get(&Self::name(params)?).map(Arc::as_ref).ok_or("unknown session")
    }

    fn id(params: &Value) -> Result<u64, &'static str> {
        params.get("proposal_id").and_then(Value::as_u64).ok_or("proposal_id is required")
    }

    fn call(&mut self, op: &str, params: Value) -> Result<Value, &'static str> {
        if !params.is_object() { return Err("params must be an object"); }
        match op {
            "capabilities" => Ok(json!({"version": 1, "command_execution": cfg!(windows), "proposal_versions": [1, 2],
                                         "command_status_versions": if cfg!(windows) { vec![1] } else { vec![] },
                                         "input_proposal_versions": if cfg!(windows) { vec![1] } else { vec![] },
                                         "role_versions": if cfg!(windows) { vec![1] } else { vec![] },
                                         "verification_report_versions": [1],
                                         "api_request_versions": if cfg!(windows) { vec![1] } else { vec![] },
                                         "agent_tool_versions": [1],
                                         "creative_plan_versions": if cfg!(windows) { vec![1] } else { vec![] },
                                         "transcript_versions": if cfg!(windows) { vec![1] } else { vec![] },
                                         "approval_modes": ["ask", "automatic", "user-only"]})),
            "verification.inspect" => {
                let fields = params.as_object().ok_or("invalid verification parameters")?;
                if fields.len() != 1 { return Err("invalid verification parameters"); }
                let report = params.get("report").cloned().ok_or("report is required")?;
                cofai_command_core::verification::inspect(report)
            }
            "api.validate" => cofai_command_core::api::inspect(params),
            "api.request" => cofai_command_core::api::request(params),
            "creative.plan" => cofai_command_core::creative::plan(&self.workspace, params),
            op if op.starts_with("agent_tool.") => self.agent_tools.call(op, params),
            #[cfg(windows)]
            "transcript.save" | "transcript.load" | "transcript.remove" =>
                cofai_command_core::transcripts::call(self.workspace.clone(), op, params),
            #[cfg(windows)]
            "role.create" | "role.update" => {
                let document = params.get("role").cloned().ok_or("role is required")?;
                let role: cofai_command_core::roles::Role = serde_json::from_value(document).map_err(|_| "invalid role document")?;
                let store = cofai_command_core::roles::RoleStore::new(self.workspace.clone());
                let role = if op == "role.create" { store.create(role)? } else { store.update(role)? };
                Ok(json!({"role": role}))
            }
            #[cfg(windows)]
            "role.get" | "role.remove" => {
                let name = params.get("name").and_then(Value::as_str).ok_or("role name is required")?;
                let store = cofai_command_core::roles::RoleStore::new(self.workspace.clone());
                if op == "role.get" { Ok(json!({"role": store.get(name)?})) }
                else { store.remove(name)?; Ok(json!({})) }
            }
            #[cfg(windows)]
            "role.set" => {
                let name = params.get("name").and_then(Value::as_str).ok_or("role name is required")?;
                let field = params.get("field").and_then(Value::as_str).ok_or("role field is required")?;
                let value = params.get("value").and_then(Value::as_str).ok_or("role field value is required")?;
                let store = cofai_command_core::roles::RoleStore::new(self.workspace.clone());
                Ok(json!({"role": store.set(name, field, value.to_string())?}))
            }
            #[cfg(windows)]
            "role.list" => {
                let store = cofai_command_core::roles::RoleStore::new(self.workspace.clone());
                Ok(json!({"roles": store.list()?}))
            }
            "session.open" => {
                let name = Self::name(&params)?;
                if self.sessions.contains_key(&name) { return Err("session already exists"); }
                if self.sessions.len() >= 100 { return Err("session limit reached"); }
                self.sessions.insert(name, Arc::new(CommandGate::default()));
                Ok(json!({"mode": "ask"}))
            }
            "session.close" => {
                let name = Self::name(&params)?;
                #[cfg(windows)]
                if !self.runs.prepare_close(&name) {
                    return Err("cancellation requested; wait for commands to stop before closing session");
                }
                let gate = self.sessions.remove(&name).ok_or("unknown session")?;
                gate.close()?;
                Ok(json!({}))
            }
            "permissions.get" => Ok(json!({"mode": self.gate(&params)?.mode()?})),
            "permissions.set" | "permissions.set_if_idle" => {
                let mode = match params.get("mode").and_then(Value::as_str) {
                    Some("ask") => Mode::Ask,
                    Some("automatic") => Mode::Automatic,
                    Some("user-only") => Mode::UserOnly,
                    _ => return Err("invalid command permission mode"),
                };
                if op == "permissions.set_if_idle" {
                    self.gate(&params)?.set_mode_when_idle(mode)?;
                } else {
                    self.gate(&params)?.set_mode(mode)?;
                }
                Ok(json!({"mode": mode}))
            }
            "command.propose_agent" | "command.propose_user" | "experimental.command.propose_agent_with_input" => {
                let document = params.get("proposal").cloned().ok_or("proposal is required")?;
                let proposal: CommandProposal = serde_json::from_value(document).map_err(|_| "invalid command proposal")?;
                let gate = self.gate(&params)?;
                let result = if op == "experimental.command.propose_agent_with_input" {
                    gate.propose_agent_with_input(proposal, &self.workspace)?
                } else if op == "command.propose_agent" {
                    gate.propose_agent(proposal, &self.workspace)?
                } else {
                    // Only the trusted front end may make this call after a
                    // user directly submits a command. Never forward an agent
                    // message as a user-originated request.
                    gate.propose_user(proposal, &self.workspace)?
                };
                Ok(json!(result))
            }
            "command.inspect" => {
                let (command, status, input_pipe) = self.gate(&params)?.inspect_details(Self::id(&params)?)?;
                Ok(json!({"status": status, "argv": command.argv(), "cwd": command.cwd(),
                          "timeout_ms": command.timeout_ms(), "output_limit_bytes": command.output_limit_bytes(),
                          "input_pipe": input_pipe,
                          "env_names": command.env().iter().map(|entry| &entry.name).collect::<Vec<_>>() }))
            }
            "command.decide" => {
                let allow = params.get("allow").and_then(Value::as_bool).ok_or("explicit allow is required")?;
                self.gate(&params)?.decide(Self::id(&params)?, allow)?;
                Ok(json!({}))
            }
            "command.withdraw" => {
                self.gate(&params)?.withdraw(Self::id(&params)?)?;
                Ok(json!({}))
            }
            "audit.list" => Ok(json!({"events": self.gate(&params)?.audit()?})),
            #[cfg(windows)]
            "command.start" => {
                let session = Self::name(&params)?;
                let gate = Arc::clone(self.sessions.get(&session).ok_or("unknown session")?);
                self.runs.start(session, Self::id(&params)?, gate, false)
            }
            // This private experimental interface is for the trusted front
            // end only. The provider capability remains disabled.
            #[cfg(windows)]
            "experimental.command.start_with_input" => {
                let session = Self::name(&params)?;
                let gate = Arc::clone(self.sessions.get(&session).ok_or("unknown session")?);
                self.runs.start(session, Self::id(&params)?, gate, true)
            }
            #[cfg(windows)]
            "experimental.input.propose" => {
                // Accept the documented legacy and v1 field sets only. An
                // unknown field must not look like an applied safety option.
                let fields = params.as_object().ok_or("invalid input proposal")?;
                let valid_version = match fields.get("version") {
                    Some(version) => version.as_u64() == Some(1) && fields.len() == 4,
                    None => fields.len() == 3,
                };
                if !valid_version || !fields.contains_key("session")
                    || !fields.contains_key("proposal_id") || !fields.contains_key("input") {
                    return Err("unsupported or invalid input proposal version");
                }
                let input = params.get("input").and_then(Value::as_str).ok_or("input is required")?;
                let mut result = self.runs.input_propose(&Self::name(&params)?, Self::id(&params)?, input.as_bytes().to_vec())?;
                if fields.contains_key("version") { result["version"] = json!(1); }
                Ok(result)
            }
            #[cfg(windows)]
            "experimental.input.review" | "experimental.input.decide" | "experimental.input.send" | "experimental.input.withdraw" | "experimental.input.status" | "experimental.input.acknowledge" => {
                let session = Self::name(&params)?;
                let run_id = Self::id(&params)?;
                let input_id = params.get("input_id").and_then(Value::as_u64).ok_or("input_id is required")?;
                match op {
                    "experimental.input.review" => self.runs.input_review(&session, run_id, input_id),
                    "experimental.input.decide" => {
                        let allow = params.get("allow").and_then(Value::as_bool).ok_or("explicit allow is required")?;
                        self.runs.input_decide(&session, run_id, input_id, allow)
                    },
                    "experimental.input.send" => self.runs.input_send(&session, run_id, input_id),
                    "experimental.input.withdraw" => self.runs.input_withdraw(&session, run_id, input_id),
                    "experimental.input.status" => self.runs.input_status(&session, run_id, input_id),
                    _ => self.runs.input_acknowledge(&session, run_id, input_id),
                }
            }
            #[cfg(windows)]
            "command.status" => self.runs.status(&Self::name(&params)?, Self::id(&params)?),
            #[cfg(windows)]
            "command.output" => {
                let stream = params.get("stream").and_then(Value::as_str).ok_or("stream is required")?;
                let offset = params.get("offset").and_then(Value::as_u64).and_then(|n| usize::try_from(n).ok()).ok_or("invalid output offset")?;
                let limit = params.get("limit").and_then(Value::as_u64).and_then(|n| usize::try_from(n).ok()).ok_or("invalid output limit")?;
                self.runs.output(&Self::name(&params)?, Self::id(&params)?, stream, offset, limit)
            }
            #[cfg(windows)]
            "command.cancel" => self.runs.cancel(&Self::name(&params)?, Self::id(&params)?),
            #[cfg(windows)]
            "command.release" => self.runs.release(&Self::name(&params)?, Self::id(&params)?),
            _ => Err("unsupported operation"),
        }
    }
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args_os().skip(1);
    let workspace = PathBuf::from(args.next().ok_or("expected a workspace directory")?).canonicalize()?;
    if args.next().is_some() || !workspace.is_dir() { return Err("expected one workspace directory".into()); }
    let mut backend = Backend { workspace, sessions: HashMap::new(), agent_tools: Default::default(),
                                #[cfg(windows)] runs: service_runner::RunManager::default() };
    let stdin = io::stdin();
    let mut input = stdin.lock();
    let stdout = io::stdout();
    let mut output = stdout.lock();
    loop {
        let mut line = Vec::new();
        let bytes = input.by_ref().take(MAX_LINE + 1).read_until(b'\n', &mut line)?;
        if bytes == 0 { break; }
        if bytes as u64 > MAX_LINE || line.last() != Some(&b'\n') {
            writeln!(output, "{{\"id\":null,\"error\":{{\"message\":\"invalid or oversized input\"}}}}")?;
            output.flush()?;
            break;
        }
        let response = match serde_json::from_slice::<Request>(&line) {
            Ok(request) => match backend.call(&request.method, request.params) {
                Ok(result) => json!({"id": request.id, "result": result}),
                Err(message) => json!({"id": request.id, "error": {"message": message}}),
            },
            Err(_) => json!({"id": null, "error": {"message": "invalid request"}}),
        };
        serde_json::to_writer(&mut output, &response)?;
        output.write_all(b"\n")?;
        output.flush()?;
    }
    Ok(())
}

fn main() {
    #[cfg(windows)]
    if std::env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--command-worker")) {
        if runner_worker_failed() { std::process::exit(1); }
        return;
    }
    if let Err(error) = run() {
        eprintln!("Cof-Ai command backend: {error}");
        std::process::exit(1);
    }
}

#[cfg(windows)]
fn runner_worker_failed() -> bool {
    cofai_command_core::runner::worker_main().is_err()
}
