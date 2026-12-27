//! The hologram: one see-through window over all screens, with THEA's orb and what floats around it
//! (docs/desktop.md#the-hologram, ADR 0026).
//!
//! Its page is `/hologram` of her own web UI, so it's linked to her like the dashboard is. The page may say which
//! parts of it can be touched, take the keyboard for its chat, open the dashboard and hide itself; nothing more. It
//! can't answer the questions in ask.rs. While Zach moves things with his hands it may also move windows about, and only
//! then does it get the camera. The mouse goes through it everywhere else, and always while the hands are
//! hers. She doesn't see it in her screenshots.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use tauri::ipc::CapabilityBuilder;
use tauri::webview::{PermissionKind, PermissionResponse};
use tauri::{
    AppHandle, Manager, PhysicalPosition, PhysicalSize, State, WebviewUrl, WebviewWindow, WebviewWindowBuilder,
};
use thea_bridge::act::{self, Area, Press, Seen};
use thea_bridge::policy::{FileJob, Plan, WindowAct, WindowJob};
use thea_bridge::wheel::{self, Wheel};
use thea_bridge::windows::{self as desk, Side};
use url::Url;

use crate::{ask, keys, settings, tray, windows};

const NAME: &str = "hologram";
const POINTER_EVERY: Duration = Duration::from_millis(30);
const LOOK_EVERY: u32 = 20; // of those: how often to look at the slower things
const FADE: Duration = Duration::from_millis(180);
const ASKED_FOR: Duration = Duration::from_secs(3); // how long a key pressed for the chat counts
const MOST_ROLL: f64 = 1200.0; // ten notches at once
const LOAD_AGAIN: u32 = 20; // of these: a page that hasn't answered by then is asked for again

#[derive(Default)]
pub struct Layer {
    ready: AtomicBool, // the page is there: until then the window stays hidden, or an error page would cover the screen
    showing: AtomicBool,
    over: AtomicBool, // the pointer is on something of hers
    keys: AtomicBool,
    solid: Mutex<Vec<Solid>>,
    wheel: AtomicBool,              // the menu is open under the pointer
    hands: AtomicBool,              // he moves things with his hands
    held: Mutex<Option<isize>>,     // the window he has hold of
    typing: Mutex<Option<Instant>>, // when he last asked for the chat without pointing at it
}

fn open<T>(lock: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    lock.lock().unwrap_or_else(|e| e.into_inner())
}

/// A part of the page, in its own pixels.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct Solid {
    x: f64,
    y: f64,
    width: f64,
    height: f64,
}

/// A screen, in the page's own pixels.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Screen {
    left: f64,
    top: f64,
    width: f64,
    height: f64,
    main: bool,
}

/// Where the window is and how its pixels relate to the page's.
#[derive(Debug, Clone, Copy, PartialEq)]
struct Place {
    left: i32,
    top: i32,
    scale: f64,
}

impl Place {
    fn of(window: &WebviewWindow) -> Option<Self> {
        let at = window.outer_position().ok()?;
        Some(Self { left: at.x, top: at.y, scale: window.scale_factor().ok()? })
    }

    fn point(self, x: i32, y: i32) -> (f64, f64) {
        (f64::from(x - self.left) / self.scale, f64::from(y - self.top) / self.scale)
    }

    fn pixels(self, x: f64, y: f64) -> (i32, i32) {
        ((x * self.scale).round() as i32 + self.left, (y * self.scale).round() as i32 + self.top)
    }

    fn solid(self, a: Area) -> Solid {
        let (x, y) = self.point(a.left, a.top);
        Solid { x, y, width: f64::from(a.width) / self.scale, height: f64::from(a.height) / self.scale }
    }

    fn real(self, s: Solid) -> Area {
        let (left, top) = self.pixels(s.x, s.y);
        let (right, bottom) = self.pixels(s.x + s.width, s.y + s.height);
        Area { left, top, width: right - left, height: bottom - top }
    }

