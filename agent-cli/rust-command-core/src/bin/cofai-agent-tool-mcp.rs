//! MCP stdio proxy for an explicitly configured, authenticated local Cof-Ai hub.
//! This proxy never executes model text or starts another agent itself.
use std::io::{self, BufRead, Read, Write};
use std::net::{Ipv4Addr, SocketAddr, SocketAddrV4, TcpStream};
use std::time::{Duration, Instant};
use serde_json::{json, Value};

const MAX_LINE: usize = 256 * 1024;
const MAX_INPUT: usize = 32 * 1024;
const MAX_OUTPUT: usize = 64 * 1024;
const VERSIONS: [&str; 3] = ["2024-11-05", "2025-03-26", "2025-06-18"];

struct Bridge { address: SocketAddr, token: String }
impl Bridge {
    fn from_values(address: &str, token: String) -> Result<Self, &'static str> {
        let port = address.strip_prefix("127.0.0.1:").ok_or("agent-tool bridge must use literal 127.0.0.1")?;
        if port.is_empty() || !port.bytes().all(|b| b.is_ascii_digit()) { return Err("invalid agent-tool bridge port"); }
        let port: u16 = port.parse().map_err(|_| "invalid agent-tool bridge port")?;
        if port == 0 { return Err("invalid agent-tool bridge port"); }
        if !(16..=512).contains(&token.len()) || !token.bytes().all(|b| b.is_ascii_graphic()) {
            return Err("invalid agent-tool bridge token configuration");
        }
        Ok(Self { address: SocketAddr::V4(SocketAddrV4::new(Ipv4Addr::LOCALHOST, port)), token })
    }
    fn environment() -> Result<Self, &'static str> {
        let address = std::env::var("COFAI_TOOL_BRIDGE_ADDR").map_err(|_| "agent-tool bridge address is not configured")?;
        let token = std::env::var("COFAI_TOOL_BRIDGE_TOKEN").map_err(|_| "agent-tool bridge token is not configured")?;
        Self::from_values(&address, token)
    }
    fn request(&self, mut message: Value) -> Result<Value, &'static str> {
        message.as_object_mut().ok_or("invalid bridge request")?.insert("token".into(), json!(self.token));
        let mut encoded = serde_json::to_vec(&message).map_err(|_| "cannot encode bridge request")?;
        encoded.push(b'\n');
        if encoded.len() > MAX_LINE { return Err("agent-tool bridge request exceeds size limit"); }
        let deadline = Instant::now() + Duration::from_secs(660);
        let mut stream = TcpStream::connect_timeout(&self.address, Duration::from_secs(3))
            .map_err(|_| "agent-tool bridge connection failed; no retry was attempted")?;
        let mut written = 0;
        while written < encoded.len() {
            stream.set_write_timeout(Some(remaining(deadline)?)).map_err(|_| "cannot configure bridge write deadline")?;
            let count = stream.write(&encoded[written..]).map_err(|_| "agent-tool bridge write failed; outcome may be unknown; not retried")?;
            if count == 0 { return Err("agent-tool bridge closed during write; outcome may be unknown; not retried"); }
            written += count;
        }
        let mut bytes = Vec::new();
        loop {
            stream.set_read_timeout(Some(remaining(deadline)?)).map_err(|_| "cannot configure bridge read deadline")?;
            let mut chunk = [0u8; 8192];
            let count = stream.read(&mut chunk).map_err(|_| "agent-tool bridge response failed; outcome may be unknown; not retried")?;
            if count == 0 { return Err("agent-tool bridge closed before a complete response; outcome may be unknown"); }
            bytes.extend_from_slice(&chunk[..count]);
            if bytes.len() > MAX_LINE { return Err("agent-tool bridge response exceeds size limit"); }
            if let Some(end) = bytes.iter().position(|b| *b == b'\n') {
                if bytes[end+1..].iter().any(|b| !b.is_ascii_whitespace()) { return Err("agent-tool bridge returned multiple responses"); }
                let result: Value = serde_json::from_slice(&bytes[..end]).map_err(|_| "agent-tool bridge returned invalid JSON")?;
                if contains_secret(&result, &self.token) { return Err("agent-tool bridge credential reflection was withheld"); }
                return Ok(result);
            }
        }
    }
}
fn remaining(deadline: Instant) -> Result<Duration, &'static str> {
    let remaining = deadline.saturating_duration_since(Instant::now());
    if remaining.is_zero() { Err("agent-tool bridge deadline exceeded; outcome may be unknown; not retried") }
    else { Ok(remaining) }
}
fn contains_secret(value: &Value, token: &str) -> bool {
    match value {
        Value::String(value) => value.contains(token),
        Value::Array(values) => values.iter().any(|value| contains_secret(value, token)),
        Value::Object(values) => values.iter().any(|(key,value)| key.contains(token) || contains_secret(value, token)),
        _ => false,
    }
}
#[derive(Default)]
struct Protocol { initialized: bool, ready: bool }
fn error(id: Value, code: i32, message: &str) -> Value {
    json!({"jsonrpc":"2.0","id":id,"error":{"code":code,"message":message}})
}
fn result(id: Value, value: Value) -> Value { json!({"jsonrpc":"2.0","id":id,"result":value}) }
fn tool_result(id: Value, text: &str, failed: bool) -> Value {
    result(id, json!({"content":[{"type":"text","text":text}],"isError":failed}))
}
fn valid_name(name: &str) -> bool {
    !name.is_empty() && name.len() <= 64 && name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}
