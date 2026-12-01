//! Process-local limits and grants for explicitly configured agent-as-tool calls.
//! Session identifiers are opaque live-session identities, not reusable names.
//! This ledger never sends prompts, changes provider permissions or retries work.
use std::collections::{HashMap, HashSet};
use serde::Deserialize;
use serde_json::{json, Value};

const MAX_TOOLS: usize = 128;
const MAX_GRANTS: usize = 1024;
const MAX_RUNS: usize = 128;
const MAX_CALLS: usize = 4096;
const MAX_CALLS_PER_RUN: usize = 128;
const MAX_RESULT: usize = 64 * 1024;

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
struct Tool { name: String, target: String, instructions: String, max_calls_per_run: u8 }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Grant { parent: String, tool: String }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Parent { parent: String }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct RunId { run_id: u64 }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Reserve { run_id: u64, tool: String, input: String }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Finish { call_id: u64, status: String, result: String }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ToolName { name: String }
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SessionId { session: String }
struct Run { parent: String, used: HashMap<String, u8>, limits: HashMap<String, u8>, count: usize, failed: bool }
struct Call { run_id: u64, parent: String, tool: String, target: String, finished: bool, deliver: bool }

#[derive(Default)]
pub struct AgentTools {
    tools: HashMap<String, Tool>,
    grants: HashSet<(String, String)>,
    runs: HashMap<u64, Run>,
    calls: HashMap<u64, Call>,
    next_run: u64,
    next_call: u64,
}

fn decode<T: serde::de::DeserializeOwned>(value: Value) -> Result<T, &'static str> {
    serde_json::from_value(value).map_err(|_| "invalid agent-tool fields")
}
fn session(value: &str) -> Result<(), &'static str> {
    if value.is_empty() || value.len() > 128 || value.chars().any(char::is_control) {
        Err("agent-tool session identity must be 1 to 128 bytes without controls")
    } else { Ok(()) }
}
fn tool_name(value: &str) -> Result<(), &'static str> {
    if value.is_empty() || value.len() > 64 || !value.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-') {
        Err("agent-tool name must be 1 to 64 ASCII letters, digits, hyphens or underscores")
    } else { Ok(()) }
}
fn text(value: &str, limit: usize) -> Result<(), &'static str> {
    if value.len() > limit || value.chars().any(|c| c.is_control() && !matches!(c, '\n' | '\r' | '\t')) {
        Err("agent-tool text exceeds its limit or contains unsupported controls")
    } else { Ok(()) }
}

