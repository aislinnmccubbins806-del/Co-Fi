use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};
use serde_json::{json, Value};

#[test]
fn api_validation_and_missing_key_do_not_start_network_or_echo_secrets() {
    let mut child = Command::new(env!("CARGO_BIN_EXE_cofai-command-core"))
        .arg(std::env::current_dir().unwrap()).env_remove("COFAI_TEST_ABSENT_API_KEY")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = child.stdin.take().unwrap();
    let mut output = BufReader::new(child.stdout.take().unwrap());
    let mut call = |method: &str, params: Value| -> Value {
        writeln!(input, "{}", json!({"id":1,"method":method,"params":params})).unwrap();
        input.flush().unwrap();
        let mut line = String::new(); output.read_line(&mut line).unwrap();
        serde_json::from_str(&line).unwrap()
    };
    assert_eq!(call("capabilities", json!({}))["result"]["api_request_versions"],
        if cfg!(windows) { json!([1]) } else { json!([]) });
    let mut proposal = json!({"endpoint":"https://api.free.ai/v1/chat/","method":"POST",
        "key_env":"COFAI_TEST_ABSENT_API_KEY","payload":{"messages":[],"model":"qwen7b"}});
    let validated = call("api.validate", proposal.clone());
    assert_eq!(validated["result"]["network_started"], false);
    assert_eq!(validated["result"]["valid"], true);
    let no_origin = call("api.request", proposal.clone());
    assert_eq!(no_origin["error"]["message"], "API requests require explicit user origin");
    proposal["origin"] = json!("user");
    let missing = call("api.request", proposal.clone());
    assert_eq!(missing["error"]["message"], if cfg!(windows) {
        "API key environment variable is missing or unreadable"
    } else { "API HTTP transport currently requires Windows" });
    proposal["endpoint"] = json!("https://api.free.ai/v1/chat/?secret=SHOULD-NOT-ECHO");
    let invalid = call("api.validate", proposal);
    assert!(invalid.get("error").is_some());
    assert!(!invalid.to_string().contains("SHOULD-NOT-ECHO"));
    drop(input);
    assert!(child.wait().unwrap().success());
}