    fn area(self, a: Area) -> Value {
        let (left, top) = self.point(a.left, a.top);
        json!({"left": left, "top": top, "width": f64::from(a.width) / self.scale, "height": f64::from(a.height) / self.scale})
    }

    /// What the page is told, with the places in its own pixels.
    fn seen(self, seen: &Seen) -> Value {
        let mut told = serde_json::to_value(seen).unwrap_or_default();
        match *seen {
            Seen::Move { x, y } | Seen::Click { x, y, .. } => {
                let (x, y) = self.point(x, y);
                told["x"] = json!(x);
                told["y"] = json!(y);
            }
            Seen::Hands { screen } | Seen::Look { screen } => told["screen"] = self.area(screen),
            _ => {}
        }
        told
    }
}

/// Whether it should be on screen. It goes at once and comes back once that has held for a moment, so nothing that
/// flickers in front makes it flicker too.
#[derive(Default)]
struct Settle {
    before: bool,
}

impl Settle {
    fn next(&mut self, wanted: bool) -> bool {
        std::mem::replace(&mut self.before, wanted) && wanted
    }
}

fn touches(solid: &[Solid], (x, y): (f64, f64)) -> bool {
    solid.iter().any(|s| x >= s.x && y >= s.y && x < s.x + s.width && y < s.y + s.height)
}

/// The smallest rectangle around all screens.
fn around(screens: &[Area]) -> Option<Area> {
    let left = screens.iter().map(|a| a.left).min()?;
    let top = screens.iter().map(|a| a.top).min()?;
    let right = screens.iter().map(|a| a.left + a.width).max()?;
    let bottom = screens.iter().map(|a| a.top + a.height).max()?;
    Some(Area { left, top, width: right - left, height: bottom - top })
}

/// What she's doing on the PC in a few words, without what's in a command or a text. None: it shows by itself.
fn line(plan: &Plan) -> Option<(&'static str, String)> {
    let name = |path: &std::path::Path| path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    Some(match plan {
        Plan::OpenApp(app) => ("open", format!("Opening {app}")),
        Plan::OpenFile(path) => ("open", format!("Opening {}", name(path))),
        Plan::OpenUrl(url) => {
            let host = Url::parse(url).ok().and_then(|u| u.host_str().map(str::to_owned));
            ("open", format!("Opening {}", host.as_deref().map_or("it", |h| h.trim_start_matches("www."))))
        }
        Plan::ReadClipboard => ("read", "Reading what you copied".into()),
        Plan::ReadActiveWindow | Plan::Glance | Plan::Windows(WindowJob::List) => return None,
        Plan::Screenshot { .. } => ("look", "Looking at your screen".into()),
        Plan::Command { .. } => ("command", "Running a command".into()),
        Plan::Input(_) => return None,
        Plan::Code { .. } => ("command", "Starting Claude Code".into()),
        Plan::Files(job) => match job {
            FileJob::List(path) => ("files", format!("Looking in {}", name(path))),
            FileJob::Search { name, .. } => ("files", format!("Searching for {name}")),
            FileJob::Read { path, .. } => ("files", format!("Reading {}", name(path))),
            FileJob::Write { path, .. } => ("files", format!("Writing {}", name(path))),
            FileJob::Append { path, .. } => ("files", format!("Adding to {}", name(path))),
            FileJob::Move { from, .. } => ("files", format!("Moving {}", name(from))),
            FileJob::Copy { from, .. } => ("files", format!("Copying {}", name(from))),
            FileJob::NewFolder(path) => ("files", format!("Making the folder {}", name(path))),
            FileJob::Trash(path) => ("files", format!("Recycling {}", name(path))),
        },
        Plan::Windows(WindowJob::Clear) => ("window", "Clearing the screen".into()),
        Plan::Windows(WindowJob::Restore) => ("window", "Putting it all back".into()),
        Plan::Windows(WindowJob::Change { act, .. }) => match act {
            WindowAct::Focus => ("window", "Bringing it forward".into()),
            WindowAct::Minimize => ("window", "Putting it away".into()),
            WindowAct::Maximize => ("window", "Making it bigger".into()),
            WindowAct::Close => ("window", "Closing it".into()),
        },
    })
}

