#![cfg(windows)]

use std::path::{Path, PathBuf};
use std::sync::{mpsc, Arc};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use cofai_command_core::permissions::{CommandGate, Completion, InputCompletion, Mode};
use cofai_command_core::runner::{run_approved_with_input, Outcome, RunEvent};
use cofai_command_core::CommandProposal;

fn root() -> PathBuf {
    let id = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
    let root = std::env::temp_dir().join(format!("cofai-input-{}-{id}", std::process::id()));
    std::fs::create_dir(&root).unwrap();
    root
}

fn approved(gate: &CommandGate, root: &Path, code: &str) -> cofai_command_core::permissions::ApprovedCommand {
    let proposal = CommandProposal { version: 1, argv: vec!["python".into(), "-u".into(), "-c".into(), code.into()],
                                     cwd: ".".into(), timeout_ms: 10_000, output_limit_bytes: 4096, env: None };
    let request = gate.propose_agent_with_input(proposal, root).unwrap();
    gate.decide(request.id, true).unwrap();
    gate.consume_for_input(request.id, true).unwrap()
}

#[test]
fn approved_input_reaches_a_real_child_and_reports_confirmed_write() {
    let root = root();
    let gate = Arc::new(CommandGate::default());
    let command = approved(&gate, &root, "import sys; print('ready',flush=True); data=sys.stdin.readline(); print('accepted' if data=='secret-line\\n' else 'bad',flush=True)");
    let run_id = command.proposal_id();
    let (input_tx, input_rx) = mpsc::sync_channel(1);
    let (ready_tx, ready_rx) = mpsc::channel();
    let (result_tx, result_rx) = mpsc::channel();
    let worker_gate = Arc::clone(&gate);
    let thread = std::thread::spawn(move || {
        let result = run_approved_with_input(command, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")),
            &AtomicBool::new(false), input_rx, |event| match event {
                RunEvent::Started => { worker_gate.started(run_id).unwrap(); worker_gate.enable_input(run_id).unwrap(); },
                RunEvent::Output { stream, bytes, .. } if stream == "stdout" && bytes.windows(5).any(|w| w == b"ready") => { let _ = ready_tx.send(()); },
                RunEvent::InputResult { id, written } => {
                    worker_gate.finish_input(id, if written { InputCompletion::PipeWritten } else { InputCompletion::Unknown }).unwrap();
                    let _ = result_tx.send(written);
                }
                _ => {},
            }).unwrap();
        worker_gate.finish(run_id, match result.outcome { Outcome::Exited(code) => Completion::Exited(code), _ => Completion::Unknown }).unwrap();
        result
    });
    ready_rx.recv_timeout(Duration::from_secs(5)).unwrap();
    let input = gate.propose_agent_input(run_id, b"secret-line\n".to_vec()).unwrap();
    gate.decide_input(input.id, true).unwrap();
    input_tx.send(gate.consume_input(input.id).unwrap()).unwrap();
    assert!(result_rx.recv_timeout(Duration::from_secs(5)).unwrap());
    let result = thread.join().unwrap();
    assert_eq!(result.outcome, Outcome::Exited(0));
    assert!(String::from_utf8_lossy(&result.stdout).contains("accepted"));
    assert!(!format!("{:?}", gate.audit().unwrap()).contains("secret-line"));
    std::fs::remove_dir(root).unwrap();
}