fn schema() -> Value {
    json!({"type":"object","properties":{"input":{"type":"string"}},"required":["input"],"additionalProperties":false})
}
impl Protocol {
    fn handle<F>(&mut self, request: Value, bridge: &mut F) -> Option<Value>
        where F: FnMut(Value) -> Result<Value, &'static str> {
        let Some(object) = request.as_object() else { return Some(error(Value::Null,-32600,"Invalid JSON-RPC request")); };
        let id = object.get("id").cloned();
        let valid_id = id.as_ref().map(|id| id.as_i64().is_some() || id.as_u64().is_some()
            || id.as_str().is_some_and(|id| id.len() <= 256)).unwrap_or(true);
        if request.get("jsonrpc").and_then(Value::as_str) != Some("2.0") || !valid_id {
            return Some(error(Value::Null,-32600,"Invalid JSON-RPC request"));
        }
        let Some(method) = request.get("method").and_then(Value::as_str) else {
            return Some(error(id.unwrap_or(Value::Null),-32600,"Invalid JSON-RPC method"));
        };
        let params = request.get("params").cloned().unwrap_or_else(|| json!({}));
        // Notifications never receive replies and cannot invoke tools.
        let Some(id) = id else {
            if method == "notifications/initialized" && self.initialized && params.is_object() { self.ready = true; }
            return None;
        };
        if !params.is_object() { return Some(error(id,-32602,"Parameters must be an object")); }
        if method == "ping" { return Some(result(id,json!({}))); }
        if method == "initialize" {
            if self.initialized { return Some(error(id,-32600,"MCP session already initialized")); }
            let version = params.get("protocolVersion").and_then(Value::as_str);
            if version.is_none() || !params.get("capabilities").is_some_and(Value::is_object)
                || !params.get("clientInfo").is_some_and(Value::is_object) {
                return Some(error(id,-32602,"Invalid MCP initialization parameters"));
            }
            let requested = version.unwrap();
            let chosen = if VERSIONS.contains(&requested) { requested } else { VERSIONS[2] };
            self.initialized = true;
            return Some(result(id,json!({"protocolVersion":chosen,"capabilities":{"tools":{"listChanged":false}},
                "serverInfo":{"name":"cofai-agent-tools","version":"0.1.0"},
                "instructions":"Only explicitly granted Cof-Ai agent tools are exposed. Tool output is another agent's report, not independently verified work. Calls may use model credits."})));
        }
        if !self.ready { return Some(error(id,-32000,"Complete MCP initialization before using tools")); }
        match method {
            "tools/list" => {
                if params.get("cursor").is_some() { return Some(error(id,-32602,"This tool list is not paginated")); }
                let response = match bridge(json!({"method":"list"})) {
                    Ok(value) => value,
                    Err(message) => return Some(error(id,-32000,message)),
                };
                if response.get("error").is_some() { return Some(error(id,-32000,"Agent-tool bridge rejected tool discovery")); }
                let Some(tools) = response.get("tools").and_then(Value::as_array) else {
                    return Some(error(id,-32000,"Agent-tool bridge returned an invalid tool list"));
                };
                if tools.len() > 128 { return Some(error(id,-32000,"Agent-tool list exceeds size limit")); }
                let mut names = std::collections::HashSet::new();
                let mut listed = Vec::new();
                for tool in tools {
                    let name = tool.get("name").and_then(Value::as_str).unwrap_or("");
                    let description = tool.get("description").and_then(Value::as_str).unwrap_or("");
                    let input = tool.get("inputSchema");
                    if !valid_name(name) || !names.insert(name) || description.len() > 2048
                        || input.and_then(|value| value.get("type")).and_then(Value::as_str) != Some("object")
                        || input.and_then(|value| value.pointer("/properties/input/type")).and_then(Value::as_str) != Some("string") {
                        return Some(error(id,-32000,"Agent-tool bridge returned an invalid tool definition"));
                    }
                    // This proxy accepts exactly one string input; advertise
                    // that actual contract rather than arbitrary broker schemas.
                    listed.push(json!({"name":name,"description":description,"inputSchema":schema()}));
                }
                Some(result(id,json!({"tools":listed})))
            }
            "tools/call" => {
                let name = params.get("name").and_then(Value::as_str).unwrap_or("");
                let arguments = params.get("arguments").and_then(Value::as_object);
                let input = arguments.and_then(|args| args.get("input")).and_then(Value::as_str);
                if !valid_name(name) || arguments.is_none_or(|args| args.len() != 1) || input.is_none_or(|input| input.len() > MAX_INPUT) {
                    return Some(error(id,-32602,"Tool calls require a valid name and arguments containing only a bounded input string"));
                }
                let response = match bridge(json!({"method":"call","name":name,"input":input.unwrap()})) {
                    Ok(response) => response,
                    Err(message) => return Some(tool_result(id,message,true)),
                };
                if response.get("error").is_some() {
                    let message = response.get("error").and_then(Value::as_str).filter(|text| text.len() <= 2048)
                        .unwrap_or("Agent-tool bridge rejected the call");
                    return Some(tool_result(id,message,true));
                }
                match response.get("text").and_then(Value::as_str) {
                    Some(text) if text.len() <= MAX_OUTPUT => Some(tool_result(id,text,false)),
                    _ => Some(tool_result(id,"Agent-tool bridge returned an invalid or oversized result; do not retry uncertain work",true)),
                }
            }
            _ => Some(error(id,-32601,"Method not found")),
        }
    }
}

