//! Private, single-provider service for a trusted Cof-Ai front end.
//! Input and output are newline-delimited JSON; provider data is never logged.
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::Path;
use std::sync::{atomic::{AtomicUsize, Ordering}, mpsc, Arc};
use std::time::{Duration, Instant};
use cofai_command_core::provider_transport::{ProviderOptions, ProviderTransport};
use serde_json::{json, Value};

// The service wrapper can be larger than its enclosed provider message. The
// transport separately enforces the 1 MiB limit on provider frames.
const LIMIT: usize = 2 * 1_048_576;
const MAX_WORKERS: usize = 64;
const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(5);
const OUTPUT_QUEUE_TIMEOUT: Duration = Duration::from_secs(2);

// A frontend that stops reading can block stdout even after the provider has
// been killed. Do not claim a clean close in that case: exiting nonzero also
// lets Windows close the service's kill-on-close job and its descendants.
fn arm_shutdown_timeout() {
    std::thread::spawn(|| {
        std::thread::sleep(SHUTDOWN_TIMEOUT);
        std::process::exit(1);
    });
}

fn send(out: &mpsc::SyncSender<Value>, mut message: Value) {
    let deadline = Instant::now() + OUTPUT_QUEUE_TIMEOUT;
    loop {
        match out.try_send(message) {
            Ok(()) => return,
            Err(mpsc::TrySendError::Disconnected(_)) => std::process::exit(1),
            Err(mpsc::TrySendError::Full(value)) => {
                if Instant::now() >= deadline { std::process::exit(1); }
                message = value;
                std::thread::sleep(Duration::from_millis(5));
            }
        }
    }
}
fn reply(out: &mpsc::SyncSender<Value>, id: u64, result: Result<Value, &'static str>) {
    send(out, match result { Ok(result) => json!({"id":id,"result":result}),
        Err(error) => json!({"id":id,"error":{"message":error}}) });
}
fn field<'a>(params: &'a Value, name: &str) -> Result<&'a str, &'static str> {
    params.get(name).and_then(Value::as_str).filter(|v| !v.is_empty()).ok_or("invalid parameter")
}
fn duration(params: &Value) -> Result<Duration, &'static str> {
    let ms = params.get("timeout_ms").and_then(Value::as_u64).ok_or("invalid timeout")?;
    if ms == 0 || ms > 3_600_000 { return Err("invalid timeout"); }
    Ok(Duration::from_millis(ms))
}

