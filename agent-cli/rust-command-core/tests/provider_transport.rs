use std::path::Path;
use std::sync::Arc;
use std::time::Duration;

use cofai_command_core::provider_transport::{ProviderOptions, ProviderTransport};
use serde_json::json;

fn fixture(code: &str) -> ProviderTransport {
    let python = std::env::var("COFAI_TEST_PYTHON").unwrap_or_else(|_| "python".into());
    ProviderTransport::spawn(Path::new(&python), &["-u".into(), "-c".into(), code.into()],
                             &std::env::current_dir().unwrap()).unwrap()
}

fn stream_fixture(code: &str) -> ProviderTransport {
    let python = std::env::var("COFAI_TEST_PYTHON").unwrap_or_else(|_| "python".into());
    ProviderTransport::spawn_claude_stream(Path::new(&python), &["-u".into(), "-c".into(), code.into()],
        &std::env::current_dir().unwrap(), ProviderOptions::default()).unwrap()
}

#[test]
fn stream_routes_controls_and_requires_explicit_permission_reply() {
    let code = r#"import json,sys
pending=[]
def send(m): print(json.dumps(m),flush=True)
for line in sys.stdin:
 m=json.loads(line)
 if m['type']=='control_request':
  pending.append(m)
  if len(pending)==2:
   send({'type':'control_request','request_id':'permission-1','request':{'subtype':'can_use_tool'}})
   for item in reversed(pending): send({'type':'control_response','response':{'subtype':'success','request_id':item['request_id'],'response':item['request']}})
 elif m['type']=='control_response': send({'type':'decision_seen','response':m['response']})
"#;
    let transport = Arc::new(stream_fixture(code));
    let one = Arc::clone(&transport);
    let two = Arc::clone(&transport);
    let a = std::thread::spawn(move || one.control_request(json!({"subtype":"one"}), Duration::from_secs(5)).unwrap());
    let b = std::thread::spawn(move || two.control_request(json!({"subtype":"two"}), Duration::from_secs(5)).unwrap());
    let first = a.join().unwrap();
    let second = b.join().unwrap();
    assert_eq!(first.message["response"]["response"]["subtype"], "one");
    assert_eq!(second.message["response"]["response"]["subtype"], "two");
    assert_eq!(first.after_event, 1);
    assert_eq!(second.after_event, 1);
    let permission = transport.next_event(Duration::from_secs(5)).unwrap().unwrap();
    assert_eq!(permission.message["request_id"], "permission-1");
    assert!(!transport.wait_for_events(first.after_event, Duration::from_millis(10)).unwrap());
    transport.send_stream_record(json!({"type":"control_response","response":{"request_id":"permission-1","decision":"deny"}})).unwrap();
    transport.acknowledge_event(permission.sequence).unwrap();
    let decision = transport.next_event(Duration::from_secs(5)).unwrap().unwrap();
    assert_eq!(decision.message["response"]["decision"], "deny");
    transport.acknowledge_event(decision.sequence).unwrap();
    assert!(transport.request("wrong", json!({}), Duration::from_secs(1)).is_err());
}

#[test]
fn malformed_stream_control_response_closes_connection() {
    let transport = stream_fixture("import json,sys,time; sys.stdin.readline(); print(json.dumps({'type':'control_response','response':{'request_id':[]}}),flush=True); time.sleep(10)");
    let error = transport.control_request(json!({"subtype":"initialize"}), Duration::from_secs(5)).unwrap_err();
    assert!(error.0.contains("control response id"));
    assert!(transport.send_stream_record(json!({"type":"user"})).is_err());
}

#[test]
fn stream_controls_cannot_be_sent_over_jsonrpc() {
    let transport = fixture("import time; time.sleep(30)");
    assert!(transport.control_request(json!({"subtype":"initialize"}), Duration::from_secs(1)).is_err());
    assert!(transport.send_stream_record(json!({"type":"user"})).is_err());
}