fn tell(window: &WebviewWindow, name: &str, detail: &Value) {
    // JSON is JavaScript, also for text that somebody else wrote.
    let _ = window.eval(format!("window.dispatchEvent(new CustomEvent('thea:{name}', {{ detail: {detail} }}))"));
}

/// The window, while it's on screen.
fn on_screen(app: &AppHandle) -> Option<WebviewWindow> {
    app.state::<Layer>().showing.load(Ordering::SeqCst).then(|| app.get_webview_window(NAME)).flatten()
}

/// Shows it there. False when there's no hologram on screen, so it has to be said in another way.
pub fn note(app: &AppHandle, title: &str, body: &str, tag: &str) -> bool {
    let Some(window) = on_screen(app) else { return false };
    tell(&window, "note", &json!({"title": title, "body": body, "tag": tag}));
    true
}

/// The hologram is easily missed, over a film or while looking elsewhere. Only her own remarks, which she also says
/// or writes in the conversation, stay there; everything else gets a Windows notification as well.
pub fn for_windows_too(tag: &str) -> bool {
    tag != "thea"
}

pub fn doing(app: &AppHandle, plan: &Plan) {
    let (Some(window), Some((kind, text))) = (on_screen(app), line(plan)) else { return };
    let mut told = json!({"do": kind, "text": text});
    if let Plan::Windows(WindowJob::Change { title, act }) = plan {
        // Around the window as it is now; one that's put away has no place any more.
        if let (Some(place), Some(area)) = (Place::of(&window), desk::area(title)) {
            told["screen"] = place.area(area);
            told["leaving"] = json!(matches!(act, WindowAct::Close | WindowAct::Minimize));
        }
    }
    tell(&window, "act", &told);
}

/// What the page may ask of the app, each `layer_...`.
const COMMANDS: [&str; 13] =
    ["ready", "solid", "keys", "open", "hide", "tune", "hands", "point", "grab", "carry", "snap", "tap", "roll"];

