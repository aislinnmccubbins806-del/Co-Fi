//! Trusted local frontend protocol; app MCP transport and one-shot grants live in Rust.
use std::{io::{self,BufRead,Write},path::Path};
use serde_json::{json,Value};
fn main() {
    let args:Vec<_>=std::env::args().collect();
    if args.len()!=4 {eprintln!("expected app, executable, workspace"); std::process::exit(2);}
    let mut service=None;
    let input=io::stdin(); let mut input=input.lock(); let output=io::stdout(); let mut output=output.lock();
    loop {
        let mut bytes=Vec::new();
        // Bound the frontend frame before allocating it in full.
        match std::io::Read::take(&mut input,65537).read_until(b'\n',&mut bytes) {
            Ok(0)=>break,Ok(_) if bytes.len()<=65536 && bytes.last()==Some(&b'\n')=>(),_=>break,
        }
        let Ok(message)=serde_json::from_slice::<Value>(&bytes) else {break};
        let id=message.get("id").cloned().unwrap_or(Value::Null);
        let method=message.get("method").and_then(Value::as_str).unwrap_or("");
        let result=if method=="open" && service.is_none() {
            cofai_command_core::craft::Craft::open(&args[1],Path::new(&args[2]),Path::new(&args[3])).map(|s|{service=Some(s);json!({"version":1,"app":args[1],"transport":"rust","workspace":args[3]})})
        } else if let Some(s)=service.as_mut() {s.handle(method,message.get("params").cloned().unwrap_or(json!({})))}
        else {Err("open a Craft session first")};
        let reply=match result {Ok(value)=>json!({"id":id,"result":value}),Err(reason)=>json!({"id":id,"error":{"message":reason}})};
        if serde_json::to_writer(&mut output,&reply).is_err() || writeln!(output).is_err() || output.flush().is_err() {break;}
    }
}