#[test]
fn routes_out_of_order_responses_and_explicit_provider_reply() {
    let code = r#"import json,sys
pending=[]
def send(m): print(json.dumps(m),flush=True)
for line in sys.stdin:
 m=json.loads(line)
 if m.get('method')=='request':
  pending.append(m)
  if len(pending)==2:
   send({'jsonrpc':'2.0','method':'notice','params':{'source':'fixture'}})
   for item in reversed(pending): send({'jsonrpc':'2.0','id':item['id'],'result':item['params']})
   send({'jsonrpc':'2.0','id':'provider-request','method':'approval','params':{}})
 elif m.get('id')=='provider-request': send({'jsonrpc':'2.0','method':'reply-seen','params':m['result']})
"#;
    let transport = Arc::new(fixture(code));
    let first = Arc::clone(&transport);
    let second = Arc::clone(&transport);
    let a = std::thread::spawn(move || first.request("request", json!({"who":"one"}), Duration::from_secs(5)).unwrap());
    let b = std::thread::spawn(move || second.request("request", json!({"who":"two"}), Duration::from_secs(5)).unwrap());
    let first = a.join().unwrap();
    let second = b.join().unwrap();
    assert_eq!(first.message["result"]["who"], "one");
    assert_eq!(second.message["result"]["who"], "two");
    assert_eq!(first.after_event, 1);
    assert_eq!(second.after_event, 1);
    let notice = transport.next_event(Duration::from_secs(5)).unwrap().unwrap();
    assert_eq!(notice.message["method"], "notice");
    assert!(!transport.wait_for_events(first.after_event, Duration::from_millis(10)).unwrap());
    assert!(transport.acknowledge_event(notice.sequence + 1).is_err());
    assert!(transport.next_event(Duration::from_millis(10)).unwrap().is_none());
    transport.acknowledge_event(notice.sequence).unwrap();
    assert!(transport.wait_for_events(first.after_event, Duration::from_secs(1)).unwrap());
    let request = transport.next_event(Duration::from_secs(5)).unwrap().unwrap();
    assert_eq!(request.message["id"], "provider-request");
    transport.reply(request.message["id"].clone(), Ok(json!({"decision":"deny"}))).unwrap();
    transport.acknowledge_event(request.sequence).unwrap();
    let observed = transport.next_event(Duration::from_secs(5)).unwrap().unwrap();
    assert_eq!(observed.message["method"], "reply-seen");
    assert_eq!(observed.message["params"]["decision"], "deny");
    transport.acknowledge_event(observed.sequence).unwrap();
    transport.close();
}

#[test]
fn request_timeout_closes_provider_and_never_retries() {
    let transport = fixture("import sys,time; sys.stdin.readline(); time.sleep(30)");
    let error = transport.request("wait", json!({}), Duration::from_millis(100)).unwrap_err();
    assert!(error.0.contains("outcome may be unknown"));
    assert!(transport.request("again", json!({}), Duration::from_secs(1)).is_err());
    assert!(transport.next_event(Duration::from_millis(10)).is_err());
}

#[test]
fn oversized_event_disconnects_instead_of_truncating() {
    let transport = fixture("import sys; sys.stdout.write('x'*1048577+'\\n'); sys.stdout.flush()");
    let error = transport.next_event(Duration::from_secs(5)).unwrap_err();
    assert!(error.0.contains("oversized"));
    assert!(transport.notify("after", json!({})).is_err());
}

#[test]
fn diagnostic_classification_is_bounded_and_never_returns_stderr() {
    let transport = fixture("import sys,time; sys.stderr.write('HOME DIRE'); sys.stderr.flush(); time.sleep(.05); sys.stderr.write('CTORY unavailable token=topsecret\\n'); sys.stderr.flush()");
    assert!(transport.next_event(Duration::from_secs(5)).is_err());
    assert_eq!(transport.diagnostic_category(), "home");
}

