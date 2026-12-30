//! The one connection: out to the agent, never in. Requests are handled one at a time.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::Duration;

use futures_util::{SinkExt, StreamExt};
use serde_json::{json, Value};
use tauri::{AppHandle, Manager};
use tauri_plugin_notification::NotificationExt;
use tauri_plugin_opener::OpenerExt;
use thea_bridge::policy::{self, Plan, WindowJob};
use thea_bridge::protocol::{Action, Caution, FromAgent, Status, ToAgent, EVERY_ACTION};
use thea_bridge::{act, files, windows};
use tokio::sync::{mpsc, Notify};
use tokio_tungstenite::connect_async;
use tokio_tungstenite::tungstenite::Message;

use crate::{ask, layer, settings, tray};

const RETRY_FIRST: Duration = Duration::from_secs(2);
const RETRY_MOST: Duration = Duration::from_secs(60);
const HANDSHAKE: Duration = Duration::from_secs(10);
const ALIVE_EVERY: Duration = Duration::from_secs(30);
const LOOK_EVERY: Duration = Duration::from_secs(2);

#[derive(Default)]
pub struct Link {
    /// The settings or the access switch changed: connect again with what they are now.
    pub changed: Notify,
    coding: AtomicBool,
}

pub async fn run(app: AppHandle) {
    let mut wait = RETRY_FIRST;
    loop {
        let link = app.state::<Link>();
        let (Some(settings), Some(token)) = (settings::load(&app), settings::token()) else {
            tray::say(&app, "THEA: not connected yet");
            link.changed.notified().await;
            continue;
        };
        tokio::select! {
            connected = session(&app, &settings, &token) => {
                tray::say(&app, "THEA: can't reach her");
                if connected { wait = RETRY_FIRST; }
            }
            () = link.changed.notified() => { wait = RETRY_FIRST; continue; }
        }
        tokio::select! {
            () = tokio::time::sleep(wait) => wait = (wait * 2).min(RETRY_MOST),
            () = link.changed.notified() => wait = RETRY_FIRST,
        }
    }
}

/// One connection, from sign-in until it drops. True if it got as far as being connected.
async fn session(app: &AppHandle, settings: &settings::Settings, token: &str) -> bool {
    let Ok(Ok((socket, _))) = tokio::time::timeout(HANDSHAKE, connect_async(settings.socket())).await else {
        return false;
    };
    let (mut write, mut read) = socket.split();
    let auth = json!({"type": "auth", "token": token}).to_string();
    if write.send(Message::text(auth)).await.is_err() {
        return false;
    }
    let Ok(Some(Ok(Message::Text(first)))) = tokio::time::timeout(HANDSHAKE, read.next()).await else {
        return false;
    };
    if serde_json::from_str::<Value>(&first).ok().and_then(|v| v["type"].as_str().map(str::to_owned)).as_deref()
        != Some("ready")
    {
        return false;
    }
    let (send, mut outbox) = mpsc::unbounded_channel::<ToAgent>();
    let actions = if settings.access { EVERY_ACTION.to_vec() } else { vec![] };
    let computer = std::env::var("COMPUTERNAME").unwrap_or_else(|_| "this PC".into());
    let _ = send.send(ToAgent::DesktopHello { computer, actions });
    tray::say(app, if settings.access { "THEA: connected" } else { "THEA: connected, no access to this PC" });

    let (work, mut jobs) = mpsc::unbounded_channel::<(String, Action, Value, Caution)>();
    let cancelled = Cancelled::default();
    let access = settings.access;
    let handling = async {
        while let Some((id, action, arguments, caution)) = jobs.recv().await {
            let answer = tokio::select! {
                answer = handle(app, &id, (action, &arguments), caution, access, &send) => answer,
                () = cancelled.wait_for(&id) => continue, // the agent has moved on; dropping it ends it
            };
            let _ = send.send(answer);
        }
    };
    let writing = async {
        let mut alive = tokio::time::interval(ALIVE_EVERY);
        loop {
            let message = tokio::select! {
                Some(message) = outbox.recv() => match serde_json::to_string(&message) {
                    Ok(text) => Message::text(text),
                    Err(_) => continue,
                },
                _ = alive.tick() => Message::Ping(Vec::new().into()),
            };
            if write.send(message).await.is_err() {
                return;
            }
        }
    };
    let reading = async {
        // Pings are answered, so silence for this long means the line is dead.
        while let Ok(Some(Ok(message))) = tokio::time::timeout(ALIVE_EVERY * 3, read.next()).await {
            let Message::Text(text) = message else { continue };
            match serde_json::from_str::<FromAgent>(&text) {
                Ok(FromAgent::DesktopRequest { id, action, arguments, caution }) => {
                    let _ = work.send((id, action, arguments, caution));
                }
                Ok(FromAgent::DesktopCancel { request_id }) => cancelled.add(request_id),
                Ok(FromAgent::DesktopAnswer { request_id, yes }) => ask::answered_aloud(app, &request_id, yes),
                Ok(FromAgent::DesktopNote { title, body, tag }) => {
                    if layer::note(app, &title, &body, &tag) && !layer::for_windows_too(&tag) {
                        continue;
                    }
                    let _ = app.notification().builder().title(title).body(body).show();
                }
                Err(_) => {} // {"type": "attached"}, or something newer than this app
            }
        }
    };
    let watching = async {
        if !access {
            return std::future::pending().await; // she isn't told anything
        }
        let mut watch = windows::Watch::default();
        loop {
            tokio::time::sleep(LOOK_EVERY).await;
            let Some(now) = watch.next(windows::in_front()) else { continue };
            let (app, title, game) =
                now.map_or_else(Default::default, |f| (cut(&f.program, 100), cut(&f.title, 300), f.game));
            let _ = send.send(ToAgent::DesktopFocus { app, title, game });
        }
    };
    tokio::select! { () = handling => {}, () = writing => {}, () = reading => {}, () = watching => {} }
    true
}

