use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::time::Duration;
use serde_json::{json, Value};

#[test]
fn invalid_frontend_frames_exit_with_error_but_clean_eof_succeeds() {
    for (input, should_succeed) in [
        ("", true),
        ("not-json\n", false),
        ("{\"method\":\"unknown\"}\n", false),
        ("{\"id\":1", false),
    ] {
        let mut service = Command::new(env!("CARGO_BIN_EXE_cofai-provider-service"))
            .stdin(Stdio::piped()).stdout(Stdio::null()).spawn().unwrap();
        let mut stdin = service.stdin.take().unwrap();
        stdin.write_all(input.as_bytes()).unwrap();
        drop(stdin);
        assert_eq!(service.wait().unwrap().success(), should_succeed, "input: {input:?}");
    }
}

#[test]
fn oversized_frontend_frame_exits_with_error() {
    let mut service = Command::new(env!("CARGO_BIN_EXE_cofai-provider-service"))
        .stdin(Stdio::piped()).stdout(Stdio::null()).spawn().unwrap();
    let mut stdin = service.stdin.take().unwrap();
    // A broken pipe is also acceptable if the service rejects while we write.
    let _ = stdin.write_all(&vec![b'x'; 2 * 1_048_576 + 1]);
    drop(stdin);
    assert!(!service.wait().unwrap().success());
}

#[test]
fn real_service_routes_events_requests_and_explicit_replies() {
    let mut service = Command::new(env!("CARGO_BIN_EXE_cofai-provider-service"))
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = service.stdin.take().unwrap();
    let output = service.stdout.take().unwrap();
    let (tx, rx) = mpsc::channel::<Value>();
    std::thread::spawn(move || for line in BufReader::new(output).lines() {
        if let Ok(line) = line { if let Ok(value) = serde_json::from_str(&line) { let _ = tx.send(value); } }
    });
    let send = |input: &mut std::process::ChildStdin, value: Value| {
        writeln!(input, "{value}").unwrap(); input.flush().unwrap();
    };
    let recv = || rx.recv_timeout(Duration::from_secs(10)).expect("service response timed out");
    let fixture = r#"import json,sys
def send(m): print(json.dumps(m),flush=True)
for line in sys.stdin:
 m=json.loads(line)
 if m.get('method')=='work':
  send({'method':'update','params':{'text':'before'}})
  send({'id':m['id'],'result':{'done':True}})
  send({'id':'approval','method':'permission','params':{}})
 elif m.get('id')=='approval': send({'method':'decision','params':m.get('result')})
"#;
    send(&mut input, json!({"id":1,"method":"start","params":{
        "executable":std::env::var("COFAI_TEST_PYTHON").unwrap_or_else(|_|"python".into()),
        "args":["-u","-c",fixture],"cwd":std::env::current_dir().unwrap(),"environment":{},"jsonrpc":true}}));
    assert_eq!(recv()["result"]["version"], 3);
    send(&mut input,json!({"id":2,"method":"request","params":{"method":"work","body":{},"timeout_ms":5000}}));
    let mut response = None;
    let mut update = None;
    for _ in 0..2 {
        let value = recv();
        if value["id"] == 2 { response = Some(value); } else if value["event"]["method"] == "update" { update = Some(value); }
    }
    let response = response.unwrap();
    let update = update.unwrap();
    assert_eq!(response["result"]["message"]["result"]["done"], true);
    assert_eq!(response["result"]["after_event"], update["sequence"]);
    send(&mut input,json!({"id":3,"method":"ack","params":{"sequence":update["sequence"]}}));
    let mut approval = None;
    let mut ack = false;
    for _ in 0..2 {
        let value = recv();
        if value["id"] == 3 { ack = value.get("result").is_some(); }
        if value["event"]["method"] == "permission" { approval = Some(value); }
    }
    assert!(ack);
    let approval = approval.unwrap();
    send(&mut input,json!({"id":4,"method":"reply","params":{"request_id":approval["event"]["id"],"result":{"decision":"deny"}}}));
    assert_eq!(recv()["id"],4);
    send(&mut input,json!({"id":5,"method":"ack","params":{"sequence":approval["sequence"]}}));
    let mut decision = None;
    for _ in 0..2 {
        let value = recv();
        if value["event"]["method"] == "decision" { decision = Some(value); }
    }
    assert_eq!(decision.unwrap()["event"]["params"]["decision"],"deny");
    send(&mut input,json!({"id":6,"method":"close","params":{}}));
    drop(input);
    let mut closed = false;
    while let Ok(value) = rx.recv_timeout(Duration::from_secs(10)) {
        if value["id"] == 6 { closed = true; break; }
    }
    assert!(closed);
    assert!(service.wait().unwrap().success());
}

