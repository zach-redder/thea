//! Mirrors packages/thea-contracts/src/thea_contracts/desktop.py. Change that first.

use serde::{Deserialize, Serialize};
use serde_json::Value;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Action {
    Open,
    Read,
    Screenshot,
    Command,
    Input,
    Code,
}

pub const EVERY_ACTION: [Action; 6] =
    [Action::Open, Action::Read, Action::Screenshot, Action::Command, Action::Input, Action::Code];

fn yes() -> bool {
    true
}

/// Agent -> app.
#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum FromAgent {
    DesktopRequest {
        id: String,
        action: Action,
        #[serde(default)]
        arguments: Value,
        /// She has read text other people wrote, so nothing counts as harmless.
        #[serde(default = "yes")]
        careful: bool,
    },
    DesktopCancel {
        request_id: String,
    },
    DesktopNote {
        title: String,
        body: String,
    },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Done,
    Denied,
    Timeout,
    Error,
}

/// App -> agent.
#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum ToAgent {
    DesktopHello {
        computer: String,
        actions: Vec<Action>,
    },
    DesktopResult {
        request_id: String,
        status: Status,
        asked: bool,
        output: String,
        #[serde(skip_serializing_if = "Option::is_none")]
        image: Option<String>,
    },
    DesktopReport {
        request_id: String,
        ok: bool,
        output: String,
    },
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn reads_what_the_agent_sends_extra_fields_included() {
        let raw = json!({"id": "a1", "created_at": "2026-12-24T00:00:00Z", "kind": "desktop_request",
                         "action": "open", "arguments": {"kind": "url", "target": "https://example.com"}});
        let FromAgent::DesktopRequest { id, action, careful, .. } = serde_json::from_value(raw).unwrap() else {
            panic!("not a request")
        };
        assert_eq!((id.as_str(), action), ("a1", Action::Open));
        assert!(careful, "an agent that doesn't say counts as careful");
    }

    #[test]
    fn an_action_it_does_not_know_is_not_read() {
        let raw = json!({"id": "a1", "kind": "desktop_request", "action": "format_disk"});
        assert!(serde_json::from_value::<FromAgent>(raw).is_err());
    }

    #[test]
    fn writes_what_the_contract_expects() {
        let result = ToAgent::DesktopResult {
            request_id: "a1".into(),
            status: Status::Done,
            asked: true,
            output: "ok".into(),
            image: None,
        };
        assert_eq!(
            serde_json::to_value(result).unwrap(),
            json!({"kind": "desktop_result", "request_id": "a1", "status": "done", "asked": true, "output": "ok"})
        );
    }
}
