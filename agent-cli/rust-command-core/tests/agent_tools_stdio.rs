use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};
use serde_json::{json, Value};

#[test]
fn agent_tool_stdio_reservations_are_scoped_bounded_and_not_command_permissions() {
    let mut child = Command::new(env!("CARGO_BIN_EXE_cofai-command-core"))
        .arg(std::env::current_dir().unwrap()).stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    let mut input = child.stdin.take().unwrap();
    let mut output = BufReader::new(child.stdout.take().unwrap());
    let mut call = |method: &str, params: Value| -> Value {
        writeln!(input, "{}", json!({"id":1,"method":method,"params":params})).unwrap(); input.flush().unwrap();
        let mut line = String::new(); output.read_line(&mut line).unwrap(); serde_json::from_str(&line).unwrap()
    };
    assert_eq!(call("capabilities",json!({}))["result"]["agent_tool_versions"],json!([1]));
    assert_eq!(call("agent_tool.register",json!({"name":"review","target":"child-uuid-1","instructions":"Inspect only",
        "max_calls_per_run":1}))["result"]["permission_granted"],false);
    assert!(call("agent_tool.grant",json!({"parent":"parent-uuid-1","tool":"review"})).get("result").is_some());
    assert_eq!(call("agent_tool.list",json!({"parent":"other-parent"}))["result"]["tools"],json!([]));
    let run=call("agent_tool.run_start",json!({"parent":"parent-uuid-1"}))["result"]["run_id"].clone();
    let reserved=call("agent_tool.reserve",json!({"run_id":run,"tool":"review","input":"The parser"}));
    assert_eq!(reserved["result"]["prompt"],"Inspect only\n\nTask input:\nThe parser");
    assert_eq!(reserved["result"]["sent"],false);
    assert!(call("agent_tool.reserve",json!({"run_id":run,"tool":"review","input":"The parser"})).get("error").is_some());
    call("agent_tool.run_end",json!({"run_id":run}));
    let finished=call("agent_tool.finish",json!({"call_id":reserved["result"]["call_id"],"status":"success","result":"observed response"}));
    assert_eq!(finished["result"]["deliver"],false); assert!(finished["result"]["result"].is_null());
    assert!(call("permissions.get",json!({"session":"parent-uuid-1"})).get("error").is_some());
    drop(input); assert!(child.wait().unwrap().success());
}