#[test]
fn service_accepts_close_while_a_provider_write_is_blocked() {
    let mut service = Command::new(env!("CARGO_BIN_EXE_cofai-provider-service"))
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = service.stdin.take().unwrap();
    let output = service.stdout.take().unwrap();
    let (tx, rx) = mpsc::channel::<Value>();
    std::thread::spawn(move || for line in BufReader::new(output).lines().flatten() {
        if let Ok(value) = serde_json::from_str(&line) { let _ = tx.send(value); }
    });
    let send = |input: &mut std::process::ChildStdin, value: Value| {
        writeln!(input, "{value}").unwrap(); input.flush().unwrap();
    };
    send(&mut input,json!({"id":1,"method":"start","params":{
        "executable":std::env::var("COFAI_TEST_PYTHON").unwrap_or_else(|_|"python".into()),
        "args":["-u","-c","import json,time; print(json.dumps({'method':'ready'}),flush=True); time.sleep(30)"],
        "cwd":std::env::current_dir().unwrap(),"environment":{},"jsonrpc":true}}));
    let mut ready = false;
    let mut started = false;
    while !ready || !started {
        let value = rx.recv_timeout(Duration::from_secs(5)).unwrap();
        ready |= value["event"]["method"] == "ready";
        started |= value["id"] == 1;
    }
    send(&mut input,json!({"id":2,"method":"notify","params":{"method":"large","body":{"text":"x".repeat(900_000)}}}));
    std::thread::sleep(Duration::from_millis(200));
    let begin = std::time::Instant::now();
    send(&mut input,json!({"id":3,"method":"close","params":{}}));
    drop(input);
    let mut close_seen = false;
    let mut write_succeeded = false;
    while let Ok(value) = rx.recv_timeout(Duration::from_secs(4)) {
        if value["id"] == 2 && value.get("result").is_some() { write_succeeded = true; }
        if value["id"] == 3 { close_seen = true; break; }
    }
    if !close_seen { let _ = service.kill(); }
    let _ = service.wait();
    assert!(close_seen && begin.elapsed() < Duration::from_secs(4));
    assert!(!write_succeeded);
}

