//! Creation-only spreadsheet primitives for a native engine without file roots.
use serde_json::{json, Value};

fn allowed_keys(tool: &str) -> &'static [&'static str] {
    match tool {
        "new_workbook" => &["sample"],
        "inspect_workbook" => &["doc", "window"],
        "get_cell" => &["cell", "doc", "window"],
        "set_cell" => &["cell", "input", "doc", "window"],
        "read_range" => &["range", "formatted", "formulas", "doc", "window"],
        "write_range" => &["range", "values", "parse", "doc", "window"],
        "save_workbook" => &["path", "doc", "window"],
        _ => &[],
    }
}

pub fn exposed_schema(tool: &str, native: &Value) -> Value {
    let properties: serde_json::Map<String, Value> = allowed_keys(tool).iter().map(|key|
        ((*key).into(), native["properties"][*key].clone())).collect();
    let required: &[&str] = match tool {
        "get_cell" => &["cell"], "set_cell" => &["cell","input"], "read_range" => &["range"],
        "write_range" => &["range","values"], "save_workbook" => &["path"], _ => &[],
    };
    json!({"type":"object","additionalProperties":false,"properties":properties,"required":required,"allOf":[native]})
}

fn cell(text: &str) -> Option<(u64, u64)> {
    let split = text.find(|c: char| c.is_ascii_digit())?;
    let (column, row) = text.split_at(split);
    if column.is_empty() || column.len() > 3 || !column.bytes().all(|c| c.is_ascii_alphabetic())
        || row.is_empty() || row.len() > 5 || !row.bytes().all(|c| c.is_ascii_digit()) { return None; }
    let col = column.bytes().fold(0u64, |n, c| n * 26 + u64::from(c.to_ascii_uppercase() - b'A' + 1));
    let row = row.parse().ok()?;
    if col > 256 || !(1..=10000).contains(&row) { return None; }
    Some((col, row))
}

fn range(text: &str) -> bool {
    let mut parts = text.split(':');
    let Some(start) = parts.next().and_then(cell) else { return false; };
    let end = match parts.next() { Some(s) => match cell(s) { Some(c) => c, None => return false }, None => start };
    parts.next().is_none() && end.0 >= start.0 && end.1 >= start.1
        && (end.0 - start.0 + 1) * (end.1 - start.1 + 1) <= 10000
}

fn value(value: &Value) -> bool {
    if value.is_number() || value.is_boolean() || value.is_null() { return true; }
    let Some(text) = value.as_str().filter(|s| s.len() <= 4096) else { return false; };
    let Some(formula) = text.trim_start().strip_prefix('=') else { return true; };
    if formula.is_empty() || !formula.bytes().all(|c| c.is_ascii_alphanumeric() || b" +-*/^().,:=<>%\t\r\n".contains(&c)) { return false; }
    for token in formula.split(|c: char| !c.is_ascii_alphanumeric() && c != ':').filter(|s| !s.is_empty()) {
        if token.contains(':') {
            if !range(token) { return false; }
            continue;
        }
        if token.bytes().all(|c| c.is_ascii_digit()) { continue; }
        if cell(token).is_some() { continue; }
        if !["SUM", "AVERAGE", "MIN", "MAX", "COUNT", "ROUND", "ABS", "TRUE", "FALSE"].contains(&token.to_ascii_uppercase().as_str()) {
            return false;
        }
    }
    true
}

pub fn validate(tool: &str, args: &Value) -> Result<(), &'static str> {
    let map = args.as_object().ok_or("GridCraft arguments must be an object")?;
    let allowed = allowed_keys(tool);
    if allowed.is_empty() { return Err("GridCraft tool is outside creation primitives"); }
    if map.keys().any(|k| !allowed.contains(&k.as_str())) { return Err("Unsupported GridCraft argument"); }
    for key in ["doc", "window"] {
        if map.get(key).is_some_and(|v| v.as_u64().is_none()) { return Err("Invalid workbook selector"); }
    }
    for key in ["formatted", "formulas", "parse"] {
        if map.get(key).is_some_and(|v| !v.is_boolean()) { return Err("Expected GridCraft boolean flag"); }
    }
    let valid = match tool {
        "new_workbook" => map.get("sample").is_none_or(|v| matches!(v.as_str(), Some("budget" | "sales" | "grades"))),
        "inspect_workbook" => true,
        "get_cell" => args["cell"].as_str().and_then(cell).is_some(),
        "set_cell" => args["cell"].as_str().and_then(cell).is_some() && map.get("input").is_some_and(|v| !v.is_null() && value(v)),
        "read_range" => args["range"].as_str().is_some_and(range),
        "write_range" => {
            let start = args["range"].as_str().and_then(cell);
            let rows = args["values"].as_array();
            match (start, rows) {
                (Some((x, y)), Some(rows)) if !rows.is_empty() && rows.len() <= 10000 => {
                    let mut count = 0;
                    y + rows.len() as u64 - 1 <= 10000 && rows.iter().all(|row| row.as_array().is_some_and(|cells| {
                        count += cells.len();
                        !cells.is_empty() && count <= 10000 && x + cells.len() as u64 - 1 <= 256 && cells.iter().all(value)
                    }))
                }, _ => false,
            }
        },
        "save_workbook" => args["path"].as_str().is_some_and(|s| matches!(std::path::Path::new(s).extension().and_then(|e|e.to_str()), Some("xlsx" | "csv" | "tsv" | "json" | "pdf" | "html"))),
        _ => false,
    };
    if valid { Ok(()) } else { Err("GridCraft requires bounded A1 ranges, local arithmetic formulas and explicit supported export paths") }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    #[test]
    fn rejects_external_functions_imports_and_oversized_ranges() {
        for formula in ["=WEBSERVICE(A1)", "='other.xlsx'!A1", "=SUM(Sheet2!A1)", "=HYPERLINK(A1)", "=SUM([other]A1)", "=SUM(A1:IV10000)"] {
            assert!(validate("set_cell", &json!({"cell":"A1","input":formula})).is_err());
        }
        assert!(validate("set_cell", &json!({"cell":"B3","input":"=SUM(B1:B2)*2"})).is_ok());
        assert!(validate("read_range", &json!({"range":"A1:B5000"})).is_ok());
        for range in ["A:A", "A1:B5001", "Sheet1!A1", "A0", "IW1", "A10001"] {
            assert!(validate("read_range", &json!({"range":range})).is_err());
        }
        assert!(validate("write_range", &json!({"range":"IV10000","values":[[1,2]]})).is_err());
        assert!(validate("write_range", &json!({"range":"A1","values":[["Item",4],["Cost",6]]})).is_ok());
        assert!(validate("open_workbook", &json!({"path":"book.xlsx"})).is_err());
        assert!(validate("save_workbook", &json!({})).is_err());
        assert!(validate("save_workbook", &json!({"path":"book.xlsm"})).is_err());
    }
}
