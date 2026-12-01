//! One-shot trusted-front-end adapter: one bounded JSON request on stdin.
//! Returns JSON by default, or terminal artwork in explicit preview mode.
use std::io::{self, BufRead, IsTerminal, Read, Write};
use cofai_command_core::pixel_art::{self, ArtRequest, RenderMode};
use serde_json::json;

const MAX_REQUEST_BYTES: u64 = 65_536;

fn run() -> Result<(), &'static str> {
    let mut args = std::env::args_os().skip(1);
    let preview = match args.next() {
        None => false,
        Some(arg) if arg == "--preview" => true,
        Some(_) => return Err("unknown option"),
    };
    if args.next().is_some() { return Err("unknown option"); }
    let stdin = io::stdin();
    let mut request = Vec::new();
    stdin.lock().take(MAX_REQUEST_BYTES + 1).read_until(b'\n', &mut request)
        .map_err(|_| "cannot read art request")?;
    if request.is_empty() || request.len() as u64 > MAX_REQUEST_BYTES { return Err("invalid art request size"); }
    let mut request: ArtRequest = serde_json::from_slice(&request).map_err(|_| "invalid art request")?;
    // Preview never emits color into a pipe or when the user has opted out.
    if preview && (!io::stdout().is_terminal() || std::env::var_os("NO_COLOR").is_some()) {
        request.mode = RenderMode::Ascii;
    }
    let frame = pixel_art::render(&request)?;
    let stdout = io::stdout();
    let mut stdout = stdout.lock();
    if preview {
        for line in frame.lines {
            writeln!(stdout, "{line}").map_err(|_| "cannot write art frame")?;
        }
    } else {
        serde_json::to_writer(&mut stdout, &frame).map_err(|_| "cannot write art frame")?;
        stdout.write_all(b"\n").map_err(|_| "cannot write art frame")?;
    }
    stdout.flush().map_err(|_| "cannot write art frame")?;
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        let _ = writeln!(io::stdout().lock(), "{}", json!({"version":1,"error":error}));
        std::process::exit(2);
    }
}
