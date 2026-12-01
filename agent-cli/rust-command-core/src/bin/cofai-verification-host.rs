//! Explicitly user-launched interactive startup verification. No automatic run mode.
use std::path::Path;
use cofai_command_core::verification_handoff;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let result = match args.as_slice() {
        [action, root] if action == "list" => verification_handoff::list(Path::new(root)).map(Some),
        [action, root, check] if action == "request" => verification_handoff::request(Path::new(root), check).map(Some),
        [action, root, id] if action == "status" => verification_handoff::status(Path::new(root), id).map(Some),
        [action, root, python] if action == "host" => verification_handoff::host(Path::new(root), Path::new(python), false).map(|_| None),
        [action, root, python, once] if action == "host" && once == "--once" => verification_handoff::host(Path::new(root), Path::new(python), true).map(|_| None),
        [action, root, python, flag, probes] if action == "host" && flag == "--probes" => verification_handoff::host_with_probes(Path::new(root), Path::new(python), Path::new(probes), false).map(|_| None),
        [action, root, python, flag, probes, once] if action == "host" && flag == "--probes" && once == "--once" => verification_handoff::host_with_probes(Path::new(root), Path::new(python), Path::new(probes), true).map(|_| None),
        // This internal process still requires terminal input and full human review.
        [action, root, python, id] if action == "--review-worker" => verification_handoff::review_worker(Path::new(root), Path::new(python), id).map(|_| None),
        [action, root, python, id, flag, probes] if action == "--review-worker" && flag == "--probes" => verification_handoff::review_worker_with_probes(Path::new(root), Path::new(python), id, Path::new(probes)).map(|_| None),
        _ => Err("Usage: list ROOT | request ROOT CHECK | status ROOT ID | host ROOT PYTHON [--probes PROBE_ROOT] [--once]".into()),
    };
    match result {
        Ok(Some(value)) => println!("{value}"),
        Ok(None) => (),
        Err(error) => {
            if matches!(args.first().map(String::as_str), Some("request" | "status" | "list")) {
                println!("{}", serde_json::json!({"error":error}));
            } else { eprintln!("Verification host: {error}"); }
            std::process::exit(1);
        }
    }
}