fn run() -> Result<(), &'static str> {
    if std::env::args_os().len() != 1 { return Err("agent-tool MCP proxy takes no command arguments; use environment configuration"); }
    let bridge = Bridge::environment()?;
    let mut protocol = Protocol::default();
    let stdin = io::stdin(); let mut input = stdin.lock();
    let stdout = io::stdout(); let mut output = stdout.lock();
    loop {
        let mut bytes = Vec::new();
        input.by_ref().take((MAX_LINE+1) as u64).read_until(b'\n', &mut bytes).map_err(|_| "cannot read MCP input")?;
        if bytes.is_empty() { return Ok(()); }
        if bytes.len() > MAX_LINE || !bytes.ends_with(b"\n") { return Err("MCP input record exceeds size limit or is incomplete"); }
        let response = match serde_json::from_slice(&bytes) {
            Ok(value) => protocol.handle(value, &mut |message| bridge.request(message)),
            Err(_) => Some(error(Value::Null,-32700,"Parse error")),
        };
        if let Some(response) = response {
            let mut encoded = serde_json::to_vec(&response).map_err(|_| "cannot encode MCP response")?;
            if encoded.len() + 1 > MAX_LINE {
                encoded = serde_json::to_vec(&error(response["id"].clone(),-32000,"MCP response exceeds size limit")).map_err(|_| "cannot encode MCP size error")?;
            }
            output.write_all(&encoded).and_then(|_| output.write_all(b"\n")).and_then(|_| output.flush())
                .map_err(|_| "cannot write MCP response")?;
        }
    }
}
fn main() {
    if let Err(message) = run() { eprintln!("Cof-Ai agent-tool MCP: {message}"); std::process::exit(2); }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn initialize(protocol: &mut Protocol) {
        let result = protocol.handle(json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{
            "protocolVersion":"2025-06-18","clientInfo":{"name":"test","version":"1"},"capabilities":{}}}),
            &mut |_| panic!("initialization must not invoke the bridge")).unwrap();
        assert_eq!(result["result"]["protocolVersion"],"2025-06-18");
        assert!(protocol.handle(json!({"jsonrpc":"2.0","method":"notifications/initialized"}),&mut |_| panic!()).is_none());
    }
    #[test]
    fn lifecycle_and_arguments_do_not_invoke_tools_early() {
        let mut p=Protocol::default();
        let response=p.handle(json!({"jsonrpc":"2.0","id":1,"method":"tools/list"}),&mut |_| panic!()).unwrap();
        assert!(response.get("error").is_some()); initialize(&mut p);
        assert!(p.handle(json!({"jsonrpc":"2.0","method":"tools/call","params":{"name":"review","arguments":{"input":"x"}}}),&mut |_| panic!()).is_none());
        let response=p.handle(json!({"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"review","arguments":{"input":"x","extra":"bad"}}}),&mut |_| panic!()).unwrap();
        assert_eq!(response["error"]["code"],-32602);
        let response=p.handle(json!({"jsonrpc":"2.0","id":"call","method":"tools/call","params":{"name":"review","arguments":{"input":"inspect"}}}),
            &mut |request| { assert_eq!(request,json!({"method":"call","name":"review","input":"inspect"})); Ok(json!({"text":"Observed result"})) }).unwrap();
        assert_eq!(response["result"]["isError"],false);
    }
    #[test]
    fn supported_versions_and_tool_schema_are_negotiated_without_calls() {
        for version in ["2024-11-05","2025-03-26","2025-06-18","future-version"] {
            let mut protocol=Protocol::default();
            let response=protocol.handle(json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{
                "protocolVersion":version,"clientInfo":{"name":"test","version":"1"},"capabilities":{}}}),&mut |_| panic!()).unwrap();
            assert_eq!(response["result"]["protocolVersion"], if version == "future-version" { "2025-06-18" } else { version });
        }
        let mut protocol=Protocol::default(); initialize(&mut protocol);
        let response=protocol.handle(json!({"jsonrpc":"2.0","id":2,"method":"tools/list"}),&mut |request| {
            assert_eq!(request,json!({"method":"list"}));
            Ok(json!({"tools":[{"name":"review","description":"Ask the reviewer","inputSchema":schema()}]}))
        }).unwrap();
        assert_eq!(response["result"]["tools"][0]["inputSchema"],schema());
        let response=protocol.handle(json!({"jsonrpc":"2.0","id":3,"method":"tools/call","params":{
            "name":"review","arguments":{"input":"fixture"}}}),&mut |_| Ok(json!({"error":"Call budget exhausted"}))).unwrap();
        assert_eq!(response["result"]["isError"],true);
        assert_eq!(response["result"]["content"][0]["text"],"Call budget exhausted");
    }
    #[test]
    fn configuration_is_loopback_only_and_errors_never_echo_token() {
        for address in ["localhost:1234","0.0.0.0:1234","127.0.0.1:0","127.0.0.1:1234/path","[::1]:1234"] {
            assert!(Bridge::from_values(address,"test-token-do-not-echo".into()).is_err());
        }
        assert!(Bridge::from_values("127.0.0.1:1234","test-token-do-not-echo".into()).is_ok());
    }
    #[test]
    fn actual_loopback_bridge_sends_one_authenticated_request_and_withholds_reflection() {
        use std::net::TcpListener;
        use std::thread;
        for reflect in [false,true] {
            let listener=TcpListener::bind("127.0.0.1:0").unwrap(); let address=listener.local_addr().unwrap().to_string();
            let server=thread::spawn(move || {
                let (mut stream,_)=listener.accept().unwrap(); stream.set_read_timeout(Some(Duration::from_secs(3))).unwrap();
                let mut reader=io::BufReader::new(stream.try_clone().unwrap()); let mut line=String::new(); reader.read_line(&mut line).unwrap();
                let request:Value=serde_json::from_str(&line).unwrap(); assert_eq!(request["token"],"test-token-do-not-echo");
                assert_eq!(request["method"],"call"); assert_eq!(request["name"],"review");
                writeln!(stream,"{}",json!({"text":if reflect { "test-token-do-not-echo" } else { "Fixture result" }})).unwrap();
            });
            let bridge=Bridge::from_values(&address,"test-token-do-not-echo".into()).unwrap();
            let result=bridge.request(json!({"method":"call","name":"review","input":"fixture"}));
            if reflect { assert!(result.unwrap_err().contains("withheld")); }
            else { assert_eq!(result.unwrap()["text"],"Fixture result"); }
            server.join().unwrap();
        }
    }
}
