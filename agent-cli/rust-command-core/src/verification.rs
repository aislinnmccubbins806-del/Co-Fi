//! Validate imported startup observations, never execute them or certify their origin.
use serde_json::{json, Value};

const FIELDS: [&str; 7] = ["version", "check", "provider", "scope", "steps", "profile_lookup", "model_prompt_sent"];
const STEPS: [&str; 4] = ["process_start", "initialize", "session_new", "cleanup"];

pub fn inspect(report: Value) -> Result<Value, &'static str> {
    let object = report.as_object().ok_or("verification report must be an object")?;
    if object.len() != FIELDS.len() || FIELDS.iter().any(|key| !object.contains_key(*key)) {
        return Err("invalid verification report fields");
    }
    let expected_steps = match report["check"].as_str() {
        Some("acp_startup") => STEPS,
        Some("codex_startup") => ["process_start", "initialize", "thread_start", "cleanup"],
        _ => return Err("unsupported verification report contract"),
    };
    if report["version"].as_u64() != Some(1)
        || report["scope"] != "local_process" || report["model_prompt_sent"] != false {
        return Err("unsupported verification report contract");
    }
    let provider = report["provider"].as_str().ok_or("invalid verification provider")?;
    if provider.is_empty() || provider.len() > 64
        || !provider.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-' || b == b'_') {
        return Err("invalid verification provider");
    }
    if !matches!(report["profile_lookup"].as_str(), Some("available" | "unavailable" | "unsupported" | "unknown")) {
        return Err("invalid profile lookup status");
    }
    let steps = report["steps"].as_array().ok_or("invalid verification steps")?;
    if steps.len() != STEPS.len() { return Err("invalid verification step count"); }
    let mut preceding_passed = true;
    let mut all_passed = true;
    let mut any_failed = false;
    for (index, (step, name)) in steps.iter().zip(expected_steps).enumerate() {
        let fields = step.as_object().ok_or("invalid verification step")?;
        if fields.len() != 2 || step["name"] != name || !fields.contains_key("status") {
            return Err("invalid verification step fields or order");
        }
        let status = step["status"].as_str().ok_or("invalid verification step status")?;
        if !matches!(status, "passed" | "failed" | "not_run") { return Err("invalid verification step status"); }
        if index < 3 {
            if !preceding_passed && status != "not_run" { return Err("inconsistent verification step progression"); }
            preceding_passed = status == "passed";
        }
        all_passed &= status == "passed";
        any_failed |= status == "failed";
    }
    // Echo only the validated fixed-shape report. A caller-supplied report is
    // evidence to inspect, not proof of service authentication or provenance.
    let mut summary = report;
    summary["evidence"] = json!("imported_report");
    summary["startup_status"] = json!(if all_passed { "passed" } else if any_failed { "failed" } else { "unknown" });
    Ok(summary)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn report() -> Value {
        json!({"version":1,"check":"acp_startup","provider":"kiro","scope":"local_process",
            "steps":STEPS.map(|name| json!({"name":name,"status":"passed"})),
            "profile_lookup":"available","model_prompt_sent":false})
    }
    #[test]
    fn codex_requires_its_own_step_names() {
        let mut value = report();
        value["check"] = json!("codex_startup");
        assert!(inspect(value.clone()).is_err());
        value["steps"][2]["name"] = json!("thread_start");
        value["profile_lookup"] = json!("unknown");
        assert_eq!(inspect(value).unwrap()["startup_status"], "passed");
    }
    #[test]
    fn classifies_only_reported_startup_observations() {
        let result = inspect(report()).unwrap();
        assert_eq!(result["startup_status"], "passed");
        assert_eq!(result["evidence"], "imported_report");
        assert!(result.get("authenticated").is_none());
        let mut failed = report();
        failed["steps"][1]["status"] = json!("failed");
        failed["steps"][2]["status"] = json!("not_run");
        assert_eq!(inspect(failed).unwrap()["startup_status"], "failed");
        let mut unknown = report();
        for step in unknown["steps"].as_array_mut().unwrap() { step["status"] = json!("not_run"); }
        assert_eq!(inspect(unknown).unwrap()["startup_status"], "unknown");
    }
    #[test]
    fn rejects_credentials_extra_fields_bad_versions_and_impossible_order() {
        for (key, value) in [("credential", json!("secret")), ("version", json!(true)),
            ("version", json!(1.0)), ("version", json!(2)), ("model_prompt_sent", json!(true)),
            ("scope", json!("authenticated")), ("provider", json!("x".repeat(65))),
            ("provider", json!("kiro\n")), ("profile_lookup", json!("maybe"))] {
            let mut invalid = report(); invalid[key] = value;
            assert!(inspect(invalid).is_err(), "accepted {key}");
        }
        let mut invalid = report(); invalid["steps"][0]["command"] = json!("execute me");
        assert!(inspect(invalid).is_err());
        let mut invalid = report(); invalid["steps"][0]["status"] = json!("failed");
        assert!(inspect(invalid).is_err());
        let mut invalid = report(); invalid["steps"][2]["name"] = json!("initialize");
        assert!(inspect(invalid).is_err());
    }
}
