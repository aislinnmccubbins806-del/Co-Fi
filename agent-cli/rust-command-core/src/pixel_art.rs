//! Bounded terminal pixel art. Input selects palette indices, never escape codes.
//! The caller decides whether its terminal supports color and Unicode.
use serde::{Deserialize, Serialize};

const MAX_WIDTH: usize = 64;
const MAX_HEIGHT: usize = 32;
const MAX_COLUMNS: u16 = 160;
const MAX_ROWS: u16 = 80;

// 0 = transparent, 1 = moss, 2 = crystal, 3 = lantern, 4 = cream.
const COMPANION: &[&str] = &[
    "010000010", "011000110", "014111410", "114111411", "141111141",
    "141414141", "141111141", "011444110", "001111100",
];
const CRYSTAL: &[&str] = &[
    "0002000", "0022200", "0224220", "2244422", "0224220", "0022200", "0002000",
];
const LANTERN: &[&str] = &[
    "00300", "03330", "03130", "03430", "03130", "03330", "00300",
];

#[derive(Debug, Clone, Copy, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RenderMode { Ascii, Ansi16, HalfBlock }

fn default_columns() -> u16 { MAX_COLUMNS }
fn default_rows() -> u16 { MAX_ROWS }

/// Exactly one of `sprite` and `pixels` must be provided.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ArtRequest {
    pub version: u32,
    pub mode: RenderMode,
    pub sprite: Option<String>,
    pub pixels: Option<Vec<String>>,
    #[serde(default = "default_columns")]
    pub max_columns: u16,
    #[serde(default = "default_rows")]
    pub max_rows: u16,
}

#[derive(Debug, Serialize)]
pub struct ArtFrame {
    pub version: u32,
    pub columns: usize,
    pub rows: usize,
    pub uses_color: bool,
    pub uses_unicode: bool,
    pub lines: Vec<String>,
}

fn palette(index: u8, background: bool) -> u8 {
    let foreground = match index { 1 => 32, 2 => 36, 3 => 33, 4 => 37, _ => unreachable!() };
    if background { foreground + 10 } else { foreground }
}

/// Render a validated fixed-palette frame. The output contains only renderer-
/// generated SGR sequences, never an input-provided terminal control sequence.
pub fn render(request: &ArtRequest) -> Result<ArtFrame, &'static str> {
    if request.version != 1 { return Err("unsupported art version"); }
    if request.max_columns == 0 || request.max_columns > MAX_COLUMNS || request.max_rows == 0 || request.max_rows > MAX_ROWS {
        return Err("invalid terminal bounds");
    }
    let rows: Vec<&str> = match (&request.sprite, &request.pixels) {
        (Some(name), None) => match name.as_str() {
            "companion" => COMPANION.to_vec(), "crystal" => CRYSTAL.to_vec(), "lantern" => LANTERN.to_vec(),
            _ => return Err("unknown sprite"),
        },
        (None, Some(rows)) if rows.len() <= MAX_HEIGHT => rows.iter().map(String::as_str).collect(),
        (None, Some(_)) => return Err("invalid pixel height"),
        _ => return Err("provide exactly one sprite or pixel grid"),
    };
    if rows.is_empty() || rows.len() > MAX_HEIGHT { return Err("invalid pixel height"); }
    let width = rows[0].len();
    if width == 0 || width > MAX_WIDTH || rows.iter().any(|row|
        row.len() != width || !row.bytes().all(|pixel| (b'0'..=b'4').contains(&pixel))) {
        return Err("invalid pixel grid");
    }
    let output_rows = match request.mode { RenderMode::HalfBlock => rows.len().div_ceil(2), _ => rows.len() };
    if width > usize::from(request.max_columns) || output_rows > usize::from(request.max_rows) {
        return Err("art does not fit terminal bounds");
    }
    let mut lines = Vec::with_capacity(output_rows);
    for y in 0..output_rows {
        let mut line = String::new();
        let mut current: Option<(u8, u8)> = None;
        for x in 0..width {
            let top = rows[match request.mode { RenderMode::HalfBlock => y * 2, _ => y }].as_bytes()[x] - b'0';
            if matches!(request.mode, RenderMode::Ascii) {
                line.push(match top { 0 => ' ', 1 => '.', 2 => 'o', 3 => '*', 4 => '#', _ => unreachable!() });
                continue;
            }
            let bottom = if matches!(request.mode, RenderMode::HalfBlock) && y * 2 + 1 < rows.len() {
                rows[y * 2 + 1].as_bytes()[x] - b'0'
            } else { 0 };
            let (style, glyph) = if top == 0 && bottom == 0 { (None, ' ') }
                else if top == 0 { (Some((bottom, 0)), '▄') }
                else if matches!(request.mode, RenderMode::HalfBlock) { (Some((top, bottom)), '▀') }
                else { (Some((top, 0)), '#') };
            if style != current {
                match style {
                    Some((fg, bg)) => {
                        let background = if bg == 0 { 49 } else { palette(bg, true) };
                        line.push_str(&format!("\x1b[0;{};{}m", palette(fg, false), background));
                    }
                    None => line.push_str("\x1b[0m"),
                }
                current = style;
            }
            line.push(glyph);
        }
        if current.is_some() { line.push_str("\x1b[0m"); }
        lines.push(line);
    }
    Ok(ArtFrame { version: 1, columns: width, rows: output_rows,
        uses_color: !matches!(request.mode, RenderMode::Ascii),
        uses_unicode: matches!(request.mode, RenderMode::HalfBlock), lines })
}