fn build(app: &AppHandle) -> Result<(), String> {
    let settings = settings::load(app).ok_or("not set up")?;
    let token = settings::token().ok_or("not set up")?;
    let page = page(&settings.web)?;
    let origin = page.origin();
    let mut rights = CapabilityBuilder::new(NAME).local(false).remote(format!("{}/*", settings.web)).window(NAME);
    for command in COMMANDS {
        rights = rights.permission(format!("allow-layer-{command}"));
    }
    app.add_capability(rights).map_err(|e| e.to_string())?;
    let handle = app.clone();
    let window = WebviewWindowBuilder::new(app, NAME, WebviewUrl::External(page))
        .title("")
        .decorations(false)
        .transparent(true)
        .shadow(false)
        .resizable(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .focused(false)
        .visible(false)
        // Not in her screenshots, nor in what he shares of his screen: it can show private things.
        .content_protected(!cfg!(debug_assertions))
        .additional_browser_args(windows::BROWSER)
        .initialization_script(windows::pair(&settings.web, &token))
        .initialization_script("window.__THEA_LAYER__ = true;")
        .on_navigation(move |url| url.origin() == origin)
        // Nobody could click a question from the browser in here. The page is hers and stays on her address.
        .on_permission_request(move |_, kind| match kind {
            PermissionKind::Microphone => PermissionResponse::Allow,
            PermissionKind::Camera if handle.state::<Layer>().hands.load(Ordering::SeqCst) => PermissionResponse::Allow,
            PermissionKind::Camera => PermissionResponse::Deny,
            _ => PermissionResponse::Default,
        })
        .build()
        .map_err(|e| e.to_string())?;
    #[cfg(windows)]
    ask_every_time(&window, &settings.web)?;
    cover(&window);
    float(&window, true, false);
    Ok(())
}

fn page(web: &str) -> Result<Url, String> {
    Url::parse(web).and_then(|u| u.join("/hologram")).map_err(|e| e.to_string())
}

#[cfg_attr(not(windows), allow(unused_variables))]
fn float(window: &WebviewWindow, through: bool, keys: bool) {
    #[cfg(windows)]
    if let Ok(handle) = window.hwnd() {
        desk::float(handle.0 as isize, through, keys);
    }
}

/// Whether what's typed goes to her page.
fn in_front(window: &WebviewWindow) -> bool {
    #[cfg(windows)]
    return window.hwnd().is_ok_and(|h| h.0 as isize == desk::front_id());
    #[cfg(not(windows))]
    window.is_focused().unwrap_or(false)
}

/// Whether a game or a film has the screen.
fn filled(window: &WebviewWindow) -> bool {
    #[cfg(windows)]
    let own = window.hwnd().map_or(0, |h| h.0 as isize);
    #[cfg(not(windows))]
    let own = 0;
    desk::fills_the_screen(own)
}

fn areas(window: &WebviewWindow) -> Vec<Area> {
    let screens = window.available_monitors().unwrap_or_default();
    screens
        .iter()
        .map(|m| Area {
            left: m.position().x,
            top: m.position().y,
            width: m.size().width as i32,
            height: m.size().height as i32,
        })
        .collect()
}

/// Lays the window over all screens. True if it wasn't already.
fn cover(window: &WebviewWindow) -> bool {
    let Some(all) = around(&areas(window)) else { return false };
    let (size, at) = (PhysicalSize::new(all.width as u32, all.height as u32), PhysicalPosition::new(all.left, all.top));
    if window.outer_position().ok() == Some(at) && window.outer_size().ok() == Some(size) {
        return false;
    }
    let _ = window.set_position(at);
    let _ = window.set_size(size);
    true
}

fn screens(window: &WebviewWindow) -> Vec<Screen> {
    let Some(place) = Place::of(window) else { return vec![] };
    let main = window.primary_monitor().ok().flatten().map(|m| *m.position());
    let screens = window.available_monitors().unwrap_or_default();
    screens
        .iter()
        .map(|m| {
            let area = m.work_area(); // without the taskbar
            let (left, top) = place.point(area.position.x, area.position.y);
            Screen {
                left,
                top,
                width: f64::from(area.size.width) / place.scale,
                height: f64::from(area.size.height) / place.scale,
                main: main == Some(*m.position()),
            }
        })
        .collect()
}

pub fn start(app: &AppHandle) {
    let _ = build(app); // not set up yet: `again` does it once it is
    let watched = app.clone();
    act::on_act(move |seen| {
        if let Some(window) = on_screen(&watched) {
            if let Some(place) = Place::of(&window) {
                tell(&window, "act", &place.seen(&seen));
            }
        }
    });
    let turned = app.clone();
    wheel::start(move |news| turn(&turned, news));
    tauri::async_runtime::spawn(watch(app.clone()));
}

/// The middle mouse button: her menu opens under the pointer, and letting go picks.
fn turn(app: &AppHandle, news: Wheel) {
    let layer = app.state::<Layer>();
    let (Some(window), true) = (on_screen(app), matches!(news, Wheel::Release(_)) || !act::hands_busy()) else {
        return;
    };
    let Some(place) = Place::of(&window) else { return };
    let (what, (x, y)) = match news {
        Wheel::Open(at) => ("open", at),
        Wheel::Release(at) => ("release", at),
    };
    layer.wheel.store(what == "open", Ordering::SeqCst);
    *open(&layer.typing) = Some(Instant::now()); // it may be the chat he picks
    let (x, y) = place.point(x, y);
    tell(&window, "wheel", &json!({"do": what, "x": x, "y": y}));
}

/// One of the keys: the page does it, on screen or not.
pub fn order(app: &AppHandle, action: &str) {
    let layer = app.state::<Layer>();
    *open(&layer.typing) = Some(Instant::now());
    match app.get_webview_window(NAME) {
        Some(window) if layer.ready.load(Ordering::SeqCst) => tell(&window, "do", &json!(action)),
        _ => windows::show(app),
    }
}

/// False when there's no hologram on screen to talk to.
pub fn talk(app: &AppHandle, down: bool) -> bool {
    on_screen(app).map(|window| tell(&window, "talk", &json!(down))).is_some()
}

/// With a new address or token.
pub fn again(app: &AppHandle) {
    let layer = app.state::<Layer>();
    layer.showing.store(false, Ordering::SeqCst);
    layer.ready.store(false, Ordering::SeqCst);
    if let Some(old) = app.get_webview_window(NAME) {
        let _ = old.destroy();
    }
    if let Err(err) = build(app) {
        eprintln!("no hologram: {err}");
    }
}

/// The switch, from the menu or its own button.
pub fn want(app: &AppHandle, wanted: bool) {
    let saved = settings::load(app).map(|s| settings::save(app, &settings::Settings { hologram: wanted, ..s }));
    let now = if matches!(saved, Some(Ok(()))) { wanted } else { !wanted };
    if let Some(item) = app.try_state::<tray::Hologram>() {
        let _ = item.0.set_checked(now);
    }
}

/// Follows the pointer, so the window is only in the way where something of hers is; and hides it all while
/// something fills the screen.
async fn watch(app: AppHandle) {
    let mut every = tokio::time::interval(POINTER_EVERY);
    every.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Delay);
    let (mut round, mut waited, mut settle) = (0_u32, 0_u32, Settle::default());
    loop {
        every.tick().await;
        let Some(window) = app.get_webview_window(NAME) else { continue };
        let layer = app.state::<Layer>();
        round = round.wrapping_add(1);
        if round % LOOK_EVERY == 0 {
            if !layer.ready.load(Ordering::SeqCst) {
                waited += 1;
                if waited % LOAD_AGAIN == 0 {
                    if let Some(page) = settings::load(&app).and_then(|s| page(&s.web).ok()) {
                        let _ = window.navigate(page); // her web server wasn't up yet
                    }
                }
                continue;
            }
            let by_hand = layer.hands.load(Ordering::SeqCst); // or it would vanish from under them
                                                              // The dashboard has the orb, her words and the questions itself.
            let dashboard = app.get_webview_window("main").is_some_and(|w| w.is_focused().unwrap_or(false));
            let wanted =
                settings::load(&app).is_some_and(|s| s.hologram) && (!dashboard || by_hand) && !filled(&window);
            let wanted = settle.next(wanted);
            if wanted != layer.showing.load(Ordering::SeqCst) {
                show(&window, wanted).await;
            }
            wheel::listen(wanted && settings::load(&app).is_some_and(|s| s.wheel));
            if wanted && cover(&window) {
                tell(&window, "screens", &json!(screens(&window)));
            }
            if layer.keys.load(Ordering::SeqCst) && !in_front(&window) {
                layer.keys.store(false, Ordering::SeqCst);
                float(&window, !layer.over.load(Ordering::SeqCst), false);
                tell(&window, "keys", &json!(false));
            }
        }
        if !layer.showing.load(Ordering::SeqCst) {
            continue;
        }
        let at = desk::pointer().zip(Place::of(&window)).map(|((x, y), place)| place.point(x, y));
        if let (true, Some((x, y))) = (layer.wheel.load(Ordering::SeqCst), at) {
            tell(&window, "wheel", &json!({"do": "point", "x": x, "y": y}));
        }
        let solid = open(&layer.solid).clone();
        // Her own clicks go to what's underneath, never to a button of hers.
        let over = !act::hands_busy() && at.is_some_and(|at| touches(&solid, at));
        if over != layer.over.swap(over, Ordering::SeqCst) {
            float(&window, !over, layer.keys.load(Ordering::SeqCst));
            tell(&window, "over", &json!(over));
        }
    }
}

