//! Tool-aware file arguments and declarative styling for FigCraft.
use serde_json::{json, Value};

const PROPS: &[&str] = &["name","visible","locked","opacity","blend","x","y","width","height","rotation","fill","stroke","strokeWeight","strokeAlign","cornerRadius","clip","layout","gap","padding","mainAlign","crossAlign","wrap","sizingH","sizingV","characters","fontFamily","fontStyle","fontSize","lineHeight","letterSpacing","textAlign","textAutoResize"];

pub fn schema(native: &Value) -> Value {
    let mut properties = native["properties"].as_object().cloned().unwrap_or_default();
    // Optional variable sidecar loading is not exposed; native roots still apply.
    properties.remove("variables");
    if properties.contains_key("props") {
        let styles: serde_json::Map<String, Value> = PROPS.iter().map(|key|
            ((*key).into(), json!({"type":["string","number","boolean","null"]}))).collect();
        properties.insert("props".into(), json!({"type":"object","additionalProperties":false,"properties":styles}));
    }
    json!({"type":"object","additionalProperties":false,"properties":properties,"allOf":[native]})
}

pub fn file_arguments(tool: &str, args: &Value) -> Result<Value, &'static str> {
    let mut checked = args.clone();
    let map = checked.as_object_mut().ok_or("expected FigCraft arguments")?;
    if tool == "create_node" {
        if let Some(path) = map.remove("path") {
            let data = path.as_str().ok_or("SVG path must be text")?;
            if args["type"] != "vector" || data.is_empty() || data.len() > 16000
                || !data.bytes().all(|c| c.is_ascii_digit() || b"MmZzLlHhVvCcSsQqTtAaEe+-. ,\t\r\n".contains(&c)) {
                return Err("create_node path must be bounded SVG vector path data");
            }
        }
    }
    if let Some(document) = map.remove("document") {
        if document.is_string() {
            map.insert("document_file".into(), json!({"path":document}));
        } else if document.as_u64().is_none() {
            return Err("document must be a nonnegative id or an absolute workspace file path");
        }
    }
    if args.get("variables").is_some() { return Err("variable sidecar overrides are not exposed"); }
    if let Some(props) = args.get("props") {
        let props = props.as_object().ok_or("props must be an object")?;
        if props.iter().any(|(key,value)| !PROPS.contains(&key.as_str()) || value.is_array() || value.is_object()) {
            return Err("unsupported FigCraft property; use the exposed scalar style fields");
        }
    }
    Ok(checked)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn drawing_paths_are_not_files_but_document_selectors_are() {
        let args=json!({"type":"vector","path":"M0 0 L100 0 L50 80 Z","props":{"fill":"#94e2d5"}});
        assert!(file_arguments("create_node",&args).unwrap().get("path").is_none());
        assert_eq!(file_arguments("export",&json!({"path":"out.png"})).unwrap()["path"],"out.png");
        assert_eq!(file_arguments("inspect_document",&json!({"document":"outside.figcraft"})).unwrap()["document_file"]["path"],"outside.figcraft");
        for args in [json!({"type":"vector","path":"https://example.test"}), json!({"type":"text","path":"M0 0"}), json!({"props":{"image":"file.png"}}),json!({"props":{"fill":{"url":"x"}}}),json!({"variables":"outside.json"})] {
            assert!(file_arguments("create_node",&args).is_err());
        }
    }
}
