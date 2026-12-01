//! Experimental process-backed provider transports for trusted front ends.
//! This has an opt-in hub bridge and is not a provider sandbox.
use std::collections::{HashMap, VecDeque};
use std::ffi::OsString;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::Path;
use std::process::{Child, Command, Stdio};
use std::sync::{mpsc, Arc, Condvar, Mutex};
use std::time::{Duration, Instant};
use serde_json::{json, Value};

const MAX_LINE: usize = 1_048_576;
const MAX_PENDING: usize = 256;
const MAX_EVENTS: usize = 1024;
const MAX_EVENT_BYTES: usize = 4 * 1024 * 1024;
const MAX_WRITES: usize = 64;
const WRITE_TIMEOUT: Duration = Duration::from_secs(5);

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TransportFailure(pub &'static str);

/// A reply is accompanied by the last event read before it from this provider.
/// The caller must wait for that event to be processed before announcing completion.
#[derive(Debug)]
pub struct ProviderResponse { pub message: Value, pub after_event: u64 }

#[derive(Debug)]
pub struct ProviderEvent { pub sequence: u64, pub message: Value, bytes: usize }

/// Child-only environment changes and provider envelope format.
pub struct ProviderOptions {
    pub env_overrides: Vec<(OsString, OsString)>,
    pub jsonrpc: bool,
}

impl Default for ProviderOptions {
    fn default() -> Self { Self { env_overrides: Vec::new(), jsonrpc: true } }
}

type Reply = mpsc::SyncSender<Result<ProviderResponse, TransportFailure>>;
type WriteJob = (Vec<u8>, mpsc::SyncSender<Result<(), TransportFailure>>);

struct State {
    next_id: u64,
    pending: HashMap<u64, Reply>,
    events: VecDeque<ProviderEvent>,
    event_bytes: usize,
    last_event: u64,
    processed_event: u64,
    in_flight_event: Option<(u64, usize)>,
    failure: Option<TransportFailure>,
    stderr_seen: bool,
    stderr_done: bool,
    stderr_categories: u8,
}

struct Shared {
    state: Mutex<State>,
    changed: Condvar,
    child: Mutex<Child>,
}

impl Shared {
    fn fail(&self, reason: &'static str) {
        let pending = if let Ok(mut state) = self.state.lock() {
            if state.failure.is_some() { return; }
            state.failure = Some(TransportFailure(reason));
            let pending: Vec<_> = state.pending.drain().map(|(_, sender)| sender).collect();
            self.changed.notify_all();
            pending
        } else { return };
        for sender in pending { let _ = sender.try_send(Err(TransportFailure(reason))); }
        if let Ok(mut child) = self.child.lock() { let _ = child.kill(); }
    }
}

/// Owns one provider process. No provider text is promoted to user authority.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Protocol { JsonRpc, ClaudeStream }

pub struct ProviderTransport { shared: Arc<Shared>, writer: mpsc::SyncSender<WriteJob>, jsonrpc: bool, protocol: Protocol }

impl ProviderTransport {
    pub fn spawn(executable: &Path, args: &[String], cwd: &Path) -> io::Result<Self> {
        Self::spawn_with_options(executable, args, cwd, ProviderOptions::default())
    }

    pub fn spawn_with_options(executable: &Path, args: &[String], cwd: &Path, options: ProviderOptions) -> io::Result<Self> {
        Self::spawn_protocol(executable, args, cwd, options, Protocol::JsonRpc)
    }

    /// Start a stream-json provider. This does not grant tool permissions.
    pub fn spawn_claude_stream(executable: &Path, args: &[String], cwd: &Path, options: ProviderOptions) -> io::Result<Self> {
        Self::spawn_protocol(executable, args, cwd, options, Protocol::ClaudeStream)
    }

    fn spawn_protocol(executable: &Path, args: &[String], cwd: &Path, options: ProviderOptions, protocol: Protocol) -> io::Result<Self> {
        let mut child = Command::new(executable).args(args).current_dir(cwd).envs(options.env_overrides)
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn()?;
        let (stdin, stdout, stderr) = match (child.stdin.take(), child.stdout.take(), child.stderr.take()) {
            (Some(stdin), Some(stdout), Some(stderr)) => (stdin, stdout, stderr),
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(io::Error::other("provider pipes unavailable"));
            }
        };
        let shared = Arc::new(Shared { state: Mutex::new(State { next_id: 0, pending: HashMap::new(),
            events: VecDeque::new(), event_bytes: 0, last_event: 0, processed_event: 0,
            in_flight_event: None, failure: None, stderr_seen: false, stderr_done: false,
            stderr_categories: 0 }), changed: Condvar::new(), child: Mutex::new(child) });
        let (writer, writes) = mpsc::sync_channel::<WriteJob>(MAX_WRITES);
        let writer_shared = Arc::clone(&shared);
        std::thread::spawn(move || {
            let mut stdin = stdin;
            for (payload, completion) in writes {
                if writer_shared.state.lock().map_or(true, |state| state.failure.is_some()) { return; }
                if stdin.write_all(&payload).and_then(|_| stdin.flush()).is_err() {
                    writer_shared.fail("provider write failed; outcome may be unknown");
                    let _ = completion.send(Err(TransportFailure("provider write failed; outcome may be unknown")));
                    return;
                }
                let _ = completion.send(Ok(()));
            }
        });
        let reader_shared = Arc::clone(&shared);
        std::thread::spawn(move || {
            let mut stdout = BufReader::new(stdout);
            loop {
                let mut line = Vec::new();
                match stdout.by_ref().take((MAX_LINE + 1) as u64).read_until(b'\n', &mut line) {
                    Ok(0) => { reader_shared.fail("provider connection closed"); return; }
                    Ok(n) if n <= MAX_LINE && line.last() == Some(&b'\n') => {},
                    _ => { reader_shared.fail("invalid or oversized provider message"); return; }
                }
                let message: Value = match serde_json::from_slice(&line) {
                    Ok(Value::Object(object)) => Value::Object(object),
                    _ => { reader_shared.fail("invalid provider message"); return; }
                };
                let response_id = match protocol {
                    Protocol::JsonRpc => {
                        let id = message.get("id");
                        if id.is_some_and(|value| !(value.is_string() || value.is_i64() || value.is_u64())) {
                            reader_shared.fail("invalid provider message id"); return;
                        }
                        if id.is_some() && message.get("method").is_none() { Some(id.and_then(Value::as_u64)) } else { None }
                    }
                    Protocol::ClaudeStream => {
                        let Some(kind) = message.get("type").and_then(Value::as_str) else {
                            reader_shared.fail("invalid provider stream message"); return;
                        };
                        if kind == "control_response" {
                            let Some(id) = message.get("response").and_then(|v| v.get("request_id"))
                                .and_then(Value::as_str).filter(|id| !id.is_empty()) else {
                                reader_shared.fail("invalid provider control response id"); return;
                            };
                            Some(id.strip_prefix("cofai-").and_then(|number| {
                                let parsed = number.parse::<u64>().ok()?;
                                (number == parsed.to_string()).then_some(parsed)
                            }))
                        } else { None }
                    }
                };
                let mut state = match reader_shared.state.lock() { Ok(state) => state, Err(_) => return };
                if state.failure.is_some() { return; }
                if let Some(id) = response_id {
                    if let Some(sender) = id.and_then(|id| state.pending.remove(&id)) {
                        let _ = sender.try_send(Ok(ProviderResponse { message, after_event: state.last_event }));
                    }
                } else if state.events.len() + usize::from(state.in_flight_event.is_some()) < MAX_EVENTS
                    && state.event_bytes.saturating_add(line.len()) <= MAX_EVENT_BYTES {
                    let Some(sequence) = state.last_event.checked_add(1) else {
                        drop(state); reader_shared.fail("provider event sequence exhausted"); return;
                    };
                    state.last_event = sequence;
                    state.event_bytes += line.len();
                    state.events.push_back(ProviderEvent { sequence, message, bytes: line.len() });
                    reader_shared.changed.notify_all();
                } else {
                    drop(state); reader_shared.fail("provider event capacity exceeded"); return;
                }
            }
        });
        // Retain only a short rolling fragment for pattern boundaries and fixed
        // category bits. Never expose or persist provider stderr or secrets.
        let stderr_shared = Arc::clone(&shared);
        std::thread::spawn(move || {
            let mut stderr = BufReader::new(stderr);
            let mut chunk = [0u8; 1024];
            let mut tail = Vec::new();
            loop {
                let n = match stderr.read(&mut chunk) { Ok(0) | Err(_) => break, Ok(n) => n };
                tail.extend(chunk[..n].iter().map(u8::to_ascii_lowercase));
                let has = |pattern: &[u8]| tail.windows(pattern.len()).any(|window| window == pattern);
                let mut categories = 0;
                if has(b"home directory") || has(b"determine home") { categories |= 1; }
                if has(b"authentication") || has(b"unauthorized") || has(b"not logged in") { categories |= 2; }
                if has(b"permission denied") || has(b"access denied") { categories |= 4; }
                if has(b"connection refused") || has(b"network error") { categories |= 8; }
                if let Ok(mut state) = stderr_shared.state.lock() {
                    state.stderr_seen = true;
                    state.stderr_categories |= categories;
                    stderr_shared.changed.notify_all();
                }
                if tail.len() > 64 { tail.drain(..tail.len() - 64); }
            }
            if let Ok(mut state) = stderr_shared.state.lock() {
                state.stderr_done = true;
                stderr_shared.changed.notify_all();
            }
        });
        Ok(Self { shared, writer, jsonrpc: options.jsonrpc, protocol })
    }

    /// Return only a fixed diagnostic category, allowing bounded stderr drain.
    pub fn diagnostic_category(&self) -> &'static str {
        let Ok(state) = self.shared.state.lock() else { return "" };
        let Ok((state, _)) = self.shared.changed.wait_timeout_while(state, Duration::from_millis(250), |state| !state.stderr_done) else { return "" };
        if state.stderr_categories & 1 != 0 { "home" }
        else if state.stderr_categories & 2 != 0 { "authentication" }
        else if state.stderr_categories & 4 != 0 { "permission" }
        else if state.stderr_categories & 8 != 0 { "network" }
        else if state.stderr_seen { "other" }
        else { "" }
    }

    fn enqueue(&self, mut value: Value) -> Result<(), TransportFailure> {
        {
            let state = self.shared.state.lock().map_err(|_| TransportFailure("transport state unavailable"))?;
            if let Some(error) = &state.failure { return Err(error.clone()); }
        }
        if self.protocol == Protocol::JsonRpc && !self.jsonrpc { if let Some(object) = value.as_object_mut() { object.remove("jsonrpc"); } }
        let mut payload = serde_json::to_vec(&value).map_err(|_| TransportFailure("invalid outgoing message"))?;
        payload.push(b'\n');
        if payload.len() > MAX_LINE { return Err(TransportFailure("outgoing message exceeds limit")); }
        let (completion, result) = mpsc::sync_channel(1);
        self.writer.try_send((payload, completion)).map_err(|error| match error {
            mpsc::TrySendError::Full(_) => TransportFailure("provider write queue is full"),
            mpsc::TrySendError::Disconnected(_) => TransportFailure("provider connection closed"),
        })?;
        match result.recv_timeout(WRITE_TIMEOUT) {
            Ok(result) => result,
            Err(_) => {
                self.shared.fail("provider write not confirmed; outcome may be unknown");
                Err(TransportFailure("provider write not confirmed; outcome may be unknown"))
            }
        }
    }

    pub fn notify(&self, method: &str, params: Value) -> Result<(), TransportFailure> {
        if self.protocol != Protocol::JsonRpc { return Err(TransportFailure("wrong provider protocol")); }
        self.enqueue(json!({"jsonrpc":"2.0", "method":method, "params":params}))
    }

    /// Reply to a provider request using its original string or integer ID.
    /// This layer never selects an approval or constructs a user decision.
    pub fn reply(&self, id: Value, result: Result<Value, Value>) -> Result<(), TransportFailure> {
        if self.protocol != Protocol::JsonRpc { return Err(TransportFailure("wrong provider protocol")); }
        if !(id.is_string() || id.is_i64() || id.is_u64()) {
            return Err(TransportFailure("invalid provider request id"));
        }
        let message = match result {
            Ok(value) => json!({"jsonrpc":"2.0", "id":id, "result":value}),
            Err(value) if value.is_object() => json!({"jsonrpc":"2.0", "id":id, "error":value}),
            Err(_) => return Err(TransportFailure("invalid provider error response")),
        };
        self.enqueue(message)
    }

    pub fn request(&self, method: &str, params: Value, timeout: Duration) -> Result<ProviderResponse, TransportFailure> {
        self.request_with_sent(method, params, timeout, || {})
    }

    /// Invoke `sent` only after the complete request is accepted by the pipe.
    pub fn request_with_sent<F: FnOnce()>(&self, method: &str, params: Value, timeout: Duration, sent: F) -> Result<ProviderResponse, TransportFailure> {
        if self.protocol != Protocol::JsonRpc { return Err(TransportFailure("wrong provider protocol")); }
        self.request_record(timeout, sent, |id| json!({"jsonrpc":"2.0", "id":id, "method":method, "params":params}))
    }

    /// Send a Claude control request and return its full response envelope.
    pub fn control_request(&self, request: Value, timeout: Duration) -> Result<ProviderResponse, TransportFailure> {
        if self.protocol != Protocol::ClaudeStream { return Err(TransportFailure("wrong provider protocol")); }
        if !request.get("subtype").and_then(Value::as_str).is_some_and(|v| !v.is_empty()) {
            return Err(TransportFailure("invalid control request"));
        }
        self.request_record(timeout, || {}, |id| json!({"type":"control_request", "request_id":format!("cofai-{id}"), "request":request}))
    }

    /// Write a stream record supplied by the adapter, including explicit decisions.
    pub fn send_stream_record(&self, record: Value) -> Result<(), TransportFailure> {
        if self.protocol != Protocol::ClaudeStream { return Err(TransportFailure("wrong provider protocol")); }
        if !record.get("type").and_then(Value::as_str).is_some_and(|v| !v.is_empty()) {
            return Err(TransportFailure("invalid stream record"));
        }
        self.enqueue(record)
    }

    fn request_record<F: FnOnce(), B: FnOnce(u64) -> Value>(&self, timeout: Duration, sent: F, build: B) -> Result<ProviderResponse, TransportFailure> {
        let (sender, receiver) = mpsc::sync_channel(1);
        let id = {
            let mut state = self.shared.state.lock().map_err(|_| TransportFailure("transport state unavailable"))?;
            if let Some(error) = &state.failure { return Err(error.clone()); }
            if state.pending.len() >= MAX_PENDING { return Err(TransportFailure("too many pending requests")); }
            state.next_id = state.next_id.checked_add(1).ok_or(TransportFailure("request ids exhausted"))?;
            let id = state.next_id;
            state.pending.insert(id, sender);
            id
        };
        if let Err(error) = self.enqueue(build(id)) {
            if let Ok(mut state) = self.shared.state.lock() { state.pending.remove(&id); }
            return Err(error);
        }
        sent();
        let result = match receiver.recv_timeout(timeout) {
            Ok(result) => result,
            Err(mpsc::RecvTimeoutError::Timeout) => {
                self.shared.fail("provider request timed out; outcome may be unknown");
                Err(TransportFailure("provider request timed out; outcome may be unknown"))
            },
            Err(mpsc::RecvTimeoutError::Disconnected) => Err(TransportFailure("provider connection closed")),
        };
        if let Ok(mut state) = self.shared.state.lock() { state.pending.remove(&id); }
        result
    }

    /// Read one provider event, or `None` if no event arrived before timeout.
    pub fn next_event(&self, timeout: Duration) -> Result<Option<ProviderEvent>, TransportFailure> {
        let deadline = Instant::now().checked_add(timeout).ok_or(TransportFailure("event timeout is too large"))?;
        let mut state = self.shared.state.lock().map_err(|_| TransportFailure("transport state unavailable"))?;
        loop {
            if let Some(error) = &state.failure { return Err(error.clone()); }
            if state.in_flight_event.is_none() {
                if let Some(event) = state.events.pop_front() {
                    state.in_flight_event = Some((event.sequence, event.bytes));
                    return Ok(Some(event));
                }
            }
            let Some(remaining) = deadline.checked_duration_since(Instant::now()) else { return Ok(None) };
            let (next, result) = self.shared.changed.wait_timeout(state, remaining)
                .map_err(|_| TransportFailure("transport state unavailable"))?;
            state = next;
            if result.timed_out() && state.failure.is_none() { return Ok(None); }
        }
    }

    /// Call only after the consumer has finished handling the returned event.
    pub fn acknowledge_event(&self, sequence: u64) -> Result<(), TransportFailure> {
        let mut state = self.shared.state.lock().map_err(|_| TransportFailure("transport state unavailable"))?;
        if let Some(error) = &state.failure { return Err(error.clone()); }
        if state.in_flight_event.map(|event| event.0) != Some(sequence) || state.processed_event.checked_add(1) != Some(sequence) {
            return Err(TransportFailure("event acknowledgement out of order"));
        }
        let (_, bytes) = state.in_flight_event.take().expect("event checked above");
        state.event_bytes -= bytes;
        state.processed_event = sequence;
        self.shared.changed.notify_all();
        Ok(())
    }

    /// Wait for the event consumer to finish everything read before a reply.
    pub fn wait_for_events(&self, sequence: u64, timeout: Duration) -> Result<bool, TransportFailure> {
        let deadline = Instant::now().checked_add(timeout).ok_or(TransportFailure("event timeout is too large"))?;
        let mut state = self.shared.state.lock().map_err(|_| TransportFailure("transport state unavailable"))?;
        if sequence > state.last_event { return Err(TransportFailure("unknown event sequence")); }
        loop {
            if let Some(error) = &state.failure { return Err(error.clone()); }
            if state.processed_event >= sequence { return Ok(true); }
            let Some(remaining) = deadline.checked_duration_since(Instant::now()) else { return Ok(false) };
            let (next, result) = self.shared.changed.wait_timeout(state, remaining)
                .map_err(|_| TransportFailure("transport state unavailable"))?;
            state = next;
            if result.timed_out() && state.processed_event < sequence && state.failure.is_none() { return Ok(false); }
        }
    }

    pub fn close(&self) {
        self.shared.fail("provider connection closed");
        if let Ok(mut child) = self.shared.child.lock() {
            let deadline = Instant::now() + Duration::from_secs(2);
            loop {
                match child.try_wait() {
                    Ok(Some(_)) | Err(_) => break,
                    Ok(None) if Instant::now() < deadline => std::thread::sleep(Duration::from_millis(10)),
                    Ok(None) => break,
                }
            }
        }
    }
}

impl Drop for ProviderTransport { fn drop(&mut self) { self.close(); } }
