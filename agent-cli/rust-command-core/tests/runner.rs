#![cfg(windows)]

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use cofai_command_core::permissions::CommandGate;
use cofai_command_core::runner::{run_approved, run_approved_with_output, Outcome, RunEvent};
use cofai_command_core::{CommandProposal, EnvironmentOverride};

fn root() -> PathBuf {
    let id = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
    let path = std::env::temp_dir().join(format!("cofai-runner-{}-{id}", std::process::id()));
    std::fs::create_dir(&path).unwrap();
    path
}

fn approve(root: &Path, argv: Vec<String>, timeout_ms: u64, limit: usize) -> cofai_command_core::permissions::ApprovedCommand {
    let gate = CommandGate::default();
    let proposal = CommandProposal { version: 1, argv, cwd: ".".into(), timeout_ms, output_limit_bytes: limit, env: None };
    let request = gate.propose_agent(proposal, root).unwrap();
    assert!(gate.consume(request.id).is_err());
    gate.decide(request.id, true).unwrap();
    gate.consume(request.id).unwrap()
}

#[test]
fn real_command_reports_exit_and_separate_output() {
    let root = root();
    let approved = approve(&root, vec!["python".into(), "-c".into(),
        "import sys; print('out'); print('err', file=sys.stderr); sys.exit(7)".into()], 10000, 4096);
    let mut streamed_out = Vec::new();
    let mut streamed_err = Vec::new();
    let mut observed_start = false;
    let result = run_approved_with_output(approved, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")),
        &AtomicBool::new(false), |event| {
            match event {
                RunEvent::Started => observed_start = true,
                RunEvent::Output { stream, bytes, .. } => {
                    assert!(observed_start);
                    if stream == "stdout" { streamed_out.extend_from_slice(bytes); }
                    if stream == "stderr" { streamed_err.extend_from_slice(bytes); }
                }
                RunEvent::InputResult { .. } => panic!("non-interactive command reported input"),
            }
        }).unwrap();
    assert!(observed_start);
    assert_eq!(result.outcome, Outcome::Exited(7));
    assert_eq!(String::from_utf8_lossy(&result.stdout).trim(), "out");
    assert_eq!(String::from_utf8_lossy(&result.stderr).trim(), "err");
    assert_eq!(streamed_out, result.stdout);
    assert_eq!(streamed_err, result.stderr);
    assert!(!result.truncated);
    std::fs::remove_dir(root).unwrap();
}