/// No longer than the contract allows, or the agent drops the message.
fn cut(text: &str, most: usize) -> String {
    text.chars().take(most).collect()
}

/// Requests the agent took back, including ones still waiting their turn.
#[derive(Default)]
struct Cancelled {
    ids: std::sync::Mutex<Vec<String>>,
    added: Notify,
}

impl Cancelled {
    fn add(&self, id: String) {
        self.ids.lock().unwrap_or_else(|e| e.into_inner()).push(id);
        self.added.notify_waiters();
    }

    async fn wait_for(&self, id: &str) {
        loop {
            let added = self.added.notified();
            tokio::pin!(added);
            added.as_mut().enable(); // before looking, so an add in between isn't missed
            if self.ids.lock().unwrap_or_else(|e| e.into_inner()).iter().any(|c| c == id) {
                return;
            }
            added.await;
        }
    }
}

async fn handle(
    app: &AppHandle,
    id: &str,
    (action, arguments): (Action, &Value),
    caution: Caution,
    access: bool,
    send: &mpsc::UnboundedSender<ToAgent>,
) -> ToAgent {
    let end = |status, output: String, image| ToAgent::DesktopResult {
        request_id: id.into(),
        status,
        asked: true,
        output,
        image,
    };
    if !access {
        return end(Status::Error, "Access to this PC is switched off.".into(), None);
    }
    let mut plan = match policy::check(action, arguments) {
        Ok(plan) => plan,
        Err(why) => return end(Status::Error, why, None),
    };
    let mut entry = None;
    if let Plan::OpenApp(name) = &plan {
        match act::find_app(name).await {
            Ok((found, app_id)) => {
                plan = Plan::OpenApp(found); // he approves the app that opens, not the word she used
                entry = Some(app_id);
            }
            Err(why) => return end(Status::Error, why, None),
        }
    }
    if let Plan::Windows(WindowJob::Change { act, title }) = &plan {
        match windows::find(title) {
            Ok(title) => plan = Plan::Windows(WindowJob::Change { act: *act, title }),
            Err(why) => return end(Status::Error, why, None),
        }
    }
    while act::hands_busy() {
        tokio::time::sleep(Duration::from_millis(20)).await; // a stopped one finishing its last step
    }
    // Read now, not when it connected: the tray switch counts from the next request on.
    let asks = plan.asks_there(&act::unsent(), caution, windows::place_in_front());
    let free = !asks && settings::load(app).is_some_and(|s| s.free);
    if !free && matches!(plan, Plan::Glance) {
        return end(Status::Error, "Looking by herself isn't allowed here.".into(), None);
        // not worth a question
    }
    if !free {
        let _ = send.send(ToAgent::DesktopAsking { request_id: id.into(), title: plan.title().into() });
        match ask::ask(app, id, &plan).await {
            Some(true) => {}
            Some(false) => return end(Status::Denied, String::new(), None),
            None => return end(Status::Timeout, String::new(), None),
        }
    }
    match perform(app, id, (plan, entry), !free, caution, send).await {
        Ok((output, image)) => {
            ToAgent::DesktopResult { request_id: id.into(), status: Status::Done, asked: !free, output, image }
        }
        Err(why) => end(Status::Error, why, None),
    }
}

