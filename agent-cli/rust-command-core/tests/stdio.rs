use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};

use serde_json::{json, Value};

#[cfg(windows)]
#[test]
fn experimental_input_is_session_scoped_reviewed_and_retains_pipe_result() {
    use std::time::{Duration, Instant};
    let mut child = Command::new(env!("CARGO_BIN_EXE_cofai-command-core"))
        .arg(std::env::current_dir().unwrap()).stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = child.stdin.take().unwrap();
    let mut output = BufReader::new(child.stdout.take().unwrap());
    let mut call = |method: &str, params: Value| -> Value {
        writeln!(input, "{}", json!({"id":1,"method":method,"params":params})).unwrap();
        input.flush().unwrap();
        let mut line = String::new(); output.read_line(&mut line).unwrap();
        serde_json::from_str(&line).unwrap()
    };
    assert_eq!(call("capabilities", json!({}))["result"]["input_proposal_versions"], json!([1]));
    assert!(call("session.open", json!({"session":"a"})).get("result").is_some());
    assert!(call("session.open", json!({"session":"b"})).get("result").is_some());
    let proposal = json!({"version":1,"argv":["python","-u","-c","import sys; print('ready',flush=True); s=sys.stdin.readline(); print('accepted' if s=='secret-line\\n' else 'bad',flush=True)"],
                          "cwd":".","timeout_ms":10000,"output_limit_bytes":4096});
    let id = call("experimental.command.propose_agent_with_input", json!({"session":"a","proposal":proposal}))["result"]["id"].as_u64().unwrap();
    assert_eq!(call("command.inspect", json!({"session":"a","proposal_id":id}))["result"]["input_pipe"], true);
    assert!(call("command.decide", json!({"session":"a","proposal_id":id,"allow":true})).get("result").is_some());
    assert!(call("command.start", json!({"session":"a","proposal_id":id})).get("error").is_some());
    assert!(call("experimental.command.start_with_input", json!({"session":"a","proposal_id":id})).get("result").is_some());
    let deadline = Instant::now() + Duration::from_secs(8);
    loop {
        let state = call("command.status", json!({"session":"a","proposal_id":id}));
        if state["result"]["state"] == "running" { break; }
        assert!(Instant::now() < deadline, "command failed to start: {state}");
        std::thread::sleep(Duration::from_millis(20));
    }
    for versioned in [false, true] {
        let mut params = json!({"session":"a","proposal_id":id,"input":"é".repeat(4097)});
        if versioned { params["version"] = json!(1); }
        assert!(call("experimental.input.propose", params.clone()).get("error").is_some());
        params["input"] = json!("é".repeat(4096));
        let bounded = call("experimental.input.propose", params)["result"]["input_id"].as_u64().unwrap();
        let input_args = json!({"session":"a","proposal_id":id,"input_id":bounded});
        assert_eq!(call("experimental.input.review", input_args.clone())["result"]["bytes"], 8192);
        assert_eq!(call("experimental.input.withdraw", input_args)["result"]["state"], "withdrawn");
    }
    let legacy = call("experimental.input.propose", json!({"session":"a","proposal_id":id,"input":"stale"}));
    assert!(legacy["result"].get("version").is_none());
    let stale = legacy["result"]["input_id"].as_u64().unwrap();
    assert!(call("permissions.set", json!({"session":"a","mode":"user-only"})).get("result").is_some());
    assert_eq!(call("experimental.input.status", json!({"session":"a","proposal_id":id,"input_id":stale}))["result"]["state"], "invalidated");
    let denied = call("experimental.input.propose", json!({"session":"a","proposal_id":id,"input":"denied"}));
    assert_eq!(denied["result"]["state"], "denied");
    assert!(call("permissions.set", json!({"session":"a","mode":"ask"})).get("result").is_some());
    let withdrawn = call("experimental.input.propose", json!({"session":"a","proposal_id":id,"input":"withdraw"}))["result"]["input_id"].as_u64().unwrap();
    let withdraw_args = json!({"session":"a","proposal_id":id,"input_id":withdrawn});
    assert_eq!(call("experimental.input.withdraw", withdraw_args.clone())["result"]["state"], "withdrawn");
    assert!(call("experimental.input.send", withdraw_args).get("error").is_some());
    let before_invalid = call("audit.list", json!({"session":"a"}))["result"]["events"].as_array().unwrap().len();
    for invalid in [json!({"version":2,"session":"a","proposal_id":id,"input":"bad"}),
                    json!({"version":true,"session":"a","proposal_id":id,"input":"bad"}),
                    json!({"version":1,"session":"a","proposal_id":id,"input":"bad","extra":true}),
                    json!({"session":"a","proposal_id":id,"input":"bad","extra":true})] {
        assert!(call("experimental.input.propose", invalid).get("error").is_some());
    }
    assert_eq!(call("audit.list", json!({"session":"a"}))["result"]["events"].as_array().unwrap().len(), before_invalid);
    assert!(call("experimental.input.propose", json!({"version":1,"session":"b","proposal_id":id,"input":"wrong-owner"})).get("error").is_some());
    let request = call("experimental.input.propose", json!({"version":1,"session":"a","proposal_id":id,"input":"secret-line\n"}));
    assert_eq!(request["result"]["version"], 1);
    assert_eq!(request["result"]["state"], "pending");
    let input_id = request["result"]["input_id"].as_u64().unwrap();
    let args = json!({"session":"a","proposal_id":id,"input_id":input_id});
    assert!(call("experimental.input.review", json!({"session":"b","proposal_id":id,"input_id":input_id})).get("error").is_some());
    assert_eq!(call("experimental.input.review", args.clone())["result"]["escaped"], "secret-line\\n");
    assert!(call("experimental.input.send", args.clone()).get("error").is_some());
    assert!(call("experimental.input.decide", json!({"session":"a","proposal_id":id,"input_id":input_id,"allow":true})).get("result").is_some());
    assert_eq!(call("experimental.input.send", args.clone())["result"]["state"], "queued");
    loop {
        let state = call("experimental.input.status", args.clone());
        if state["result"]["state"] == "pipe_written" { break; }
        assert!(Instant::now() < deadline, "input was not delivered: {state}");
        std::thread::sleep(Duration::from_millis(20));
    }
    loop {
        let state = call("command.status", json!({"session":"a","proposal_id":id}));
        if state["result"]["state"] == "finished" { assert_eq!(state["result"]["outcome"]["kind"], "exited"); break; }
        assert!(Instant::now() < deadline, "command did not exit: {state}");
        std::thread::sleep(Duration::from_millis(20));
    }
    assert_eq!(call("experimental.input.status", args.clone())["result"]["state"], "pipe_written");
    let output = call("command.output", json!({"session":"a","proposal_id":id,"stream":"stdout","offset":0,"limit":4096}));
    let bytes: Vec<u8> = output["result"]["bytes"].as_array().unwrap().iter().map(|v| v.as_u64().unwrap() as u8).collect();
    assert!(String::from_utf8(bytes).unwrap().contains("accepted"));
    assert!(!call("audit.list", json!({"session":"a"})).to_string().contains("secret-line"));
    assert!(call("experimental.input.acknowledge", args.clone()).get("result").is_some());
    assert!(call("experimental.input.status", args).get("error").is_some());
    let waiting = json!({"version":1,"argv":["python","-u","-c","import time; time.sleep(10)"],
                          "cwd":".","timeout_ms":15000,"output_limit_bytes":4096});
    let plain = call("command.propose_agent", json!({"session":"a","proposal":waiting}))["result"]["id"].as_u64().unwrap();
    assert!(call("command.decide", json!({"session":"a","proposal_id":plain,"allow":true})).get("result").is_some());
    assert!(call("experimental.command.start_with_input", json!({"session":"a","proposal_id":plain})).get("error").is_some());
    assert_eq!(call("command.inspect", json!({"session":"a","proposal_id":plain}))["result"]["input_pipe"], false);
    assert!(call("command.withdraw", json!({"session":"a","proposal_id":plain})).get("result").is_some());
    let waiting = json!({"version":1,"argv":["python","-u","-c","import time; time.sleep(10)"],
                          "cwd":".","timeout_ms":15000,"output_limit_bytes":4096});
    let run = call("experimental.command.propose_agent_with_input", json!({"session":"a","proposal":waiting}))["result"]["id"].as_u64().unwrap();
    assert!(call("command.decide", json!({"session":"a","proposal_id":run,"allow":true})).get("result").is_some());
    assert!(call("experimental.command.start_with_input", json!({"session":"a","proposal_id":run})).get("result").is_some());
    let deadline = Instant::now() + Duration::from_secs(8);
    loop {
        let state = call("command.status", json!({"session":"a","proposal_id":run}));
        if state["result"]["state"] == "running" { break; }
        assert!(Instant::now() < deadline, "command failed to start: {state}");
        std::thread::sleep(Duration::from_millis(20));
    }
    let pending = call("experimental.input.propose", json!({"session":"a","proposal_id":run,"input":"unsent"}))["result"]["input_id"].as_u64().unwrap();
    assert!(call("command.cancel", json!({"session":"a","proposal_id":run})).get("result").is_some());
    assert_eq!(call("experimental.input.status", json!({"session":"a","proposal_id":run,"input_id":pending}))["result"]["state"], "invalidated");
    assert!(call("experimental.input.decide", json!({"session":"a","proposal_id":run,"input_id":pending,"allow":true})).get("error").is_some());
    loop {
        let state = call("command.status", json!({"session":"a","proposal_id":run}));
        if state["result"]["state"] == "finished" { break; }
        assert!(Instant::now() < deadline, "command did not cancel: {state}");
        std::thread::sleep(Duration::from_millis(20));
    }
    drop(call); drop(input); assert!(child.wait().unwrap().success());
}

