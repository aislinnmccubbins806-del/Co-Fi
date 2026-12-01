//! Explicit user-requested HTTPS JSON workflows. No shell, redirects or retries.
use serde::Deserialize;
use serde_json::{json, Value};

pub const MAX_REQUEST: usize = 256 * 1024;
pub const MAX_RESPONSE: usize = 512 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Proposal {
    endpoint: String,
    key_env: String,
    method: String,
    #[serde(default)]
    payload: Option<Value>,
    #[serde(default = "default_timeout")]
    timeout_ms: u32,
    #[serde(default)]
    origin: Option<String>,
}
fn default_timeout() -> u32 { 30_000 }

struct Endpoint { host: String, port: u16, path: String }
fn endpoint(value: &str) -> Result<Endpoint, &'static str> {
    if value.len() > 2048 || !value.is_ascii() || value.bytes().any(|b| b <= 32 || b >= 127)
        || value.contains(['\\', '?', '#', '@']) {
        return Err("API endpoint must be an ASCII HTTPS URL without credentials, query or fragment");
    }
    let rest = value.strip_prefix("https://").ok_or("API endpoint requires HTTPS")?;
    let (authority, path) = rest.split_once('/').map(|(a, p)| (a, format!("/{p}")))
        .unwrap_or((rest, "/".to_string()));
    let (host, port) = match authority.split_once(':') {
        Some((host, port)) => (host, port.parse::<u16>().map_err(|_| "invalid API port")?),
        None => (authority, 443),
    };
    if host.is_empty() || host.len() > 253 || port == 0 || host.split('.').any(|label|
        label.is_empty() || label.len() > 63 || label.starts_with('-') || label.ends_with('-')
        || !label.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')) {
        return Err("invalid API hostname or port");
    }
    // Percent encoding must be complete. Reject controls even when escaped.
    let bytes = path.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' {
            if i + 2 >= bytes.len() { return Err("invalid API path encoding"); }
            let encoded = std::str::from_utf8(&bytes[i + 1..i + 3]).map_err(|_| "invalid API path encoding")?;
            let decoded = u8::from_str_radix(encoded, 16).map_err(|_| "invalid API path encoding")?;
            if decoded < 32 || decoded == 127 { return Err("invalid API path encoding"); }
            i += 2;
        }
        i += 1;
    }
    Ok(Endpoint { host: host.to_ascii_lowercase(), port, path })
}

fn validate(value: Value) -> Result<(Proposal, Endpoint, Vec<u8>), &'static str> {
    let p: Proposal = serde_json::from_value(value).map_err(|_| "invalid API request fields")?;
    let target = endpoint(&p.endpoint)?;
    if p.key_env.is_empty() || p.key_env.len() > 128
        || !p.key_env.bytes().enumerate().all(|(i, b)| b == b'_' || b.is_ascii_alphabetic() || (i > 0 && b.is_ascii_digit())) {
        return Err("API key_env must name an environment variable, not contain a key");
    }
    if !(1000..=120_000).contains(&p.timeout_ms) { return Err("API timeout must be 1000 to 120000 milliseconds"); }
    if p.origin.as_deref().is_some_and(|origin| origin != "user") { return Err("API requests require explicit user origin"); }
    let body = match (p.method.as_str(), &p.payload) {
        ("GET", None) => Vec::new(),
        ("POST", Some(body)) if body.is_object() => serde_json::to_vec(body).map_err(|_| "invalid API JSON payload")?,
        _ => return Err("API method must be GET without payload or POST with an object payload"),
    };
    if body.len() > MAX_REQUEST { return Err("API request payload exceeds size limit"); }
    if p.payload.as_ref().and_then(|v| v.get("stream")).and_then(Value::as_bool) == Some(true) {
        return Err("API workflow responses must use non-streaming JSON");
    }
    Ok((p, target, body))
}

pub fn inspect(value: Value) -> Result<Value, &'static str> {
    let (p, target, body) = validate(value)?;
    Ok(json!({"version":1,"valid":true,"host":target.host,"port":target.port,
        "path":target.path,"method":p.method,"key_env":p.key_env,"payload_bytes":body.len(),
        "timeout_ms":p.timeout_ms,"network_started":false}))
}

