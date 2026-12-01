use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};
use serde_json::{json, Value};

#[test]
fn imports_report_without_opening_a_session_or_granting_permissions() {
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
    assert_eq!(call("capabilities", json!({}))["result"]["verification_report_versions"], json!([1]));
    let report = json!({"version":1,"check":"acp_startup","provider":"kiro","scope":"local_process",
        "profile_lookup":"available","model_prompt_sent":false,"steps":[
        {"name":"process_start","status":"passed"},{"name":"initialize","status":"passed"},
        {"name":"session_new","status":"passed"},{"name":"cleanup","status":"passed"}]});
    let result = call("verification.inspect", json!({"report":report}));
    assert_eq!(result["result"]["evidence"], "imported_report");
    assert_eq!(result["result"]["startup_status"], "passed");
    assert!(call("verification.inspect", json!({"report":report,"command":"not executed"})).get("error").is_some());
    assert!(call("permissions.get", json!({"session":"kiro"})).get("error").is_some());
    drop(input);
    assert!(child.wait().unwrap().success());
}