impl AgentTools {
    pub fn call(&mut self, method: &str, params: Value) -> Result<Value, &'static str> {
        match method {
            "agent_tool.register" => {
                let tool: Tool = decode(params)?;
                tool_name(&tool.name)?; session(&tool.target)?; text(&tool.instructions, 16 * 1024)?;
                if !(1..=20).contains(&tool.max_calls_per_run) { return Err("agent-tool max_calls_per_run must be 1 to 20"); }
                if self.tools.contains_key(&tool.name) { return Err("agent-tool already registered; remove it explicitly before replacing"); }
                if self.tools.len() >= MAX_TOOLS { return Err("agent-tool registration limit reached"); }
                let name = tool.name.clone(); self.tools.insert(name.clone(), tool);
                Ok(json!({"name":name,"registered":true,"permission_granted":false}))
            }
            "agent_tool.grant" => {
                let grant: Grant = decode(params)?; session(&grant.parent)?; tool_name(&grant.tool)?;
                let target = &self.tools.get(&grant.tool).ok_or("unknown agent-tool")?.target;
                if target == &grant.parent { return Err("an agent cannot call itself as a tool"); }
                if self.reaches(target, &grant.parent) { return Err("agent-tool grant would create a cycle"); }
                let edge = (grant.parent.clone(), grant.tool.clone());
                if !self.grants.contains(&edge) && self.grants.len() >= MAX_GRANTS { return Err("agent-tool grant limit reached"); }
                self.grants.insert(edge);
                Ok(json!({"parent":grant.parent,"tool":grant.tool,"granted":true}))
            }
            "agent_tool.revoke" => {
                let grant: Grant = decode(params)?; session(&grant.parent)?; tool_name(&grant.tool)?;
                self.grants.remove(&(grant.parent.clone(), grant.tool.clone()));
                for call in self.calls.values_mut() {
                    if call.parent == grant.parent && call.tool == grant.tool { call.deliver = false; }
                }
                Ok(json!({"revoked":true,"in_flight_work_cancelled":false}))
            }
            "agent_tool.remove" => {
                let name: ToolName = decode(params)?; tool_name(&name.name)?;
                self.tools.remove(&name.name).ok_or("unknown agent-tool")?;
                self.grants.retain(|(_, tool)| tool != &name.name);
                for call in self.calls.values_mut() { if call.tool == name.name { call.deliver = false; } }
                Ok(json!({"removed":true,"in_flight_work_cancelled":false}))
            }
            "agent_tool.list" => {
                let parent: Parent = decode(params)?; session(&parent.parent)?;
                let mut tools: Vec<_> = self.grants.iter().filter(|(p, _)| p == &parent.parent)
                    .filter_map(|(_, name)| self.tools.get(name)).map(|tool| json!({"name":tool.name,
                        "target":tool.target,"instructions_bytes":tool.instructions.len(),"max_calls_per_run":tool.max_calls_per_run})).collect();
                tools.sort_by(|a,b| a["name"].as_str().cmp(&b["name"].as_str()));
                Ok(json!({"tools":tools}))
            }
            "agent_tool.run_start" => {
                let parent: Parent = decode(params)?; session(&parent.parent)?;
                if self.runs.values().any(|run| run.parent == parent.parent) { return Err("agent-tool parent already has an active run"); }
                if self.runs.len() >= MAX_RUNS { return Err("agent-tool active run limit reached"); }
                self.next_run = self.next_run.checked_add(1).ok_or("agent-tool run identifiers exhausted")?;
                self.runs.insert(self.next_run, Run { parent: parent.parent, used: HashMap::new(), limits:HashMap::new(), count:0, failed:false });
                Ok(json!({"run_id":self.next_run}))
            }
            "agent_tool.reserve" => {
                let reserve: Reserve = decode(params)?; tool_name(&reserve.tool)?; text(&reserve.input, 32 * 1024)?;
                let run = self.runs.get(&reserve.run_id).ok_or("unknown or ended agent-tool run")?;
                if run.failed { return Err("agent-tool run stopped after a failed call"); }
                if !self.grants.contains(&(run.parent.clone(), reserve.tool.clone())) { return Err("agent-tool is not granted to this parent"); }
                let tool = self.tools.get(&reserve.tool).ok_or("unknown agent-tool")?;
                if self.calls.values().any(|call| !call.finished && call.target == tool.target) {
                    return Err("agent-tool target has an unresolved call; do not retry uncertain work");
                }
                let used = *run.used.get(&tool.name).unwrap_or(&0);
                let limit = run.limits.get(&tool.name).copied().unwrap_or(tool.max_calls_per_run).min(tool.max_calls_per_run);
                if used >= limit || run.count >= MAX_CALLS_PER_RUN { return Err("agent-tool run call budget exhausted"); }
                if self.calls.len() >= MAX_CALLS { return Err("agent-tool call ledger limit reached; finish or end existing runs"); }
                let call_id = self.next_call.checked_add(1).ok_or("agent-tool call identifiers exhausted")?;
                let prompt = if tool.instructions.is_empty() { reserve.input } else {
                    format!("{}\n\nTask input:\n{}", tool.instructions, reserve.input)
                };
                let target = tool.target.clone();
                let parent = run.parent.clone();
                let run = self.runs.get_mut(&reserve.run_id).expect("validated run");
                run.used.insert(tool.name.clone(), used + 1); run.limits.insert(tool.name.clone(), limit); run.count += 1;
                self.next_call = call_id;
                self.calls.insert(call_id, Call { run_id:reserve.run_id, parent, tool:tool.name.clone(),
                    target:target.clone(), finished:false, deliver:true });
                Ok(json!({"call_id":call_id,"target":target,"prompt":prompt,"remaining":limit-used-1,
                    "reserved":true,"sent":false}))
            }
            "agent_tool.finish" => {
                let finish: Finish = decode(params)?; text(&finish.result, MAX_RESULT)?;
                if !matches!(finish.status.as_str(), "success" | "error") { return Err("agent-tool finish status must be success or error with observed terminal outcome"); }
                let call = self.calls.get_mut(&finish.call_id).ok_or("unknown agent-tool call")?;
                if call.finished { return Err("agent-tool call already finished; do not repeat delivery"); }
                call.finished = true;
                let active = self.runs.contains_key(&call.run_id);
                let deliver = call.deliver && active;
                if finish.status == "error" {
                    if let Some(run) = self.runs.get_mut(&call.run_id) { run.failed = true; }
                }
                if !active { self.calls.remove(&finish.call_id); }
                Ok(json!({"call_id":finish.call_id,"status":finish.status,"deliver":deliver,
                    "result":if deliver { Some(finish.result) } else { None }}))
            }
            "agent_tool.run_end" => {
                let run: RunId = decode(params)?;
                self.end(run.run_id)?;
                Ok(json!({"ended":true,"in_flight_work_cancelled":false}))
            }
            "agent_tool.run_status" => {
                let id: RunId = decode(params)?;
                let run = self.runs.get(&id.run_id).ok_or("unknown or ended agent-tool run")?;
                let mut pending: Vec<_> = self.calls.iter().filter(|(_,call)| call.run_id == id.run_id && !call.finished)
                    .map(|(id,call)| json!({"call_id":id,"tool":call.tool,"target":call.target,"delivery_allowed":call.deliver})).collect();
                pending.sort_by_key(|value| value["call_id"].as_u64());
                Ok(json!({"run_id":id.run_id,"parent":run.parent,"failed":run.failed,"calls_reserved":run.count,
                    "used":run.used,"limits":run.limits,"pending":pending}))
            }
            "agent_tool.session_close" => {
                let closed: SessionId = decode(params)?; session(&closed.session)?;
                let runs: Vec<_> = self.runs.iter().filter(|(_,run)| run.parent == closed.session).map(|(id,_)| *id).collect();
                for id in runs { self.end(id)?; }
                let tools: HashSet<_> = self.tools.iter().filter(|(_,tool)| tool.target == closed.session).map(|(name,_)| name.clone()).collect();
                self.tools.retain(|name,_| !tools.contains(name));
                self.grants.retain(|(parent,name)| parent != &closed.session && !tools.contains(name));
                // Caller must only report closure once actual child work has
                // stopped. Remaining calls cannot deliver into another parent.
                for call in self.calls.values_mut() {
                    if call.parent == closed.session { call.deliver = false; }
                    if call.target == closed.session {
                        call.finished = true; call.deliver = false;
                        if let Some(run) = self.runs.get_mut(&call.run_id) { run.failed = true; }
                    }
                }
                self.calls.retain(|_,call| !call.finished || self.runs.contains_key(&call.run_id));
                Ok(json!({"closed":true}))
            }
            _ => Err("unknown agent-tool operation"),
        }
    }
    fn end(&mut self, run_id: u64) -> Result<(), &'static str> {
        self.runs.remove(&run_id).ok_or("unknown or ended agent-tool run")?;
        // Keep unresolved target reservations. Late finish is cleanup-only,
        // never delivery to an ended run. Budgets are never refunded.
        self.calls.retain(|_,call| call.run_id != run_id || !call.finished);
        for call in self.calls.values_mut() { if call.run_id == run_id { call.deliver = false; } }
        Ok(())
    }
    fn reaches(&self, from: &str, destination: &str) -> bool {
        let mut pending = vec![from.to_string()]; let mut visited = HashSet::new();
        while let Some(node) = pending.pop() {
            if node == destination { return true; }
            if !visited.insert(node.clone()) { continue; }
            for (parent, name) in &self.grants {
                if parent == &node { if let Some(tool) = self.tools.get(name) { pending.push(tool.target.clone()); } }
            }
            // Revoking a grant does not stop work already underway. Retain its
            // dependency edge until a terminal outcome is observed.
            for call in self.calls.values() {
                if !call.finished && call.parent == node { pending.push(call.target.clone()); }
            }
        }
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn register(ledger: &mut AgentTools, name: &str, target: &str, budget: u8) {
        ledger.call("agent_tool.register", json!({"name":name,"target":target,"instructions":"Review only","max_calls_per_run":budget})).unwrap();
    }
    fn grant(ledger: &mut AgentTools, parent: &str, tool: &str) {
        ledger.call("agent_tool.grant", json!({"parent":parent,"tool":tool})).unwrap();
    }
    fn start(ledger: &mut AgentTools, parent: &str) -> u64 {
        ledger.call("agent_tool.run_start", json!({"parent":parent})).unwrap()["run_id"].as_u64().unwrap()
    }
    fn reserve(ledger: &mut AgentTools, run: u64, tool: &str) -> Result<Value, &'static str> {
        ledger.call("agent_tool.reserve", json!({"run_id":run,"tool":tool,"input":"Inspect this"}))
    }
    fn finish(ledger: &mut AgentTools, call: &Value, status: &str) -> Result<Value, &'static str> {
        ledger.call("agent_tool.finish", json!({"call_id":call["call_id"],"status":status,"result":"Observed result"}))
    }
    #[test]
    fn once_budget_consumed_before_send_and_never_refunded() {
        let mut ledger=AgentTools::default(); register(&mut ledger,"review","child-1",1); grant(&mut ledger,"parent-1","review");
        let run=start(&mut ledger,"parent-1"); let call=reserve(&mut ledger,run,"review").unwrap();
        assert_eq!(call["sent"],false); assert_eq!(call["remaining"],0);
        let status=ledger.call("agent_tool.run_status",json!({"run_id":run})).unwrap();
        assert_eq!(status["calls_reserved"],1); assert_eq!(status["used"]["review"],1);
        assert_eq!(status["pending"][0]["call_id"],call["call_id"]);
        assert!(reserve(&mut ledger,run,"review").is_err());
        assert_eq!(finish(&mut ledger,&call,"success").unwrap()["deliver"],true);
        assert!(reserve(&mut ledger,run,"review").unwrap_err().contains("budget"));
        assert!(finish(&mut ledger,&call,"success").is_err());
    }
    #[test]
    fn grants_are_isolated_and_cycles_rejected() {
        let mut ledger=AgentTools::default(); register(&mut ledger,"a","a-1",2); register(&mut ledger,"b","b-1",2); register(&mut ledger,"c","c-1",2);
        assert!(ledger.call("agent_tool.grant",json!({"parent":"a-1","tool":"a"})).is_err());
        grant(&mut ledger,"a-1","b"); grant(&mut ledger,"b-1","c");
        assert!(ledger.call("agent_tool.grant",json!({"parent":"c-1","tool":"a"})).unwrap_err().contains("cycle"));
        let other=start(&mut ledger,"other-1"); assert!(reserve(&mut ledger,other,"b").is_err());
        assert_eq!(ledger.call("agent_tool.list",json!({"parent":"other-1"})).unwrap()["tools"],json!([]));
    }
    #[test]
    fn ended_runs_block_uncertain_retries_and_late_results_cannot_deliver() {
        let mut ledger=AgentTools::default(); register(&mut ledger,"review","child-1",3); grant(&mut ledger,"parent-1","review");
        let run=start(&mut ledger,"parent-1"); let call=reserve(&mut ledger,run,"review").unwrap();
        ledger.call("agent_tool.run_end",json!({"run_id":run})).unwrap();
        let next=start(&mut ledger,"parent-1"); assert!(reserve(&mut ledger,next,"review").unwrap_err().contains("unresolved"));
        assert_eq!(finish(&mut ledger,&call,"success").unwrap()["deliver"],false);
        let call=reserve(&mut ledger,next,"review").unwrap(); finish(&mut ledger,&call,"error").unwrap();
        assert!(reserve(&mut ledger,next,"review").unwrap_err().contains("failed"));
    }
    #[test]
    fn closure_and_revocation_do_not_rebind_or_deliver_stale_calls() {
        let mut ledger=AgentTools::default(); register(&mut ledger,"review","child-1",3); grant(&mut ledger,"parent-1","review");
        let run=start(&mut ledger,"parent-1"); let call=reserve(&mut ledger,run,"review").unwrap();
        ledger.call("agent_tool.revoke",json!({"parent":"parent-1","tool":"review"})).unwrap();
        assert_eq!(finish(&mut ledger,&call,"success").unwrap()["deliver"],false);
        assert!(reserve(&mut ledger,run,"review").is_err());
        ledger.call("agent_tool.session_close",json!({"session":"child-1"})).unwrap();
        register(&mut ledger,"review","child-2",3);
        assert!(reserve(&mut ledger,run,"review").is_err());
    }
    #[test]
    fn text_and_loop_budgets_are_bounded() {
        let mut ledger=AgentTools::default();
        assert!(ledger.call("agent_tool.register",json!({"name":"review","target":"child","instructions":"","max_calls_per_run":21})).is_err());
        register(&mut ledger,"review","child",2); grant(&mut ledger,"parent","review"); let run=start(&mut ledger,"parent");
        for _ in 0..2 { let call=reserve(&mut ledger,run,"review").unwrap(); finish(&mut ledger,&call,"success").unwrap(); }
        assert!(reserve(&mut ledger,run,"review").is_err());
        assert!(ledger.call("agent_tool.reserve",json!({"run_id":run,"tool":"review","input":"x".repeat(32*1024+1)})).is_err());
    }
    #[test]
    fn reconfiguration_cannot_erase_in_flight_cycle_edges_or_expand_used_run_budget() {
        let mut ledger=AgentTools::default(); register(&mut ledger,"child","child-1",1); register(&mut ledger,"parent","parent-1",1);
        grant(&mut ledger,"parent-1","child"); let run=start(&mut ledger,"parent-1"); let call=reserve(&mut ledger,run,"child").unwrap();
        ledger.call("agent_tool.revoke",json!({"parent":"parent-1","tool":"child"})).unwrap();
        assert!(ledger.call("agent_tool.grant",json!({"parent":"child-1","tool":"parent"})).unwrap_err().contains("cycle"));
        finish(&mut ledger,&call,"success").unwrap();
        ledger.call("agent_tool.remove",json!({"name":"child"})).unwrap();
        register(&mut ledger,"child","child-1",20); grant(&mut ledger,"parent-1","child");
        assert!(reserve(&mut ledger,run,"child").unwrap_err().contains("budget"));
    }
}