pub fn request(value: Value) -> Result<Value, &'static str> {
    let (p, target, body) = validate(value)?;
    if p.origin.as_deref() != Some("user") { return Err("API requests require explicit user origin"); }
    #[cfg(windows)] {
        let key = std::env::var(&p.key_env).map_err(|_| "API key environment variable is missing or unreadable")?;
        if key.is_empty() || key.len() > 4096 || !key.bytes().all(|b| b.is_ascii_graphic()) {
            return Err("API key environment variable contains an invalid bearer token");
        }
        let (status, response) = windows::send(&p, &target, &body, &key, true)?;
        response_value(status, response, &key)
    }
    #[cfg(not(windows))] {
        let _ = (p, target, body);
        Err("API HTTP transport currently requires Windows")
    }
}

fn response_value(status: u32, response: Vec<u8>, key: &str) -> Result<Value, &'static str> {
    if !(200..300).contains(&status) {
        return Ok(json!({"version":1,"status":status,"body":null,"error":"API returned an unsuccessful HTTP status"}));
    }
    if response.len() > MAX_RESPONSE { return Err("API response exceeded size limit; request outcome may be unknown"); }
    let body: Value = serde_json::from_slice(&response)
        .map_err(|_| "API response was not valid JSON; request outcome may be unknown")?;
    if contains_secret(&body, key) { return Err("API response contained the credential and was withheld"); }
    Ok(json!({"version":1,"status":status,"body":body}))
}

fn contains_secret(value: &Value, key: &str) -> bool {
    match value {
        Value::String(text) => text.contains(key),
        Value::Array(items) => items.iter().any(|item| contains_secret(item, key)),
        Value::Object(fields) => fields.iter().any(|(name, value)| name.contains(key) || contains_secret(value, key)),
        _ => false,
    }
}