/// A thread at the mouse and keyboard doesn't end by being dropped; this tells it to.
#[derive(Default)]
struct StopOnDrop(Arc<AtomicBool>);

impl Drop for StopOnDrop {
    fn drop(&mut self) {
        self.0.store(true, Ordering::SeqCst);
    }
}

type Done = Result<(String, Option<String>), String>;

async fn perform(
    app: &AppHandle,
    id: &str,
    (plan, entry): (Plan, Option<String>),
    asked: bool,
    caution: Caution,
    send: &mpsc::UnboundedSender<ToAgent>,
) -> Done {
    let opened = |result: Result<(), tauri_plugin_opener::Error>| match result {
        Ok(()) => Ok(("Opened.".to_string(), None)),
        Err(err) => Err(format!("Couldn't open it ({err}).")),
    };
    layer::doing(app, &plan);
    match plan {
        Plan::OpenFile(path) => opened(app.opener().open_path(path.to_string_lossy(), None::<&str>)),
        Plan::OpenUrl(url) => opened(app.opener().open_url(url, None::<&str>)),
        Plan::OpenApp(name) => {
            act::open_app(&entry.ok_or("That app isn't there any more.")?)?;
            Ok((format!("Opened {name}."), None))
        }
        Plan::ReadClipboard => blocking(act::clipboard).await.map(|text| (text, None)),
        Plan::ReadActiveWindow => windows::active().map(|title| (title, None)),
        Plan::Glance => blocking(act::glance).await.map(|(text, picture)| (text, Some(picture))),
        Plan::Screenshot { pointer: true, .. } => {
            let (text, picture) = blocking(act::around_pointer).await?;
            act::looked();
            Ok((text, Some(picture)))
        }
        Plan::Screenshot { screen, .. } => look(screen).await.inspect(|_| act::looked()),
        Plan::Command { command, folder } => act::command(&command, folder.as_deref()).await.map(|out| (out, None)),
        Plan::Input(steps) => {
            tokio::time::sleep(Duration::from_millis(250)).await; // the question has to be gone first
            let stop = StopOnDrop::default();
            let flag = stop.0.clone();
            blocking(move || act::input(&steps, &flag, asked, caution)).await?;
            tokio::time::sleep(Duration::from_millis(700)).await; // and the screen has to catch up
            look(act::last_screen()).await
        }
        Plan::Files(job) => blocking(move || files::run(&job)).await.map(|text| (text, None)),
        Plan::Windows(WindowJob::List) => windows::list().map(|text| (text, None)),
        Plan::Windows(WindowJob::Clear) => windows::clear().map(|text| (text, None)),
        Plan::Windows(WindowJob::Restore) => windows::restore().map(|text| (text, None)),
        Plan::Windows(WindowJob::Change { act, title }) => windows::change(act, &title).map(|text| (text, None)),
        Plan::Code { folder, task } => {
            let link = app.state::<Link>();
            if link.coding.swap(true, Ordering::SeqCst) {
                return Err("One coding session is already running.".into());
            }
            let session = match act::start_code(&folder, &task) {
                Ok(session) => session,
                Err(why) => {
                    link.coding.store(false, Ordering::SeqCst);
                    return Err(why);
                }
            };
            let (app, send, request_id) = (app.clone(), send.clone(), id.to_string());
            tauri::async_runtime::spawn(async move {
                let (ok, output) = tokio::select! {
                    report = session.report() => report,
                    () = send.closed() => (false, String::new()), // the connection it reports to is gone
                };
                app.state::<Link>().coding.store(false, Ordering::SeqCst);
                let _ = send.send(ToAgent::DesktopReport { request_id, ok, output });
            });
            Ok(("Started. It reports back when it's done.".into(), None))
        }
    }
}

async fn look(screen: usize) -> Done {
    blocking(move || act::screenshot(screen)).await.map(|(text, picture)| (text, Some(picture)))
}

async fn blocking<T: Send + 'static>(work: impl FnOnce() -> Result<T, String> + Send + 'static) -> Result<T, String> {
    tauri::async_runtime::spawn_blocking(work).await.map_err(|_| "That didn't work.".to_string())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn a_cancel_counts_before_and_during_the_wait() {
        let cancelled = Cancelled::default();
        cancelled.add("early".into());
        cancelled.wait_for("early").await;
        let soon = Duration::from_millis(50);
        assert!(tokio::time::timeout(soon, cancelled.wait_for("late")).await.is_err());
        tokio::join!(cancelled.wait_for("late"), async { cancelled.add("late".into()) });
    }
}