fn run() -> io::Result<()> {
    let (out, receiver) = mpsc::sync_channel::<Value>(64);
    let writer = std::thread::spawn(move || {
        let stdout = io::stdout();
        let mut stdout = stdout.lock();
        for value in receiver {
            if serde_json::to_writer(&mut stdout, &value).is_err()
                || stdout.write_all(b"\n").is_err() || stdout.flush().is_err() { std::process::exit(1); }
        }
    });
    let stdin = io::stdin();
    let mut input = BufReader::new(stdin.lock());
    let mut provider: Option<Arc<ProviderTransport>> = None;
    #[cfg(windows)]
    let mut job: Option<cofai_command_core::windows_job::WindowsJob> = None;
    let workers = Arc::new(AtomicUsize::new(0));
    let writes = Arc::new(AtomicUsize::new(0));
    let mut shutdown_armed = false;
    let mut input_error = None;
    loop {
        let mut line = Vec::new();
        let n = match input.by_ref().take((LIMIT + 1) as u64).read_until(b'\n', &mut line) {
            Ok(n) => n,
            Err(error) => { input_error = Some(error); break; }
        };
        if n == 0 { break; }
        if n > LIMIT || line.last() != Some(&b'\n') {
            input_error = Some(io::Error::new(io::ErrorKind::InvalidData, "invalid service input frame"));
            break;
        }
        let message: Value = match serde_json::from_slice(&line) {
            Ok(v) => v,
            Err(_) => { input_error = Some(io::Error::new(io::ErrorKind::InvalidData, "invalid service input")); break; }
        };
        let Some(id) = message.get("id").and_then(Value::as_u64) else {
            input_error = Some(io::Error::new(io::ErrorKind::InvalidData, "invalid service request id"));
            break;
        };
        let Some(method) = message.get("method").and_then(Value::as_str) else { reply(&out,id,Err("invalid method")); continue };
        let params = message.get("params").filter(|v| v.is_object()).cloned().unwrap_or_else(|| json!({}));
        if method == "start" {
            if provider.is_some() { reply(&out,id,Err("provider already started")); continue; }
            #[cfg(windows)]
            if job.is_none() {
                let result = cofai_command_core::windows_job::WindowsJob::new().and_then(|candidate| {
                    candidate.assign_current_process()?;
                    Ok(candidate)
                });
                match result {
                    Ok(candidate) => job = Some(candidate),
                    Err(_) => { reply(&out,id,Err("provider process containment unavailable")); continue; }
                }
            }
            let spawn = || -> Result<ProviderTransport, &'static str> {
                let exe = field(&params,"executable")?;
                let cwd = field(&params,"cwd")?;
                let args = params.get("args").and_then(Value::as_array).ok_or("invalid arguments")?
                    .iter().map(|v| v.as_str().map(str::to_owned).ok_or("invalid arguments")).collect::<Result<Vec<_>,_>>()?;
                if args.len() > 256 { return Err("too many arguments"); }
                let env = params.get("environment").and_then(Value::as_object).ok_or("invalid environment")?;
                if env.len() > 256 { return Err("too many environment overrides"); }
                let overrides = env.iter().map(|(key,value)| value.as_str()
                    .map(|value| (key.into(), value.into())).ok_or("invalid environment"))
                    .collect::<Result<Vec<_>,_>>()?;
                let jsonrpc = params.get("jsonrpc").and_then(Value::as_bool).ok_or("invalid envelope option")?;
                let options = ProviderOptions { env_overrides: overrides, jsonrpc };
                match params.get("protocol").and_then(Value::as_str).unwrap_or("jsonrpc") {
                    "jsonrpc" => ProviderTransport::spawn_with_options(Path::new(exe), &args, Path::new(cwd), options),
                    "claude-stream" => ProviderTransport::spawn_claude_stream(Path::new(exe), &args, Path::new(cwd), options),
                    _ => return Err("invalid provider protocol"),
                }.map_err(|_| "provider could not be started")
            };
            match spawn() {
                Ok(transport) => {
                    let transport = Arc::new(transport);
                    let event_transport = Arc::clone(&transport);
                    let event_out = out.clone();
                    std::thread::spawn(move || loop {
                        match event_transport.next_event(Duration::from_secs(1)) {
                            Ok(Some(event)) => send(&event_out, json!({"event":event.message,"sequence":event.sequence})),
                            Ok(None) => (),
                            Err(error) => { send(&event_out, json!({"closed":error.0,"diagnostic_category":event_transport.diagnostic_category()})); break; }
                        }
                    });
                    provider = Some(transport);
                    reply(&out,id,Ok(json!({"version":3})));
                }
                Err(error) => reply(&out,id,Err(error)),
            }
            continue;
        }
        let Some(transport) = &provider else { reply(&out,id,Err("provider not started")); continue };
        let result = match method {
            "request" => {
                let parsed = field(&params,"method").map(str::to_owned).and_then(|method|
                    duration(&params).map(|timeout| (method, timeout)));
                match parsed {
                    Err(error) => Err(error),
                    Ok((method, timeout)) => {
                        if workers.fetch_update(Ordering::AcqRel,Ordering::Acquire,|n| (n < MAX_WORKERS).then_some(n+1)).is_err() {
                            Err("request capacity exceeded")
                        } else {
                            let transport = Arc::clone(transport);
                            let out = out.clone();
                            let workers = Arc::clone(&workers);
                            let body = params.get("body").cloned().unwrap_or_else(|| json!({}));
                            let sent_tag = params.get("sent_tag").and_then(Value::as_u64);
                            std::thread::spawn(move || {
                                let result = transport.request_with_sent(&method, body, timeout, || {
                                    if let Some(tag) = sent_tag { send(&out, json!({"request_sent":tag})); }
                                })
                                    .map(|response| json!({"message":response.message,"after_event":response.after_event}))
                                    .map_err(|error| error.0);
                                reply(&out,id,result);
                                workers.fetch_sub(1,Ordering::AcqRel);
                            });
                            continue;
                        }
                    }
                }
            }
            "control" => {
                match duration(&params) {
                    Err(error) => Err(error),
                    Ok(timeout) => {
                        if workers.fetch_update(Ordering::AcqRel,Ordering::Acquire,|n| (n < MAX_WORKERS).then_some(n+1)).is_err() {
                            Err("request capacity exceeded")
                        } else {
                            let transport = Arc::clone(transport);
                            let out = out.clone();
                            let workers = Arc::clone(&workers);
                            let body = params.get("body").cloned().unwrap_or(Value::Null);
                            std::thread::spawn(move || {
                                let result = transport.control_request(body, timeout)
                                    .map(|response| json!({"message":response.message,"after_event":response.after_event}))
                                    .map_err(|error| error.0);
                                reply(&out,id,result);
                                workers.fetch_sub(1,Ordering::AcqRel);
                            });
                            continue;
                        }
                    }
                }
            }
            "notify" | "reply" | "stream_send" => {
                if writes.fetch_update(Ordering::AcqRel,Ordering::Acquire,|n| (n < MAX_WORKERS).then_some(n+1)).is_err() {
                    Err("write capacity exceeded")
                } else {
                    let transport = Arc::clone(transport);
                    let out = out.clone();
                    let writes = Arc::clone(&writes);
                    let write_method = method.to_owned();
                    std::thread::spawn(move || {
                        let result = if write_method == "stream_send" {
                            transport.send_stream_record(params.get("body").cloned().unwrap_or(Value::Null)).map_err(|e|e.0)
                        } else if write_method == "notify" {
                            field(&params,"method").and_then(|method| transport.notify(method,params.get("body").cloned().unwrap_or_else(||json!({}))).map_err(|e|e.0))
                        } else {
                            params.get("request_id").cloned().ok_or("missing request id").and_then(|value| {
                                let result = if let Some(error) = params.get("error") { Err(error.clone()) }
                                             else { Ok(params.get("result").cloned().unwrap_or(Value::Null)) };
                                transport.reply(value,result).map_err(|e|e.0)
                            })
                        };
                        reply(&out,id,result.map(|_|json!({})));
                        writes.fetch_sub(1,Ordering::AcqRel);
                    });
                    continue;
                }
            }
            "ack" => params.get("sequence").and_then(Value::as_u64).ok_or("invalid event sequence")
                .and_then(|sequence|transport.acknowledge_event(sequence).map_err(|e|e.0)).map(|_|json!({})),
            "close" => {
                arm_shutdown_timeout();
                shutdown_armed = true;
                transport.close(); reply(&out,id,Ok(json!({}))); break;
            }
            _ => Err("unknown method"),
        };
        reply(&out,id,result);
    }
    if !shutdown_armed { arm_shutdown_timeout(); }
    if let Some(provider) = provider { provider.close(); }
    // Sender clones are owned by workers. Dropping the main sender allows the
    // writer to finish after outstanding messages have drained.
    drop(out);
    if writer.join().is_err() && input_error.is_none() {
        input_error = Some(io::Error::other("service writer failed"));
    }
    // The service itself belongs to the job. Let Windows close its handle as
    // this process exits, after the final response has been flushed; closing
    // it here would terminate the service before it reports normal exit.
    #[cfg(windows)]
    std::mem::forget(job);
    match input_error { Some(error) => Err(error), None => Ok(()) }
}
fn main() { if run().is_err() { std::process::exit(1); } }