#[test]
fn service_shutdown_is_bounded_when_frontend_stops_reading() {
    let unique = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
    let marker = std::env::temp_dir().join(format!("cofai-provider-output-{}-{unique}", std::process::id()));
    let mut service = Command::new(env!("CARGO_BIN_EXE_cofai-provider-service"))
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = service.stdin.take().unwrap();
    let mut output = BufReader::new(service.stdout.take().unwrap());
    let fixture = r#"import json,pathlib,sys,time
for line in sys.stdin:
 m=json.loads(line)
 if m.get('method')=='flood':
  print(json.dumps({'method':'update','params':{'text':'x'*400000}}),flush=True)
  pathlib.Path(sys.argv[1]).write_text('sent')
  time.sleep(30)
"#;
    writeln!(input, "{}", json!({"id":1,"method":"start","params":{
        "executable":std::env::var("COFAI_TEST_PYTHON").unwrap_or_else(|_|"python".into()),
        "args":["-u","-c",fixture,marker],"cwd":std::env::current_dir().unwrap(),"environment":{},"jsonrpc":true}})).unwrap();
    input.flush().unwrap();
    let mut line = String::new();
    output.read_line(&mut line).unwrap();
    assert_eq!(serde_json::from_str::<Value>(&line).unwrap()["id"], 1);
    writeln!(input, "{}", json!({"id":2,"method":"notify","params":{"method":"flood","body":{}}})).unwrap();
    input.flush().unwrap();
    let deadline = std::time::Instant::now() + Duration::from_secs(5);
    while !marker.exists() && std::time::Instant::now() < deadline { std::thread::sleep(Duration::from_millis(20)); }
    let emitted = marker.exists();
    // Keep the read end open but do not drain the large event.
    std::thread::sleep(Duration::from_millis(300));
    writeln!(input, "{}", json!({"id":3,"method":"close","params":{}})).unwrap();
    input.flush().unwrap();
    drop(input);
    let deadline = std::time::Instant::now() + Duration::from_secs(9);
    let status = loop {
        if let Some(status) = service.try_wait().unwrap() { break Some(status); }
        if std::time::Instant::now() >= deadline { break None; }
        std::thread::sleep(Duration::from_millis(25));
    };
    if status.is_none() { let _ = service.kill(); let _ = service.wait(); }
    let _ = std::fs::remove_file(marker);
    assert!(emitted, "fixture did not emit its large event");
    assert!(status.is_some(), "service did not stop after close");
    assert!(!status.unwrap().success(), "an unflushed close must not report success");
    drop(output);
}

#[test]
fn full_output_queue_fails_closed_before_close_can_be_read() {
    let mut service = Command::new(env!("CARGO_BIN_EXE_cofai-provider-service"))
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = service.stdin.take().unwrap();
    let output = service.stdout.take().unwrap();
    // Keep stdout open without reading. Enough small replies fill both the OS
    // pipe and the bounded service queue; the main thread must not hang there.
    for id in 1..=2000 {
        if writeln!(input, "{}", json!({"id":id,"method":"unknown","params":{}})).is_err() { break; }
    }
    drop(input);
    let deadline = std::time::Instant::now() + Duration::from_secs(8);
    let status = loop {
        if let Some(status) = service.try_wait().unwrap() { break Some(status); }
        if std::time::Instant::now() >= deadline { break None; }
        std::thread::sleep(Duration::from_millis(25));
    };
    if status.is_none() { let _ = service.kill(); let _ = service.wait(); }
    assert!(status.is_some(), "service blocked while its output queue was full");
    assert!(!status.unwrap().success(), "saturated output must not report success");
    drop(output);
}

#[test]
fn closed_frontend_output_stops_service_with_error() {
    let mut service = Command::new(env!("CARGO_BIN_EXE_cofai-provider-service"))
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = service.stdin.take().unwrap();
    drop(service.stdout.take());
    writeln!(input, "{}", json!({"id":1,"method":"unknown","params":{}})).unwrap();
    input.flush().unwrap();
    let deadline = std::time::Instant::now() + Duration::from_secs(5);
    let status = loop {
        if let Some(status) = service.try_wait().unwrap() { break Some(status); }
        if std::time::Instant::now() >= deadline { break None; }
        std::thread::sleep(Duration::from_millis(25));
    };
    drop(input);
    if status.is_none() { let _ = service.kill(); let _ = service.wait(); }
    assert!(status.is_some(), "service survived a broken frontend output pipe");
    assert!(!status.unwrap().success());
}

