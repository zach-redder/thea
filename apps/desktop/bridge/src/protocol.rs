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
    Files,
    Windows,
}

pub const EVERY_ACTION: [Action; 8] = [
    Action::Open,
    Action::Read,
    Action::Screenshot,
    Action::Command,
    Action::Input,
    Action::Code,
    Action::Files,
    Action::Windows,
];

/// What she has read this turn that could have been written to steer her.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Caution {
    None,
    /// What was on this PC's screen or in its files.
    Screen,
    /// Mail, web pages, messages.
    #[default]
    Outside,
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
        #[serde(default)]
        caution: Caution,
    },
    DesktopCancel {
        request_id: String,
    },
    /// What Zach said to a question that's on screen (ADR 0025).
    DesktopAnswer {
        request_id: String,
        yes: bool,
    },
    DesktopNote {
        title: String,
        body: String,
        /// What it's about, by how it begins: reminder-, soon-, go-, approval-...
        #[serde(default)]
        tag: String,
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
    /// A question is on screen, so she can say it out loud too.
    DesktopAsking {
        request_id: String,
        title: String,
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
    /// What he's in now; both empty when there's nothing to tell.
    DesktopFocus {
        app: String,
        title: String,
        game: bool,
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
        let FromAgent::DesktopRequest { id, action, caution, .. } = serde_json::from_value(raw).unwrap() else {
            panic!("not a request")
        };
        assert_eq!((id.as_str(), action), ("a1", Action::Open));
        assert_eq!(caution, Caution::Outside, "an agent that doesn't say gets the most careful");
    }

    #[test]
    fn an_action_it_does_not_know_is_not_read() {
        let raw = json!({"id": "a1", "kind": "desktop_request", "action": "format_disk"});
        assert!(serde_json::from_value::<FromAgent>(raw).is_err());
    }

    #[test]
    fn a_question_can_be_answered_out_loud() {
        let asking = ToAgent::DesktopAsking { request_id: "a1".into(), title: "Run this command?".into() };
        let expected = json!({"kind": "desktop_asking", "request_id": "a1", "title": "Run this command?"});
        assert_eq!(serde_json::to_value(asking).unwrap(), expected);
        let raw = json!({"id": "b", "kind": "desktop_answer", "request_id": "a1", "yes": true});
        let answer = FromAgent::DesktopAnswer { request_id: "a1".into(), yes: true };
        assert_eq!(serde_json::from_value::<FromAgent>(raw).unwrap(), answer);
    }

    #[test]
    fn says_what_he_is_in() {
        let focus = ToAgent::DesktopFocus { app: "excel.exe".into(), title: "Budget".into(), game: false };
        let expected = json!({"kind": "desktop_focus", "app": "excel.exe", "title": "Budget", "game": false});
        assert_eq!(serde_json::to_value(focus).unwrap(), expected);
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