/// The web view keeps an answer about the camera for good unless told not to: one yes would outlast the hands, one no
/// would end them. Also drops an answer that was kept before.
#[cfg(windows)]
fn ask_every_time(window: &WebviewWindow, web: &str) -> Result<(), String> {
    use webview2_com::Microsoft::Web::WebView2::Win32::{
        ICoreWebView2PermissionRequestedEventArgs3, ICoreWebView2Profile4, ICoreWebView2_13,
        COREWEBVIEW2_PERMISSION_KIND, COREWEBVIEW2_PERMISSION_KIND_CAMERA, COREWEBVIEW2_PERMISSION_STATE_DEFAULT,
        COREWEBVIEW2_PERMISSION_STATE_DENY,
    };
    use webview2_com::{PermissionRequestedEventHandler, SetPermissionStateCompletedHandler};
    use windows_core::{Interface, HSTRING};

    let web = HSTRING::from(web);
    let set = move |view: tauri::webview::PlatformWebview| -> windows_core::Result<()> {
        // SAFETY: tauri runs this on the thread that owns the web view, and the pointers live for the call.
        unsafe {
            let page = view.controller().CoreWebView2()?;
            let handler = PermissionRequestedEventHandler::create(Box::new(|_, asked| {
                let Some(asked) = asked else { return Ok(()) };
                let mut kind = COREWEBVIEW2_PERMISSION_KIND::default();
                asked.PermissionKind(&mut kind)?;
                if kind == COREWEBVIEW2_PERMISSION_KIND_CAMERA {
                    let once = asked
                        .cast::<ICoreWebView2PermissionRequestedEventArgs3>()
                        .and_then(|a| a.SetSavesInProfile(false));
                    if once.is_err() {
                        asked.SetState(COREWEBVIEW2_PERMISSION_STATE_DENY)?; // a web view too old to forget
                    }
                }
                Ok(())
            }));
            page.add_PermissionRequested(&handler, &mut 0)?;
            page.cast::<ICoreWebView2_13>()?.Profile()?.cast::<ICoreWebView2Profile4>()?.SetPermissionState(
                COREWEBVIEW2_PERMISSION_KIND_CAMERA,
                &web,
                COREWEBVIEW2_PERMISSION_STATE_DEFAULT,
                &SetPermissionStateCompletedHandler::create(Box::new(|_| Ok(()))),
            )
        }
    };
    window
        .with_webview(move |view| {
            if let Err(err) = set(view) {
                eprintln!("the camera's permission can't be limited: {err}");
            }
        })
        .map_err(|e| e.to_string())
}

