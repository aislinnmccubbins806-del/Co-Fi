//! Bounded, content-free lifecycle records for one command run.
//!
//! This ledger is not an authorization gate. Its owner must coordinate it
//! with `CommandGate` and the runner before exposing input through a service.
use std::collections::HashMap;
use serde::Serialize;

const MAX_RECORDS: usize = 64;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum InputState {
    Pending,
    Approved,
    Queued,
    PipeWritten,
    Denied,
    Withdrawn,
    Invalidated,
    Unknown,
}

impl InputState {
    fn terminal(self) -> bool {
        matches!(self, Self::PipeWritten | Self::Denied | Self::Withdrawn | Self::Invalidated | Self::Unknown)
    }
}

/// A separate instance is owned by each live run and retained through its
/// release. IDs and outcomes only: input bytes never enter this structure.
#[derive(Default)]
pub struct InputLedger { records: HashMap<u64, InputState>, closed: bool }

impl InputLedger {
    pub fn has_capacity(&self) -> bool { !self.closed && self.records.len() < MAX_RECORDS }
    pub fn insert(&mut self, id: u64, state: InputState) -> Result<(), &'static str> {
        if self.closed { return Err("input ledger is closed"); }
        if !matches!(state, InputState::Pending | InputState::Approved | InputState::Denied) {
            return Err("invalid initial input state");
        }
        if self.records.len() >= MAX_RECORDS { return Err("input result limit reached; acknowledge completed requests"); }
        if self.records.contains_key(&id) { return Err("duplicate input request"); }
        self.records.insert(id, state);
        Ok(())
    }

    pub fn state(&self, id: u64) -> Result<InputState, &'static str> {
        self.records.get(&id).copied().ok_or("unknown input request")
    }

    pub fn transition(&mut self, id: u64, next: InputState) -> Result<(), &'static str> {
        let current = self.records.get_mut(&id).ok_or("unknown input request")?;
        let valid = matches!((*current, next),
            (InputState::Pending, InputState::Approved | InputState::Denied | InputState::Withdrawn | InputState::Invalidated)
            | (InputState::Approved, InputState::Queued | InputState::Withdrawn | InputState::Invalidated)
            | (InputState::Queued, InputState::PipeWritten | InputState::Unknown));
        if !valid { return Err("invalid input state transition"); }
        *current = next;
        Ok(())
    }

    /// On termination an unconfirmed queued write may have partially reached
    /// the pipe. It must never become a definite denial or be retried.
    pub fn close(&mut self) {
        self.closed = true;
        for state in self.records.values_mut() {
            *state = match *state {
                InputState::Pending | InputState::Approved => InputState::Invalidated,
                InputState::Queued => InputState::Unknown,
                terminal => terminal,
            };
        }
    }

    pub fn invalidate_unsent(&mut self) {
        for state in self.records.values_mut() {
            if matches!(*state, InputState::Pending | InputState::Approved) { *state = InputState::Invalidated; }
        }
    }

    pub fn acknowledge(&mut self, id: u64) -> Result<(), &'static str> {
        if !self.state(id)?.terminal() { return Err("input request is not finished"); }
        self.records.remove(&id);
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn retains_outcomes_until_acknowledged_and_never_replays() {
        let mut ledger = InputLedger::default();
        ledger.insert(1, InputState::Pending).unwrap();
        assert!(ledger.acknowledge(1).is_err());
        assert!(ledger.transition(1, InputState::PipeWritten).is_err());
        ledger.transition(1, InputState::Approved).unwrap();
        ledger.transition(1, InputState::Queued).unwrap();
        ledger.transition(1, InputState::PipeWritten).unwrap();
        assert!(ledger.transition(1, InputState::Queued).is_err());
        assert_eq!(ledger.state(1).unwrap(), InputState::PipeWritten);
        ledger.acknowledge(1).unwrap();
        assert!(ledger.state(1).is_err());
    }

    #[test]
    fn close_preserves_final_results_and_marks_queued_writes_unknown() {
        let mut ledger = InputLedger::default();
        ledger.insert(1, InputState::Pending).unwrap();
        ledger.insert(2, InputState::Approved).unwrap();
        ledger.insert(3, InputState::Approved).unwrap();
        ledger.transition(3, InputState::Queued).unwrap();
        ledger.insert(4, InputState::Denied).unwrap();
        ledger.close();
        assert_eq!(ledger.state(1).unwrap(), InputState::Invalidated);
        assert_eq!(ledger.state(2).unwrap(), InputState::Invalidated);
        assert_eq!(ledger.state(3).unwrap(), InputState::Unknown);
        assert_eq!(ledger.state(4).unwrap(), InputState::Denied);
        assert!(ledger.transition(3, InputState::PipeWritten).is_err());
        assert!(ledger.insert(5, InputState::Pending).is_err());
    }

    #[test]
    fn capacity_cannot_evict_unread_or_live_results() {
        let mut ledger = InputLedger::default();
        for id in 0..MAX_RECORDS as u64 { ledger.insert(id, InputState::Denied).unwrap(); }
        assert!(ledger.insert(100, InputState::Pending).is_err());
        ledger.acknowledge(0).unwrap();
        ledger.insert(100, InputState::Pending).unwrap();
        assert!(ledger.insert(100, InputState::Pending).is_err());
    }
}
