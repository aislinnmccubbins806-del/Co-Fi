//! Private local UI protocol. No token values are returned to the frontend.
#[cfg(windows)]
fn main(){
    use std::{io::{self,BufRead,Write},path::Path};use serde_json::{json,Value};
    let args:Vec<_>=std::env::args().collect();if args.len()!=3{eprintln!("expected workspace and local account directory");std::process::exit(2);}
    let mut service=match cofai_command_core::youtube::Youtube::open(cofai_command_core::youtube_native::NativeHttp,Path::new(&args[1]),Path::new(&args[2])){Ok(s)=>s,Err(e)=>{eprintln!("{e}");std::process::exit(1);}};
    let input=io::stdin();let mut input=input.lock();let output=io::stdout();let mut output=output.lock();
    loop{let mut bytes=Vec::new();match std::io::Read::take(&mut input,65537).read_until(b'\n',&mut bytes){Ok(0)=>break,Ok(_)if bytes.len()<=65536&&bytes.last()==Some(&b'\n')=>(),_=>break,}
        let Ok(v)=serde_json::from_slice::<Value>(&bytes)else{break};let id=v.get("id").cloned().unwrap_or(Value::Null);
        let result=service.handle(v["method"].as_str().unwrap_or(""),v.get("params").cloned().unwrap_or(json!({})));
        let reply=match result{Ok(r)=>json!({"id":id,"result":r}),Err(e)=>json!({"id":id,"error":{"message":e}})};
        if serde_json::to_writer(&mut output,&reply).is_err()||writeln!(output).is_err()||output.flush().is_err(){break;}
    }
}
#[cfg(not(windows))]fn main(){eprintln!("YouTube native service currently requires Windows");std::process::exit(2);}