#[test]
fn approved_environment_overrides_reach_the_real_process_without_entering_audit() {
    let root = root();
    let gate = CommandGate::default();
    let proposal = CommandProposal {
        version: 2,
        argv: vec!["python".into(), "-c".into(),
                   "import os,sys; sys.exit(0 if os.environ.get('COFAI_ENV_TEST') == 'env-secret-72' and os.environ.get('COFAI_EMPTY_TEST') == '' else 1)".into()],
        cwd: ".".into(), timeout_ms: 10000, output_limit_bytes: 1024,
        env: Some(vec![EnvironmentOverride { name: "COFAI_ENV_TEST".into(), value: "env-secret-72".into() },
                       EnvironmentOverride { name: "COFAI_EMPTY_TEST".into(), value: "".into() }]),
    };
    let request = gate.propose_agent(proposal, &root).unwrap();
    gate.decide(request.id, true).unwrap();
    let approved = gate.consume(request.id).unwrap();
    let result = run_approved(approved, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")), &AtomicBool::new(false)).unwrap();
    assert_eq!(result.outcome, Outcome::Exited(0));
    assert!(result.stdout.is_empty());
    assert!(!format!("{:?}", gate.audit().unwrap()).contains("env-secret-72"));
    std::fs::remove_dir(root).unwrap();
}

#[test]
fn output_limit_and_start_failure_are_reported() {
    let root = root();
    let approved = approve(&root, vec!["python".into(), "-c".into(),
        "import sys; sys.stdout.write('x' * 200000); sys.stderr.write('y' * 200000)".into()], 10000, 1024);
    let result = run_approved(approved, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")), &AtomicBool::new(false)).unwrap();
    assert_eq!(result.outcome, Outcome::Exited(0));
    assert_eq!(result.stdout.len() + result.stderr.len(), 1024);
    assert!(result.truncated);
    let removable = root.join("removed-after-approval.exe");
    std::fs::copy(env!("CARGO_BIN_EXE_cofai-command-core"), &removable).unwrap();
    let missing = approve(&root, vec![removable.to_string_lossy().into()], 10000, 1024);
    std::fs::remove_file(removable).unwrap();
    let failure = run_approved(missing, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")), &AtomicBool::new(false)).unwrap();
    assert!(matches!(failure.outcome, Outcome::StartFailed(_)));
    std::fs::remove_dir(root).unwrap();
}

#[test]
fn executable_replaced_after_approval_is_rejected() {
    let root = root();
    let target = root.join("target.exe");
    let replacement = root.join("replacement.exe");
    std::fs::copy(env!("CARGO_BIN_EXE_cofai-command-core"), &target).unwrap();
    std::fs::copy(env!("CARGO_BIN_EXE_cofai-command-core"), &replacement).unwrap();
    let approved = approve(&root, vec![target.to_string_lossy().into()], 10000, 1024);
    std::fs::remove_file(&target).unwrap();
    std::fs::rename(&replacement, &target).unwrap();
    let result = run_approved(approved, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")), &AtomicBool::new(false)).unwrap();
    assert!(matches!(result.outcome, Outcome::StartFailed(_)));
    std::fs::remove_file(&target).unwrap();
    std::fs::remove_dir(root).unwrap();
}

#[test]
fn changed_working_directory_junction_is_rejected_before_launch() {
    let base = root();
    let workspace = base.join("workspace");
    let work = workspace.join("work");
    let outside = base.join("outside");
    std::fs::create_dir_all(&work).unwrap();
    std::fs::create_dir(&outside).unwrap();
    let gate = CommandGate::default();
    let proposal = CommandProposal { version: 1, argv: vec!["python".into(), "-c".into(),
        "import pathlib; pathlib.Path('must-not-run').write_text('bad')".into()], cwd: "work".into(),
        timeout_ms: 10000, output_limit_bytes: 1024, env: None };
    let request = gate.propose_agent(proposal, &workspace).unwrap();
    gate.decide(request.id, true).unwrap();
    let approved = gate.consume(request.id).unwrap();
    std::fs::remove_dir(&work).unwrap();
    // mklink is a cmd builtin. Restrict these generated paths so command-line
    // metacharacters cannot change the command; remove only the junction.
    assert!(![&work, &outside].iter().any(|path| path.to_string_lossy().chars().any(|c| "&|<>^()%!\"".contains(c))));
    let status = std::process::Command::new("cmd.exe").args(["/d", "/c", "mklink", "/J"])
        .arg(&work).arg(&outside).status().unwrap();
    assert!(status.success(), "failed to create test junction");
    let result = run_approved(approved, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")), &AtomicBool::new(false));
    let marker_exists = outside.join("must-not-run").exists();
    std::fs::remove_dir(&work).unwrap();
    std::fs::remove_dir(&workspace).unwrap();
    std::fs::remove_dir(&outside).unwrap();
    std::fs::remove_dir(&base).unwrap();
    assert!(!marker_exists, "command ran in redirected directory");
    assert!(matches!(result.unwrap().outcome, Outcome::StartFailed(_)));
}

#[test]
fn replaced_intermediate_directory_is_rejected_before_launch() {
    let base = root();
    let workspace = base.join("workspace");
    let middle = workspace.join("middle");
    let work = middle.join("work");
    let outside = base.join("outside");
    std::fs::create_dir_all(&work).unwrap();
    std::fs::create_dir_all(outside.join("work")).unwrap();
    let gate = CommandGate::default();
    let proposal = CommandProposal { version: 1, argv: vec!["python".into(), "-c".into(),
        "import pathlib; pathlib.Path('must-not-run').write_text('bad')".into()], cwd: "middle/work".into(),
        timeout_ms: 10000, output_limit_bytes: 1024, env: None };
    let request = gate.propose_agent(proposal, &workspace).unwrap();
    gate.decide(request.id, true).unwrap();
    let approved = gate.consume(request.id).unwrap();
    std::fs::remove_dir(&work).unwrap();
    std::fs::remove_dir(&middle).unwrap();
    assert!(![&middle, &outside].iter().any(|path| path.to_string_lossy().chars().any(|c| "&|<>^()%!\"".contains(c))));
    let status = std::process::Command::new("cmd.exe").args(["/d", "/c", "mklink", "/J"])
        .arg(&middle).arg(&outside).status().unwrap();
    assert!(status.success(), "failed to create test junction");
    let result = run_approved(approved, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")), &AtomicBool::new(false));
    let marker_exists = outside.join("work").join("must-not-run").exists();
    std::fs::remove_dir(&middle).unwrap();
    std::fs::remove_dir(&workspace).unwrap();
    std::fs::remove_dir(outside.join("work")).unwrap();
    std::fs::remove_dir(&outside).unwrap();
    std::fs::remove_dir(&base).unwrap();
    assert!(!marker_exists, "command ran in redirected directory");
    assert!(matches!(result.unwrap().outcome, Outcome::StartFailed(_)));
}

#[test]
fn cancellation_and_timeout_do_not_report_completion() {
    let root = root();
    let cancel = Arc::new(AtomicBool::new(false));
    let trigger = Arc::clone(&cancel);
    let thread = std::thread::spawn(move || { std::thread::sleep(Duration::from_millis(400)); trigger.store(true, Ordering::Release); });
    let approved = approve(&root, vec!["python".into(), "-c".into(), "import time; time.sleep(30)".into()], 10000, 1024);
    let result = run_approved(approved, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")), &cancel).unwrap();
    thread.join().unwrap();
    assert_eq!(result.outcome, Outcome::Cancelled);
    let approved = approve(&root, vec!["python".into(), "-c".into(), "import time; time.sleep(30)".into()], 1000, 1024);
    let result = run_approved(approved, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")), &AtomicBool::new(false)).unwrap();
    assert_eq!(result.outcome, Outcome::TimedOut);
    std::fs::remove_dir(root).unwrap();
}

#[test]
fn timeout_stops_descendant_before_it_can_write() {
    let root = root();
    let marker = root.join("escaped.txt");
    let program = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import pathlib,sys,time; time.sleep(2); pathlib.Path(sys.argv[1]).write_text(\"escaped\")',sys.argv[1]]); print('child-started',flush=True); time.sleep(30)";
    let approved = approve(&root, vec!["python".into(), "-c".into(), program.into(), marker.to_string_lossy().into()], 1000, 1024);
    let result = run_approved(approved, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")), &AtomicBool::new(false)).unwrap();
    assert_eq!(result.outcome, Outcome::TimedOut);
    assert!(String::from_utf8_lossy(&result.stdout).contains("child-started"));
    std::thread::sleep(Duration::from_millis(2300));
    assert!(!marker.exists());
    std::fs::remove_dir(root).unwrap();
}