#[test]
fn real_stdio_keeps_agent_permissions_and_audits_separate() {
    let mut child = Command::new(env!("CARGO_BIN_EXE_cofai-command-core"))
        .arg(std::env::current_dir().unwrap())
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = child.stdin.take().unwrap();
    let mut output = BufReader::new(child.stdout.take().unwrap());
    let mut next = 0_u64;
    let mut call = |op: &str, params: Value| -> Value {
        next += 1;
        writeln!(input, "{}", json!({"id":next,"method":op,"params":params})).unwrap();
        input.flush().unwrap();
        let mut line = String::new();
        output.read_line(&mut line).unwrap();
        let response: Value = serde_json::from_str(&line).unwrap();
        assert_eq!(response["id"], next);
        response
    };
    assert_eq!(call("capabilities", json!({}))["result"]["command_execution"], cfg!(windows));
    assert_eq!(call("session.open", json!({"session":"engineer"}))["result"]["mode"], "ask");
    assert!(call("session.open", json!({"session":"reviewer"})).get("result").is_some());
    assert!(call("permissions.set", json!({"session":"reviewer","mode":"automatic"})).get("result").is_some());
    assert_eq!(call("permissions.get", json!({"session":"engineer"}))["result"]["mode"], "ask");
    let proposal = json!({"version":1,"argv":["python","private argument"],"cwd":".",
                          "timeout_ms":10000,"output_limit_bytes":4096});
    let submitted = call("command.propose_agent", json!({"session":"engineer","proposal":proposal}));
    assert_eq!(submitted["result"]["status"], "pending");
    let id = submitted["result"]["id"].as_u64().unwrap();
    assert!(call("command.inspect", json!({"session":"reviewer","proposal_id":id})).get("error").is_some());
    assert!(call("command.decide", json!({"session":"reviewer","proposal_id":id,"allow":true})).get("error").is_some());
    assert!(call("command.decide", json!({"session":"engineer","proposal_id":id,"allow":true})).get("result").is_some());
    assert_eq!(call("command.inspect", json!({"session":"engineer","proposal_id":id}))["result"]["status"], "approved");
    let audit = call("audit.list", json!({"session":"engineer"}));
    assert!(!audit.to_string().contains("private argument"));
    let v2 = json!({"version":2,"argv":["python"],"cwd":".","timeout_ms":10000,"output_limit_bytes":4096,
                    "env":[{"name":"COFAI_TOKEN_TEST","value":"secret-value-91"}]});
    let proposal = call("command.propose_agent", json!({"session":"engineer","proposal":v2}));
    assert!(!proposal.to_string().contains("secret-value-91"));
    let env_id = proposal["result"]["id"].as_u64().unwrap();
    let inspected = call("command.inspect", json!({"session":"engineer","proposal_id":env_id}));
    assert_eq!(inspected["result"]["env_names"], json!(["COFAI_TOKEN_TEST"]));
    assert!(!inspected.to_string().contains("secret-value-91"));
    let audit = call("audit.list", json!({"session":"engineer"}));
    assert!(!audit.to_string().contains("secret-value-91"));
    assert!(call("command.execute", json!({"session":"engineer","proposal_id":id})).get("error").is_some());
    assert!(call("session.close", json!({"session":"engineer"})).get("result").is_some());
    assert!(call("session.open", json!({"session":"engineer"})).get("result").is_some());
    assert!(call("command.inspect", json!({"session":"engineer","proposal_id":id})).get("error").is_some());
    drop(call);
    drop(input);
    assert!(child.wait().unwrap().success());
}