async fn show(window: &WebviewWindow, wanted: bool) {
    let layer = window.state::<Layer>();
    if !wanted {
        layer.wheel.store(false, Ordering::SeqCst);
        tell(window, "shown", &json!(false));
        tokio::time::sleep(FADE).await; // it dissolves
    }
    float(window, true, false);
    // Not `window.show()`: that brings it to the front, and takes the keyboard from whatever he's in.
    #[cfg(windows)]
    if let Ok(handle) = window.hwnd() {
        desk::reveal(handle.0 as isize, wanted);
    }
    #[cfg(not(windows))]
    let _ = if wanted { window.show() } else { window.hide() };
    layer.over.store(false, Ordering::SeqCst);
    layer.keys.store(false, Ordering::SeqCst);
    layer.showing.store(wanted, Ordering::SeqCst);
    tell(window, "over", &json!(false));
    tell(window, "keys", &json!(false));
    if wanted {
        tell(window, "shown", &json!(true));
    }
}

/// The page is up: it hears where the screens are, and may be shown.
#[tauri::command]
pub fn layer_ready(window: WebviewWindow, layer: State<'_, Layer>) -> Vec<Screen> {
    layer.ready.store(true, Ordering::SeqCst);
    screens(&window)
}

#[tauri::command]
pub fn layer_solid(layer: State<'_, Layer>, parts: Vec<Solid>) {
    *open(&layer.solid) = parts;
}

