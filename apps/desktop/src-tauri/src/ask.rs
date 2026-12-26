//! The question in front of what needs a yes. Its page ships with the app and is the only one that may answer, apart
//! from Zach saying yes or no out loud, which the agent passes on (ADR 0025). No answer is a no.

use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager, State, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use thea_bridge::policy::Plan;
use tokio::sync::oneshot;

pub const TIME_TO_ANSWER: Duration = Duration::from_secs(90);
/// A yes sooner than this was meant for whatever was under the pointer before the window appeared.
const TOO_SOON: Duration = Duration::from_millis(600);

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Question {
    id: String,
    title: &'static str,
    detail: String,
    seconds: u64,
}

struct Open {
    question: Question,
    since: Instant,
    answer: oneshot::Sender<bool>,
}

#[derive(Default)]
pub struct Desk(Mutex<Option<Open>>);

impl Desk {
    fn put(&self, id: &str, plan: &Plan) -> oneshot::Receiver<bool> {
        let (answer, heard) = oneshot::channel();
        let question =
            Question { id: id.into(), title: plan.title(), detail: plan.detail(), seconds: TIME_TO_ANSWER.as_secs() };
        *self.lock() = Some(Open { question, since: Instant::now(), answer });
        heard
    }

    fn lock(&self) -> std::sync::MutexGuard<'_, Option<Open>> {
        self.0.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// A question is on the screen.
    pub fn asking(&self) -> bool {
        self.lock().is_some()
    }

    /// Whether the question is settled by this. A hasty yes isn't.
    fn answer(&self, id: &str, yes: bool, now: Instant) -> bool {
        let mut open = self.lock();
        match open.as_ref() {
            Some(o) if o.question.id == id && !(yes && now.duration_since(o.since) < TOO_SOON) => {}
            _ => return false,
        }
        if let Some(o) = open.take() {
            let _ = o.answer.send(yes);
        }
        true
    }
}

#[tauri::command]
pub fn pending(desk: State<'_, Desk>) -> Option<Question> {
    desk.lock()
        .as_ref()
        .map(|o| Question { seconds: TIME_TO_ANSWER.saturating_sub(o.since.elapsed()).as_secs(), ..o.question.clone() })
}

#[tauri::command]
pub fn decide(window: WebviewWindow, desk: State<'_, Desk>, id: String, yes: bool) {
    if desk.answer(&id, yes, Instant::now()) {
        let _ = window.hide();
    }
}

/// Said instead of clicked. `ask` hides the window.
pub fn answered_aloud(app: &AppHandle, id: &str, yes: bool) {
    app.state::<Desk>().answer(id, yes, Instant::now());
}

/// Clears the question and hides the window however the asking ends, a stop included.
struct Tidy<'a>(&'a AppHandle);

impl Drop for Tidy<'_> {
    fn drop(&mut self) {
        *self.0.state::<Desk>().lock() = None;
        if let Some(window) = self.0.get_webview_window("ask") {
            let _ = window.hide();
        }
    }
}

/// Some(true) yes, Some(false) no, None no answer in time.
pub async fn ask(app: &AppHandle, id: &str, plan: &Plan) -> Option<bool> {
    let desk = app.state::<Desk>();
    let heard = desk.put(id, plan);
    let _tidy = Tidy(app);
    let window = app.get_webview_window("ask")?;
    let _ = window.emit_to("ask", "question", ());
    let _ = window.center();
    #[cfg(windows)]
    if let Ok(handle) = window.hwnd() {
        thea_bridge::windows::raise(handle.0 as isize); // over the hologram
    }
    let _ = window.show(); // without taking the keyboard: what you're typing can't answer it
    match tokio::time::timeout(TIME_TO_ANSWER, heard).await {
        Ok(answer) => Some(answer.unwrap_or(false)),
        Err(_) => None,
    }
}

pub fn build(app: &AppHandle) -> tauri::Result<()> {
    let window = WebviewWindowBuilder::new(app, "ask", WebviewUrl::App("ask.html".into()))
        .title("THEA is asking")
        .inner_size(560.0, 440.0)
        .decorations(false)
        .transparent(true)
        .shadow(false)
        .resizable(false)
        .minimizable(false)
        .maximizable(false)
        .always_on_top(true)
        .focused(false)
        .visible(false)
        .additional_browser_args(crate::windows::BROWSER)
        .build()?;
    let handle = app.clone();
    window.on_window_event(move |event| {
        if let tauri::WindowEvent::CloseRequested { api, .. } = event {
            api.prevent_close(); // closing it is a no
            let id = handle.state::<Desk>().lock().as_ref().map(|o| o.question.id.clone());
            if let Some(id) = id {
                handle.state::<Desk>().answer(&id, false, Instant::now());
            }
            if let Some(window) = handle.get_webview_window("ask") {
                let _ = window.hide();
            }
        }
    });
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const LATER: Duration = Duration::from_secs(2);

    #[test]
    fn only_the_question_on_screen_can_be_answered() {
        let desk = Desk::default();
        let mut heard = desk.put("a", &Plan::Screenshot { screen: 1, pointer: false });
        assert!(!desk.answer("b", true, Instant::now() + LATER));
        assert!(desk.answer("a", true, Instant::now() + LATER));
        assert_eq!(heard.try_recv(), Ok(true));
        assert!(!desk.answer("a", true, Instant::now() + LATER));
    }

    #[test]
    fn a_click_meant_for_something_else_is_not_a_yes() {
        let desk = Desk::default();
        let _heard = desk.put("a", &Plan::Screenshot { screen: 1, pointer: false });
        assert!(!desk.answer("a", true, Instant::now()));
        assert!(desk.answer("a", false, Instant::now())); // a no always counts
    }
}