#[cfg(windows)]
mod windows {
    use super::*;
    use std::ffi::c_void;
    use std::ptr::{null, null_mut};
    use std::time::{Duration, Instant};
    type Handle = *mut c_void;
    #[link(name = "winhttp")]
    extern "system" {
        fn WinHttpOpen(agent: *const u16, access: u32, proxy: *const u16, bypass: *const u16, flags: u32) -> Handle;
        fn WinHttpConnect(session: Handle, host: *const u16, port: u16, reserved: u32) -> Handle;
        fn WinHttpOpenRequest(connect: Handle, verb: *const u16, path: *const u16, version: *const u16,
            referer: *const u16, accept: *const *const u16, flags: u32) -> Handle;
        fn WinHttpSetOption(handle: Handle, option: u32, buffer: *const c_void, length: u32) -> i32;
        fn WinHttpSetTimeouts(handle: Handle, resolve: i32, connect: i32, send: i32, receive: i32) -> i32;
        fn WinHttpSendRequest(handle: Handle, headers: *const u16, header_len: u32, body: *const c_void,
            body_len: u32, total: u32, context: usize) -> i32;
        fn WinHttpReceiveResponse(handle: Handle, reserved: *mut c_void) -> i32;
        fn WinHttpQueryHeaders(handle: Handle, info: u32, name: *const u16, buffer: *mut c_void,
            length: *mut u32, index: *mut u32) -> i32;
        fn WinHttpReadData(handle: Handle, buffer: *mut c_void, count: u32, read: *mut u32) -> i32;
        fn WinHttpCloseHandle(handle: Handle) -> i32;
    }
    struct Owned(Handle);
    impl Drop for Owned { fn drop(&mut self) { unsafe { WinHttpCloseHandle(self.0); } } }
    fn own(raw: Handle) -> Result<Owned, &'static str> {
        if raw.is_null() { Err("API transport could not initialize") } else { Ok(Owned(raw)) }
    }
    fn wide(text: &str) -> Vec<u16> { text.encode_utf16().chain(Some(0)).collect() }
    fn remaining(deadline: Instant) -> Result<i32, &'static str> {
        let ms = deadline.saturating_duration_since(Instant::now()).as_millis();
        if ms == 0 { Err("API request timed out; outcome may be unknown; not retried") }
        else { Ok(ms.min(i32::MAX as u128) as i32) }
    }
    fn timeouts(handle: Handle, deadline: Instant) -> Result<(), &'static str> {
        let ms = remaining(deadline)?;
        if unsafe { WinHttpSetTimeouts(handle, ms.min(10_000), ms.min(10_000), ms.min(10_000), ms) } == 0 {
            Err("API transport could not configure timeouts")
        } else { Ok(()) }
    }
    // The insecure flag is reachable only by this module's loopback tests;
    // production request() validates HTTPS and always passes true.
    pub(super) fn send(p: &Proposal, target: &Endpoint, body: &[u8], key: &str, secure: bool)
        -> Result<(u32, Vec<u8>), &'static str> {
        #[cfg(not(test))]
        if !secure { return Err("API endpoint requires HTTPS"); }
        let deadline = Instant::now() + Duration::from_millis(p.timeout_ms as u64);
        let agent = wide("Cof-Ai/0.1 API-workflows");
        // Automatic system proxy configuration; no credentials are auto-sent.
        let session = own(unsafe { WinHttpOpen(agent.as_ptr(), 4, null(), null(), 0) })?;
        timeouts(session.0, deadline)?;
        let host = wide(&target.host);
        let connect = own(unsafe { WinHttpConnect(session.0, host.as_ptr(), target.port, 0) })?;
        let verb = wide(&p.method);
        let path = wide(&target.path);
        let request = own(unsafe { WinHttpOpenRequest(connect.0, verb.as_ptr(), path.as_ptr(), null(), null(), null(),
            if secure { 0x0080_0000 } else { 0 }) })?;
        // WINHTTP_OPTION_DISABLE_FEATURE: cookies, redirects, authentication.
        let disabled: u32 = 0x0000_0001 | 0x0000_0002 | 0x0000_0004;
        if unsafe { WinHttpSetOption(request.0, 63, &disabled as *const _ as _, 4) } == 0 {
            return Err("API transport could not disable redirects and automatic authentication");
        }
        let retries: u32 = 0; // WINHTTP_OPTION_CONNECT_RETRIES
        if unsafe { WinHttpSetOption(request.0, 5, &retries as *const _ as _, 4) } == 0 {
            return Err("API transport could not disable connection retries");
        }
        timeouts(request.0, deadline)?;
        let headers = wide(&format!("Authorization: Bearer {key}\r\nContent-Type: application/json\r\nAccept: application/json\r\n"));
        if unsafe { WinHttpSendRequest(request.0, headers.as_ptr(), (headers.len() - 1) as u32,
            if body.is_empty() { null() } else { body.as_ptr() as _ }, body.len() as u32, body.len() as u32, 0) } == 0 {
            return Err("API send failed; outcome may be unknown; not retried");
        }
        timeouts(request.0, deadline)?;
        if unsafe { WinHttpReceiveResponse(request.0, null_mut()) } == 0 {
            return Err("API response failed; outcome may be unknown; not retried");
        }
        let mut status = 0u32;
        let mut size = 4u32;
        if unsafe { WinHttpQueryHeaders(request.0, 19 | 0x2000_0000, null(), &mut status as *mut _ as _, &mut size, null_mut()) } == 0 {
            return Err("API HTTP status unavailable; outcome may be unknown");
        }
        if !(200..300).contains(&status) { return Ok((status, Vec::new())); }
        let mut response = Vec::new();
        loop {
            timeouts(request.0, deadline)?;
            let mut chunk = [0u8; 8192];
            let mut count = 0;
            if unsafe { WinHttpReadData(request.0, chunk.as_mut_ptr() as _, chunk.len() as u32, &mut count) } == 0 {
                return Err("API response read failed; outcome may be unknown; not retried");
            }
            if count == 0 { break; }
            if response.len() + count as usize > MAX_RESPONSE {
                return Err("API response exceeded size limit; request outcome may be unknown");
            }
            response.extend_from_slice(&chunk[..count as usize]);
        }
        Ok((status, response))
    }

    #[cfg(test)]
    mod tests {
        use super::*;
        use std::io::{Read, Write};
        use std::net::TcpListener;
        use std::thread;
        #[test]
        fn loopback_post_and_redirect_are_not_retried() {
            for (status, response) in [(200, "{\"answer\":\"ok\"}"), (302, "ignored")] {
                let listener = TcpListener::bind("127.0.0.1:0").unwrap();
                let port = listener.local_addr().unwrap().port();
                let server = thread::spawn(move || {
                    let (mut socket, _) = listener.accept().unwrap();
                    socket.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
                    let mut received = Vec::new();
                    loop {
                        let mut bytes = [0u8; 4096];
                        let count = socket.read(&mut bytes).unwrap();
                        if count == 0 { break; }
                        received.extend_from_slice(&bytes[..count]);
                        if received.ends_with(b"{\"hello\":\"world\"}") { break; }
                    }
                    let wire = String::from_utf8(received).unwrap();
                    assert!(wire.starts_with("POST /test HTTP/1.1"));
                    assert!(wire.contains("Authorization: Bearer local-fixture-token"));
                    write!(socket, "HTTP/1.1 {status} Status\r\nContent-Length: {}\r\nLocation: http://127.0.0.1:1/leak\r\nConnection: close\r\n\r\n{response}", response.len()).unwrap();
                });
                let (p, _, body) = validate(json!({"endpoint":"https://example.test/test","method":"POST",
                    "key_env":"TEST_KEY","payload":{"hello":"world"},"timeout_ms":5000})).unwrap();
                let target = Endpoint { host: "127.0.0.1".into(), port, path: "/test".into() };
                let (actual, bytes) = send(&p, &target, &body, "local-fixture-token", false).unwrap();
                assert_eq!(actual, status);
                if status == 200 { assert_eq!(response_value(actual, bytes, "local-fixture-token").unwrap()["body"]["answer"], "ok"); }
                else { assert!(bytes.is_empty()); }
                server.join().unwrap();
            }
        }
        #[test]
        fn loopback_bounds_large_and_stalled_response() {
            for stall in [false, true] {
                let listener = TcpListener::bind("127.0.0.1:0").unwrap();
                let port = listener.local_addr().unwrap().port();
                let server = thread::spawn(move || {
                    let (mut socket, _) = listener.accept().unwrap();
                    socket.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
                    socket.set_write_timeout(Some(Duration::from_secs(5))).unwrap();
                    let mut bytes = [0u8; 4096];
                    let _ = socket.read(&mut bytes).unwrap();
                    if stall { thread::sleep(Duration::from_millis(1500)); }
                    else {
                        let body = vec![b'x'; MAX_RESPONSE + 1];
                        let _ = write!(socket, "HTTP/1.1 200 OK\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", body.len());
                        let _ = socket.write_all(&body);
                    }
                });
                // Only the stalled-response case tests the short deadline. Give
                // the oversized-body case time to reach the byte limit under load.
                let (p, _, body) = validate(json!({"endpoint":"https://example.test/test","method":"GET",
                    "key_env":"TEST_KEY","timeout_ms":if stall {1000} else {5000}})).unwrap();
                let target = Endpoint { host: "127.0.0.1".into(), port, path: "/test".into() };
                let started = Instant::now();
                let error = send(&p, &target, &body, "local-fixture-token", false).unwrap_err();
                assert!(error.contains(if stall { "outcome may be unknown" } else { "size limit" }),
                    "stall={stall}: unexpected transport error: {error}");
                assert!(started.elapsed() < Duration::from_secs(if stall {5} else {8}));
                server.join().unwrap();
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn proposal() -> Value { json!({"endpoint":"https://api.free.ai/v1/chat/", "key_env":"FREE_AI_API_KEY",
        "method":"POST", "payload":{"model":"qwen7b","messages":[]}}) }
    #[test]
    fn validates_without_reading_secret_or_connecting() {
        let value = inspect(proposal()).unwrap();
        assert_eq!(value["host"], "api.free.ai");
        assert_eq!(value["network_started"], false);
        assert_eq!(request(proposal()).unwrap_err(), "API requests require explicit user origin");
    }
    #[test]
    fn rejects_ambiguous_urls_header_injection_and_streaming() {
        for url in ["http://api.free.ai/v1/chat/", "https://a@b/path", "https://a/path?key=secret",
            "https://a/#secret", "https://a\\b/path", "https://a:0/path", "https://a/%0d%0a", "https://a/%x"] {
            let mut value = proposal(); value["endpoint"] = json!(url); assert!(inspect(value).is_err(), "{url}");
        }
        for key in ["A\r\nHeader", "sk-free-YOUR_KEY", "1KEY", ""] {
            let mut value = proposal(); value["key_env"] = json!(key); assert!(inspect(value).is_err());
        }
        let mut value = proposal(); value["payload"]["stream"] = json!(true); assert!(inspect(value).is_err());
        let mut value = proposal(); value["headers"] = json!({}); assert!(inspect(value).is_err());
    }
    #[test]
    fn rejects_payload_overflow_and_echoed_credentials_or_discards_error_bodies() {
        let mut value = proposal(); value["payload"]["text"] = json!("x".repeat(MAX_REQUEST)); assert!(inspect(value).is_err());
        assert_eq!(response_value(200, br#"{"secret":["Bearer secret"]}"#.to_vec(), "secret").unwrap_err(),
            "API response contained the credential and was withheld");
        assert!(response_value(200, br#"{"message":"sec\u0072et"}"#.to_vec(), "secret").is_err());
        let value = response_value(401, b"private error".to_vec(), "secret").unwrap();
        assert!(value["body"].is_null());
        assert!(!value.to_string().contains("private"));
        assert!(response_value(200, b"not JSON".to_vec(), "secret").is_err());
        assert!(response_value(200, vec![b' '; MAX_RESPONSE + 1], "secret").is_err());
    }
}