/// The keyboard, for typing to her. Only when he asked: with the pointer on something of hers, a key or the menu.
#[tauri::command]
pub fn layer_keys(window: WebviewWindow, layer: State<'_, Layer>, on: bool) {
    let asked = open(&layer.typing).take_if(|_| on).is_some_and(|at| at.elapsed() < ASKED_FOR);
    let on = on && (asked || layer.over.load(Ordering::SeqCst));
    layer.keys.store(on, Ordering::SeqCst);
    float(&window, !layer.over.load(Ordering::SeqCst), on);
    // Not `window.set_focus()`: it does nothing for a window that wasn't shown with `window.show()`.
    #[cfg(windows)]
    if let (true, Ok(handle)) = (on, window.hwnd()) {
        desk::take_keys(handle.0 as isize);
    }
}

/// `async`: windows can't be opened from a command that runs on the main thread.
#[tauri::command]
pub async fn layer_open(app: AppHandle) {
    windows::show(&app);
}

#[tauri::command]
pub fn layer_hide(app: AppHandle) {
    want(&app, false);
}

#[tauri::command]
pub async fn layer_tune(app: AppHandle) {
    keys::window(&app);
}

/// He starts or stops moving things with his hands.
#[tauri::command]
pub fn layer_hands(layer: State<'_, Layer>, on: bool) {
    layer.hands.store(on, Ordering::SeqCst);
    *open(&layer.held) = None;
}

/// A hand closes at this place: the window there, if there is one, is his to move.
#[tauri::command]
pub fn layer_grab(window: WebviewWindow, layer: State<'_, Layer>, x: f64, y: f64) -> Option<Solid> {
    if !layer.hands.load(Ordering::SeqCst) || act::hands_busy() {
        return None;
    }
    let place = Place::of(&window)?;
    let (x, y) = place.pixels(x, y);
    let (handle, area) = desk::grab(x, y)?;
    *open(&layer.held) = Some(handle);
    Some(place.solid(area))
}

#[tauri::command]
pub fn layer_carry(window: WebviewWindow, layer: State<'_, Layer>, to: Solid) {
    let held = *open(&layer.held);
    if let (true, Some(handle), Some(place)) = (layer.hands.load(Ordering::SeqCst), held, Place::of(&window)) {
        desk::carry(handle, place.real(to));
    }
}

/// He lets go of the window at the edge of a screen.
#[tauri::command]
pub fn layer_snap(window: WebviewWindow, layer: State<'_, Layer>, x: f64, y: f64, side: Side) {
    let held = open(&layer.held).take();
    if let (true, Some(handle), Some(place)) = (layer.hands.load(Ordering::SeqCst), held, Place::of(&window)) {
        desk::snap(handle, place.pixels(x, y), side);
    }
}

/// A short pinch clicks. `asking`: the page shows a question of hers.
#[tauri::command]
pub fn layer_tap(app: AppHandle, window: WebviewWindow, x: f64, y: f64, how: Press, asking: bool) -> bool {
    let layer = app.state::<Layer>();
    let Some(place) = Place::of(&window).filter(|_| layer.hands.load(Ordering::SeqCst)) else { return false };
    let (x, y) = place.pixels(x, y);
    act::tap(x, y, how, asking || app.state::<ask::Desk>().asking())
}

/// Where his hand points, for "what's this?".
#[tauri::command]
pub fn layer_point(window: WebviewWindow, layer: State<'_, Layer>, x: f64, y: f64) {
    if let (true, Some(place)) = (layer.hands.load(Ordering::SeqCst), Place::of(&window)) {
        act::points(place.pixels(x, y));
    }
}

