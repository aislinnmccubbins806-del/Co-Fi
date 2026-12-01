use std::io::Write;
use std::process::{Command, Stdio};
use cofai_command_core::pixel_art::{render, ArtRequest};
use serde_json::{json, Value};

fn request(value: Value) -> ArtRequest { serde_json::from_value(value).unwrap() }
fn run(input: &[u8]) -> (std::process::ExitStatus, Value, Vec<u8>) {
    let mut child = Command::new(env!("CARGO_BIN_EXE_cofai-pixel-art"))
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
    child.stdin.take().unwrap().write_all(input).unwrap();
    let output = child.wait_with_output().unwrap();
    (output.status, serde_json::from_slice(&output.stdout).unwrap(), output.stderr)
}

#[test]
fn ascii_grid_preserves_geometry_and_uses_no_terminal_controls() {
    let frame = render(&request(json!({"version":1,"mode":"ascii","pixels":["01234","43210"],
        "max_columns":5,"max_rows":2}))).unwrap();
    assert_eq!(frame.lines, [" .o*#", "#*o. "]);
    assert_eq!((frame.columns,frame.rows), (5,2));
    assert!(!frame.uses_color && !frame.uses_unicode);
    assert!(frame.lines.iter().all(|line| line.bytes().all(|b| b.is_ascii_graphic() || b == b' ')));
}

#[test]
fn half_blocks_pack_two_rows_and_only_use_fixed_sgr_sequences() {
    let frame = render(&request(json!({"version":1,"mode":"half_block","pixels":["120","034","100"],
        "max_columns":3,"max_rows":2}))).unwrap();
    assert_eq!((frame.columns,frame.rows), (3,2));
    assert!(frame.uses_color && frame.uses_unicode);
    assert!(frame.lines[0].contains('▄'));
    assert!(frame.lines[0].contains('▀'));
    for line in &frame.lines {
        let mut stripped = line.clone();
        for fg in [32,33,36,37] {
            for bg in [42,43,46,47,49] {
                stripped = stripped.replace(&format!("\x1b[0;{fg};{bg}m"), "");
            }
        }
        stripped = stripped.replace("\x1b[0m", "");
        assert!(!stripped.contains('\x1b'));
        assert_eq!(stripped.chars().count(), 3);
        assert!(line.rfind("\x1b[0m").unwrap() >= line.rfind("\x1b[0;").unwrap());
    }
}

#[test]
fn rejects_untrusted_controls_invalid_grids_and_truncation() {
    for value in [
        json!({"version":1,"mode":"ascii","pixels":["1\x1b[31m"]}),
        json!({"version":1,"mode":"ascii","pixels":["12","1"]}),
        json!({"version":1,"mode":"ascii","pixels":["19"]}),
        json!({"version":1,"mode":"ascii","sprite":"companion","pixels":["1"]}),
        json!({"version":1,"mode":"ascii","pixels":[]}),
        json!({"version":1,"mode":"ascii","pixels":["1"],"max_columns":0}),
        json!({"version":1,"mode":"ascii","sprite":"companion","max_rows":1}),
        json!({"version":2,"mode":"ascii","pixels":["1"]}),
    ] {
        assert!(render(&request(value)).is_err());
    }
}

#[test]
fn maximum_grid_is_bounded_and_odd_half_block_row_fits() {
    let grid = vec!["1234012340123401234012340123401234012340123401234012340123401234"; 31];
    let frame = render(&request(json!({"version":1,"mode":"half_block","pixels":grid,
        "max_columns":64,"max_rows":16}))).unwrap();
    assert_eq!((frame.columns, frame.rows), (64, 16));
    assert!(frame.lines.iter().map(String::len).sum::<usize>() < 32_768);
    assert!(render(&request(json!({"version":1,"mode":"half_block","pixels":grid,
        "max_columns":64,"max_rows":15}))).is_err());
}

#[test]
fn built_in_sprites_and_explicit_terminal_modes_are_callable() {
    for sprite in ["companion","crystal","lantern"] {
        let (status, value, stderr) = run(format!("{}\n",json!({"version":1,"mode":"ascii","sprite":sprite})).as_bytes());
        assert!(status.success());
        assert!(stderr.is_empty());
        assert_eq!(value["version"], 1);
        assert_eq!(value["uses_color"], false);
        assert!(!value["lines"].as_array().unwrap().is_empty());
    }
    let (status, frame, _) = run(b"{\"version\":1,\"mode\":\"ansi16\",\"pixels\":[\"12\"]}\n");
    assert!(status.success());
    assert_eq!(frame["uses_color"], true);
    assert_eq!(frame["uses_unicode"], false);
    assert!(frame["lines"][0].as_str().unwrap().ends_with("\x1b[0m"));
}

#[test]
fn subprocess_rejects_bad_or_oversized_requests_without_echoing_contents() {
    let secret = "OSC_SECRET";
    let input = json!({"version":1,"mode":"ascii","pixels":[format!("\u{1b}]52;{secret}")]}).to_string();
    let (status, value, stderr) = run(input.as_bytes());
    assert!(!status.success());
    assert!(stderr.is_empty());
    assert!(!value.to_string().contains(secret));
    let oversized = vec![b'x'; 65_537];
    let (status, value, _) = run(&oversized);
    assert!(!status.success());
    assert_eq!(value["error"], "invalid art request size");
}

#[test]
fn preview_falls_back_to_ascii_for_redirected_output() {
    let mut child = Command::new(env!("CARGO_BIN_EXE_cofai-pixel-art"))
        .arg("--preview").stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
    child.stdin.take().unwrap().write_all(
        b"{\"version\":1,\"mode\":\"half_block\",\"pixels\":[\"01234\",\"43210\"]}\n"
    ).unwrap();
    let output = child.wait_with_output().unwrap();
    assert!(output.status.success());
    assert_eq!(String::from_utf8(output.stdout).unwrap().replace("\r\n", "\n"), " .o*#\n#*o. \n");
}
