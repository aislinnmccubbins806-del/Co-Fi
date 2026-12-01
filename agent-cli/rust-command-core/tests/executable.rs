#![cfg(windows)]

use std::path::{Path, PathBuf};
use std::sync::atomic::AtomicBool;
use std::time::{SystemTime, UNIX_EPOCH};

use cofai_command_core::permissions::CommandGate;
use cofai_command_core::runner::{run_approved, Outcome};
use cofai_command_core::{CommandProposal, EnvironmentOverride};

fn root() -> PathBuf {
    let id = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
    let root = std::env::temp_dir().join(format!("cofai-exe-{}-{id}", std::process::id()));
    std::fs::create_dir(&root).unwrap();
    root
}

fn proposal(program: &str, env: Vec<EnvironmentOverride>) -> CommandProposal {
    CommandProposal { version: 2, argv: vec![program.into()], cwd: ".".into(), timeout_ms: 10_000,
                      output_limit_bytes: 4096, env: Some(env) }
}

#[test]
fn rejects_batch_aliases_and_resolves_only_exe_before_approval() {
    let root = root();
    let exe = root.join("tool.exe");
    let batch = root.join("tool.CmD");
    std::fs::copy(env!("CARGO_BIN_EXE_cofai-command-core"), &exe).unwrap();
    std::fs::write(&batch, "@echo forbidden\r\n").unwrap();
    let env = vec![EnvironmentOverride { name: "PaTh".into(), value: root.to_string_lossy().into() },
                   EnvironmentOverride { name: "PATHEXT".into(), value: ".CMD;.BAT;.EXE".into() }];
    let gate = CommandGate::default();
    let submitted = gate.propose_agent(proposal("tool", env.clone()), &root).unwrap();
    let (inspected, _) = gate.inspect(submitted.id).unwrap();
    assert_eq!(Path::new(&inspected.argv()[0]), exe.canonicalize().unwrap());
    for bad in ["tool.cmd", "tool.CmD", "tool.bAt", "tool.cmd.", "tool.cmd ", "tool.exe.", "tool.exe ", "tool.exe:stream", "C:tool.exe", "\\tool.exe", "missing"] {
        assert!(gate.propose_agent(proposal(bad, env.clone()), &root).is_err(), "invalid executable accepted");
    }
    assert!(gate.propose_agent(proposal(".\\tool", vec![]), &root).is_ok());
    let relative_path = vec![EnvironmentOverride { name: "PATH".into(), value: ".".into() }];
    assert!(gate.propose_agent(proposal("tool", relative_path), &root).is_err());
    let alias = root.join("alias.exe");
    if std::os::windows::fs::symlink_file(&batch, &alias).is_ok() {
        assert!(gate.propose_agent(proposal(&alias.to_string_lossy(), vec![]), &root).is_err());
        std::fs::remove_file(alias).unwrap();
    }
    if let Some(system_root) = std::env::var_os("SystemRoot") {
        let cmd = PathBuf::from(system_root).join("System32").join("cmd.exe");
        if cmd.is_file() {
            assert!(gate.propose_agent(proposal(&cmd.to_string_lossy(), vec![]), &root).is_ok());
        }
    }
    std::fs::remove_file(exe).unwrap();
    std::fs::remove_file(batch).unwrap();
    std::fs::remove_dir(root).unwrap();
}

#[test]
fn direct_executable_preserves_special_arguments_without_shell_interpretation() {
    let root = root();
    let arguments = ["a b", "quote\"inside", "x&y", "pipe|symbol", "caret^symbol", "$(text)", "ユニコード", "", "end\\"];
    let mut doc = proposal("python", vec![]);
    doc.argv.extend(["-c".into(), "import json,sys; sys.stdout.buffer.write(json.dumps(sys.argv[1:],ensure_ascii=True).encode())".into()]);
    doc.argv.extend(arguments.iter().map(|s| s.to_string()));
    let gate = CommandGate::default();
    let request = gate.propose_agent(doc, &root).unwrap();
    let inspected = gate.inspect(request.id).unwrap().0;
    assert!(Path::new(&inspected.argv()[0]).is_absolute());
    assert_eq!(Path::new(&inspected.argv()[0]).extension().unwrap().to_string_lossy().to_lowercase(), "exe");
    gate.decide(request.id, true).unwrap();
    let result = run_approved(gate.consume(request.id).unwrap(), Path::new(env!("CARGO_BIN_EXE_cofai-command-core")), &AtomicBool::new(false)).unwrap();
    assert_eq!(result.outcome, Outcome::Exited(0));
    let actual: Vec<String> = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(actual, arguments);
    std::fs::remove_dir(root).unwrap();
}