#[test]
fn closed_child_stdin_reports_unknown_instead_of_success() {
    let root = root();
    let gate = Arc::new(CommandGate::default());
    let command = approved(&gate, &root, "import os,sys,time; os.close(0); print('ready',flush=True); time.sleep(5)");
    let run_id = command.proposal_id();
    let (input_tx, input_rx) = mpsc::sync_channel(1);
    let (ready_tx, ready_rx) = mpsc::channel();
    let (result_tx, result_rx) = mpsc::channel();
    let worker_gate = Arc::clone(&gate);
    let thread = std::thread::spawn(move || {
        let result = run_approved_with_input(command, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")),
            &AtomicBool::new(false), input_rx, |event| match event {
                RunEvent::Started => { worker_gate.started(run_id).unwrap(); worker_gate.enable_input(run_id).unwrap(); },
                RunEvent::Output { stream, bytes, .. } if stream == "stdout" && bytes.windows(5).any(|w| w == b"ready") => { let _ = ready_tx.send(()); },
                RunEvent::InputResult { id, written } => {
                    worker_gate.finish_input(id, if written { InputCompletion::PipeWritten } else { InputCompletion::Unknown }).unwrap();
                    let _ = result_tx.send(written);
                }
                _ => {},
            }).unwrap();
        worker_gate.finish(run_id, Completion::Unknown).unwrap();
        result
    });
    ready_rx.recv_timeout(Duration::from_secs(5)).unwrap();
    let input = gate.propose_agent_input(run_id, b"test\n".to_vec()).unwrap();
    gate.decide_input(input.id, true).unwrap();
    input_tx.send(gate.consume_input(input.id).unwrap()).unwrap();
    assert!(!result_rx.recv_timeout(Duration::from_secs(5)).unwrap());
    assert!(matches!(thread.join().unwrap().outcome, Outcome::Unknown(_)));
    std::fs::remove_dir(root).unwrap();
}

#[test]
fn cancellation_unblocks_a_writer_when_child_does_not_read() {
    let root = root();
    let gate = Arc::new(CommandGate::default());
    let command = approved(&gate, &root, "import time; print('ready',flush=True); time.sleep(30)");
    let run_id = command.proposal_id();
    let (input_tx, input_rx) = mpsc::sync_channel(1);
    let (ready_tx, ready_rx) = mpsc::channel();
    let (result_tx, result_rx) = mpsc::channel();
    let cancel = Arc::new(AtomicBool::new(false));
    let worker_cancel = Arc::clone(&cancel);
    let worker_gate = Arc::clone(&gate);
    let thread = std::thread::spawn(move || {
        let result = run_approved_with_input(command, Path::new(env!("CARGO_BIN_EXE_cofai-command-core")),
            &worker_cancel, input_rx, |event| match event {
                RunEvent::Started => { worker_gate.started(run_id).unwrap(); worker_gate.enable_input(run_id).unwrap(); },
                RunEvent::Output { stream, bytes, .. } if stream == "stdout" && bytes.windows(5).any(|w| w == b"ready") => { let _ = ready_tx.send(()); },
                RunEvent::InputResult { id, written } => {
                    worker_gate.finish_input(id, if written { InputCompletion::PipeWritten } else { InputCompletion::Unknown }).unwrap();
                    let _ = result_tx.send(written);
                }
                _ => {},
            }).unwrap();
        worker_gate.finish(run_id, Completion::Cancelled).unwrap();
        result
    });
    ready_rx.recv_timeout(Duration::from_secs(5)).unwrap();
    let mut blocked = false;
    for _ in 0..32 {
        let request = gate.propose_agent_input(run_id, vec![b'x'; 8192]).unwrap();
        gate.decide_input(request.id, true).unwrap();
        input_tx.send(gate.consume_input(request.id).unwrap()).unwrap();
        match result_rx.recv_timeout(Duration::from_millis(250)) {
            Ok(true) => {},
            Ok(false) => panic!("input failed before cancellation"),
            Err(mpsc::RecvTimeoutError::Timeout) => { blocked = true; break; },
            Err(_) => panic!("input callback stopped unexpectedly"),
        }
    }
    assert!(blocked, "test did not fill the child input pipe");
    assert!(gate.set_mode(Mode::UserOnly).is_err());
    assert_eq!(gate.mode().unwrap(), Mode::Ask);
    gate.disable_input(run_id).unwrap();
    cancel.store(true, Ordering::Release);
    let result = thread.join().unwrap();
    assert!(matches!(result.outcome, Outcome::Cancelled | Outcome::Unknown(_)));
    assert!(gate.audit().unwrap().iter().any(|event| event.action == "input_outcome_unknown"));
    std::fs::remove_dir(root).unwrap();
}