#[test]
fn unread_event_bytes_are_bounded_even_below_event_count_limit() {
    let code = r#"import json,sys,time
sys.stdin.readline()
for i in range(6): print(json.dumps({'method':'update','params':{'payload':'x'*900000}}),flush=True)
time.sleep(10)
"#;
    let transport = fixture(code);
    let error = transport.request("work", json!({}), Duration::from_secs(5)).unwrap_err();
    assert!(error.0.contains("event capacity"));
    assert!(transport.next_event(Duration::from_secs(1)).is_err());
}

#[test]
fn blocked_pipe_write_is_not_reported_as_success_and_close_unblocks_it() {
    let transport = Arc::new(fixture("import time; time.sleep(30)"));
    let writer_transport = Arc::clone(&transport);
    let (started, ready) = std::sync::mpsc::channel();
    let writer = std::thread::spawn(move || {
        started.send(()).unwrap();
        writer_transport.notify("large", json!({"text":"x".repeat(900_000)}))
    });
    ready.recv_timeout(Duration::from_secs(2)).unwrap();
    std::thread::sleep(Duration::from_millis(200));
    assert!(!writer.is_finished(), "a blocked write must not be reported as successful");
    transport.close();
    assert!(writer.join().unwrap().is_err());
}

#[test]
fn child_environment_and_optional_envelope_are_isolated() {
    let python = std::env::var("COFAI_TEST_PYTHON").unwrap_or_else(|_| "python".into());
    let options = ProviderOptions {
        env_overrides: vec![("COFAI_TRANSPORT_FIXTURE".into(), "child-only".into())],
        jsonrpc: false,
    };
    let code = r#"import json,os,sys
m=json.loads(sys.stdin.readline())
print(json.dumps({'id':m['id'],'result':{'override':os.getenv('COFAI_TRANSPORT_FIXTURE'),'has_version':'jsonrpc' in m}}),flush=True)
sys.stdin.readline()
"#;
    let transport = ProviderTransport::spawn_with_options(Path::new(&python), &["-u".into(), "-c".into(), code.into()],
        &std::env::current_dir().unwrap(), options).unwrap();
    let response = transport.request("check", json!({}), Duration::from_secs(5)).unwrap();
    assert_eq!(response.message["result"]["override"], "child-only");
    assert_eq!(response.message["result"]["has_version"], false);
    assert_ne!(std::env::var("COFAI_TRANSPORT_FIXTURE").ok().as_deref(), Some("child-only"));
}

#[test]
fn optional_installed_opencode_acp_startup() {
    let Some(executable) = std::env::var_os("COFAI_OPENCODE_TEST") else { return };
    let unique = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
    let root = std::env::temp_dir().join(format!("cofai-rust-opencode-{}-{unique}", std::process::id()));
    std::fs::create_dir_all(&root).unwrap();
    let profile = root.join("profile");
    std::fs::create_dir_all(&profile).unwrap();
    let options = ProviderOptions {
        env_overrides: [("HOME", profile.clone()), ("USERPROFILE", profile.clone()),
            ("APPDATA", profile.join("appdata")), ("LOCALAPPDATA", profile.join("localappdata")),
            ("XDG_CONFIG_HOME", profile.join("config")), ("XDG_DATA_HOME", profile.join("data")),
            ("XDG_CACHE_HOME", profile.join("cache"))].into_iter()
            .map(|(key, value)| (key.into(), value.into_os_string())).collect(),
        jsonrpc: true,
    };
    let transport = ProviderTransport::spawn_with_options(Path::new(&executable), &["acp".into()], &root, options).unwrap();
    let init = transport.request("initialize", json!({"protocolVersion":1,"clientCapabilities":{},
        "clientInfo":{"name":"cof-ai","version":"0.1.0"}}), Duration::from_secs(30)).unwrap();
    assert_eq!(init.message["result"]["protocolVersion"], 1);
    let session = transport.request("session/new", json!({"cwd":root,"mcpServers":[]}), Duration::from_secs(30)).unwrap();
    assert!(session.message["result"]["sessionId"].as_str().is_some_and(|id| !id.is_empty()));
    transport.close();
    drop(transport);
    std::fs::remove_dir_all(root).unwrap();
}