#[tauri::command]
pub fn layer_roll(window: WebviewWindow, layer: State<'_, Layer>, x: f64, y: f64, by: f64) {
    if let (true, Some(place)) = (layer.hands.load(Ordering::SeqCst), Place::of(&window)) {
        let (x, y) = place.pixels(x, y);
        act::roll(x, y, by.clamp(-MOST_ROLL, MOST_ROLL) as i32);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const LEFT: Area = Area { left: -1920, top: 200, width: 1920, height: 1080 };
    const MAIN: Area = Area { left: 0, top: 0, width: 2560, height: 1440 };

    #[test]
    fn what_matters_is_a_windows_notification_too() {
        for tag in ["reminder-4", "told-17", "go-ab", "soon-ab", "approval-x", "job", "brief", "desktop-code"] {
            assert!(for_windows_too(tag), "{tag}");
        }
        assert!(!for_windows_too("thea"));
    }

    #[test]
    fn everything_the_page_calls_is_there_and_allowed() {
        let page = include_str!("../../../web/lib/layer.ts");
        let called: Vec<&str> = page.split("'layer_").skip(1).filter_map(|rest| rest.split('\'').next()).collect();
        assert!(called.contains(&"point"));
        for name in called {
            assert!(COMMANDS.contains(&name), "{name} isn't allowed");
            assert!(include_str!("../build.rs").contains(&format!("\"layer_{name}\"")), "{name} has no permission");
            assert!(include_str!("lib.rs").contains(&format!("layer::layer_{name},")), "{name} isn't registered");
        }
    }

    #[test]
    fn it_covers_every_screen_wherever_they_are() {
        assert_eq!(around(&[MAIN, LEFT]), Some(Area { left: -1920, top: 0, width: 4480, height: 1440 }));
        assert_eq!(around(&[]), None);
    }

    #[test]
    fn places_are_in_the_pages_own_pixels() {
        let place = Place { left: -1920, top: 0, scale: 1.5 };
        assert_eq!(place.point(-1920, 150), (0.0, 100.0));
        let told = place.seen(&Seen::Click { x: 0, y: 300, how: "once" });
        assert_eq!(told, json!({"do": "click", "x": 1280.0, "y": 200.0, "how": "once"}));
        assert_eq!(place.area(MAIN)["left"], json!(1280.0));
        assert_eq!(place.real(place.solid(LEFT)), LEFT, "there and back");
    }

    #[test]
    fn it_goes_at_once_and_comes_back_only_when_things_are_quiet() {
        let mut seen = Settle::default();
        assert!(!seen.next(true), "one look isn't enough to appear");
        assert!(seen.next(true));
        assert!(!seen.next(false), "but it's enough to go");
        // Something that flickers in front never makes it flicker too.
        assert!([true, false, true, false, true].into_iter().all(|wanted| !seen.next(wanted)));
        assert!(seen.next(true));
    }

    #[test]
    fn only_her_own_parts_are_in_the_way() {
        let solid = [Solid { x: 10.0, y: 10.0, width: 100.0, height: 50.0 }];
        assert!(touches(&solid, (10.0, 10.0)));
        assert!(!touches(&solid, (110.0, 20.0)));
        assert!(!touches(&[], (0.0, 0.0)));
    }

    #[test]
    fn it_says_what_she_does_but_not_what_is_in_it() {
        let command = Plan::Command { command: "echo private".into(), folder: None };
        assert_eq!(line(&command).unwrap().1, "Running a command");
        let page = Plan::OpenUrl("https://www.example.test/a?private=1".into());
        assert_eq!(line(&page).unwrap().1, "Opening example.test");
        let file = Plan::Files(FileJob::Write { path: r"C:\a\list.txt".into(), text: "private".into() });
        assert_eq!(line(&file).unwrap().1, "Writing list.txt");
    }
}