#[cfg(windows)]
#[test]
fn output_saturation_stops_provider_descendants() {
    let unique = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
    let marker = std::env::temp_dir().join(format!("cofai-provider-saturated-{}-{unique}", std::process::id()));
    let mut service = Command::new(env!("CARGO_BIN_EXE_cofai-provider-service"))
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = service.stdin.take().unwrap();
    let mut output = BufReader::new(service.stdout.take().unwrap());
    let fixture = r#"import json,subprocess,sys,time
subprocess.Popen([sys.executable,'-c','import pathlib,sys,time; time.sleep(5); pathlib.Path(sys.argv[1]).write_text("escaped")',sys.argv[1]],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
print(json.dumps({'method':'child-started'}),flush=True)
time.sleep(30)
"#;
    writeln!(input, "{}", json!({"id":1,"method":"start","params":{
        "executable":std::env::var("COFAI_TEST_PYTHON").unwrap_or_else(|_|"python".into()),
        "args":["-u","-c",fixture,marker],"cwd":std::env::current_dir().unwrap(),"environment":{},"jsonrpc":true}})).unwrap();
    input.flush().unwrap();
    let (mut started, mut child_started) = (false, false);
    while !started || !child_started {
        let mut line = String::new();
        assert_ne!(output.read_line(&mut line).unwrap(), 0);
        let value: Value = serde_json::from_str(&line).unwrap();
        started |= value["id"] == 1;
        child_started |= value["event"]["method"] == "child-started";
    }
    for id in 2..=2001 {
        if writeln!(input, "{}", json!({"id":id,"method":"unknown","params":{}})).is_err() { break; }
    }
    drop(input);
    let deadline = std::time::Instant::now() + Duration::from_secs(8);
    let status = loop {
        if let Some(status) = service.try_wait().unwrap() { break Some(status); }
        if std::time::Instant::now() >= deadline { break None; }
        std::thread::sleep(Duration::from_millis(25));
    };
    if status.is_none() { let _ = service.kill(); let _ = service.wait(); }
    std::thread::sleep(Duration::from_secs(5));
    let escaped = marker.exists();
    let _ = std::fs::remove_file(marker);
    assert!(status.is_some(), "saturated service did not exit");
    assert!(!status.unwrap().success());
    assert!(!escaped, "provider descendant survived saturated service exit");
    drop(output);
}

#[cfg(windows)]
#[test]
fn provider_descendants_stop_after_service_close_termination_or_bad_input() {
    for mode in ["close", "terminate", "invalid-input"] {
        let unique = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let marker = std::env::temp_dir().join(format!("cofai-provider-tree-{}-{unique}", std::process::id()));
        let mut service = Command::new(env!("CARGO_BIN_EXE_cofai-provider-service"))
            .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
        let mut input = service.stdin.take().unwrap();
        let output = service.stdout.take().unwrap();
        let (tx, rx) = mpsc::channel::<Value>();
        std::thread::spawn(move || for line in BufReader::new(output).lines().flatten() {
            if let Ok(value) = serde_json::from_str(&line) { let _ = tx.send(value); }
        });
        let fixture = r#"import json,subprocess,sys,time
subprocess.Popen([sys.executable,'-c','import pathlib,sys,time; time.sleep(2); pathlib.Path(sys.argv[1]).write_text("escaped")',sys.argv[1]],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
print(json.dumps({'method':'child-started'}),flush=True)
time.sleep(30)
"#;
        writeln!(input,"{}",json!({"id":1,"method":"start","params":{
            "executable":std::env::var("COFAI_TEST_PYTHON").unwrap_or_else(|_|"python".into()),
            "args":["-u","-c",fixture,marker],"cwd":std::env::current_dir().unwrap(),"environment":{},"jsonrpc":true}})).unwrap();
        input.flush().unwrap();
        let mut ready = false;
        let mut started = false;
        while !ready || !started {
            let value = rx.recv_timeout(Duration::from_secs(10)).unwrap();
            if value["id"] == 1 { assert_eq!(value["result"]["version"],3); started = true; }
            ready |= value["event"]["method"] == "child-started";
        }
        if mode == "terminate" {
            service.kill().unwrap();
        } else if mode == "invalid-input" {
            input.write_all(b"{invalid-json}\n").unwrap();
            input.flush().unwrap();
        } else {
            writeln!(input,"{}",json!({"id":2,"method":"close","params":{}})).unwrap();
            input.flush().unwrap();
        }
        drop(input);
        let status = service.wait().unwrap();
        assert_eq!(status.success(), mode == "close", "shutdown mode: {mode}");
        std::thread::sleep(Duration::from_millis(2500));
        let escaped = marker.exists();
        let _ = std::fs::remove_file(marker);
        assert!(!escaped,"a provider descendant survived service shutdown (mode={mode})");
    }
}