#[test]
fn oversized_stdio_record_is_rejected_and_connection_closes() {
    let mut child = Command::new(env!("CARGO_BIN_EXE_cofai-command-core"))
        .arg(std::env::current_dir().unwrap())
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = child.stdin.take().unwrap();
    input.write_all(&vec![b'x'; 1_048_577]).unwrap();
    drop(input);
    let mut output = BufReader::new(child.stdout.take().unwrap());
    let mut line = String::new();
    output.read_line(&mut line).unwrap();
    let response: Value = serde_json::from_str(&line).unwrap();
    assert_eq!(response["error"]["message"], "invalid or oversized input");
    assert!(child.wait().unwrap().success());
}

#[cfg(windows)]
#[test]
fn role_store_stdio_is_workspace_scoped_and_serializes_process_updates() {
    use std::path::Path;
    use std::time::{SystemTime, UNIX_EPOCH};
    fn start(root: &Path) -> (std::process::Child, std::process::ChildStdin, BufReader<std::process::ChildStdout>) {
        let mut child = Command::new(env!("CARGO_BIN_EXE_cofai-command-core")).arg(root)
            .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
        let input = child.stdin.take().unwrap();
        let output = BufReader::new(child.stdout.take().unwrap());
        (child, input, output)
    }
    fn call(input: &mut std::process::ChildStdin, output: &mut BufReader<std::process::ChildStdout>, method: &str, params: Value) -> Value {
        writeln!(input, "{}", json!({"id":1,"method":method,"params":params})).unwrap();
        input.flush().unwrap();
        let mut line = String::new();
        output.read_line(&mut line).unwrap();
        serde_json::from_str(&line).unwrap()
    }
    let id = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
    let root = std::env::temp_dir().join(format!("cofai-roles-stdio-{}-{id}", std::process::id()));
    std::fs::create_dir(&root).unwrap();
    let (mut first, mut first_input, mut first_output) = start(&root);
    let (mut second, mut second_input, mut second_output) = start(&root);
    assert_eq!(call(&mut first_input, &mut first_output, "capabilities", json!({}))["result"]["role_versions"], json!([1]));
    assert_eq!(call(&mut first_input, &mut first_output, "role.list", json!({}))["result"]["roles"], json!([]));
    assert!(!root.join(".cofai").exists());
    let role = json!({"version":1,"name":"engineer","title":"Engineer","mission":"Build",
                      "behavior":"","boundaries":"","instructions":""});
    let created = call(&mut first_input, &mut first_output, "role.create", json!({"role": role}));
    assert_eq!(created["result"]["role"]["recommended_mode"], "ask");
    let set_mode = call(&mut first_input, &mut first_output, "role.set", json!({"name":"engineer","field":"recommended_mode","value":"automatic"}));
    assert_eq!(set_mode["result"]["role"]["recommended_mode"], "automatic");
    assert!(call(&mut first_input, &mut first_output, "role.set", json!({"name":"engineer","field":"recommended_mode","value":"invalid"})).get("error").is_some());
    let first_thread = std::thread::spawn(move || {
        let result = call(&mut first_input, &mut first_output, "role.set", json!({"name":"engineer","field":"behavior","value":"careful"}));
        (result, first_input, first_output)
    });
    let second_thread = std::thread::spawn(move || {
        let result = call(&mut second_input, &mut second_output, "role.set", json!({"name":"engineer","field":"boundaries","value":"workspace"}));
        (result, second_input, second_output)
    });
    let (left, mut first_input, mut first_output) = first_thread.join().unwrap();
    let (right, second_input, _second_output) = second_thread.join().unwrap();
    assert!(left.get("result").is_some());
    assert!(right.get("result").is_some());
    let got = call(&mut first_input, &mut first_output, "role.get", json!({"name":"engineer"}));
    assert_eq!(got["result"]["role"]["behavior"], "careful");
    assert_eq!(got["result"]["role"]["boundaries"], "workspace");
    assert!(call(&mut first_input, &mut first_output, "role.remove", json!({"name":"engineer"})).get("result").is_some());
    drop(first_input);
    drop(second_input);
    assert!(first.wait().unwrap().success());
    assert!(second.wait().unwrap().success());
    std::fs::remove_dir(root.join(".cofai").join("roles")).unwrap();
    std::fs::remove_dir(root.join(".cofai")).unwrap();
    std::fs::remove_dir(root).unwrap();
}
