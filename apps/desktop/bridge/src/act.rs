//! Doing what was agreed to. Every function here is called after a yes, never before.

use std::collections::HashMap;
use std::ffi::OsStr;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{LazyLock, Mutex, OnceLock};
use std::time::{Duration, Instant};

use base64::prelude::{Engine, BASE64_STANDARD};
use enigo::{Axis, Button, Coordinate, Direction, Enigo, Key, Keyboard, Mouse, Settings};
use serde::Serialize;
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::process::{Child, Command};

use crate::policy::{edits, in_the_field, letter, too_many, writes, Plan, Step, MOST_LETTERS};
use crate::protocol::Caution;
use crate::windows;

pub const COMMAND_TIME: Duration = Duration::from_secs(60);
pub const CODE_TIME: Duration = Duration::from_secs(60 * 60);
const MAX_OUTPUT: usize = 8000;
const LONGEST_EDGE: u32 = 1280;
const JPEG_QUALITY: u8 = 80;
const BETWEEN_STEPS: Duration = Duration::from_millis(120);
const NO_WINDOW: u32 = 0x0800_0000;
const TYPED_AT_ONCE: usize = 20; // letters between looks at whether to stop

/// How the last screenshot maps onto the real screen: her clicks are in its pixels.
#[derive(Debug, Clone, Copy, PartialEq)]
struct View {
    left: i32,
    top: i32,
    width: u32,
    height: u32,
    scale: f64,
    screen: usize,
}

static VIEW: Mutex<Option<View>> = Mutex::new(None);
/// Held while the mouse and keyboard are hers.
static HANDS: Mutex<()> = Mutex::new(());

/// Where she is at work and with what, for the effects on the screen (the app's hologram). Real screen pixels.
/// Never the words she types: only how many letters.
#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(tag = "do", rename_all = "snake_case")]
pub enum Seen {
    /// The mouse and keyboard are hers, on this screen.
    Hands {
        screen: Area,
    },
    HandsOff,
    Move {
        x: i32,
        y: i32,
    },
    Click {
        x: i32,
        y: i32,
        how: &'static str,
    },
    Scroll {
        amount: i32,
    },
    Type {
        letters: usize,
    },
    Press {
        keys: String,
    },
    /// She has just looked at all of this.
    Look {
        screen: Area,
    },
}

#[derive(Debug, Clone, Copy, PartialEq, Serialize)]
pub struct Area {
    pub left: i32,
    pub top: i32,
    pub width: i32,
    pub height: i32,
}

type Watcher = Box<dyn Fn(Seen) + Send + Sync>;
static WATCHER: OnceLock<Watcher> = OnceLock::new();

/// Who hears what she does, as it happens. It mustn't take long: her hands wait for it.
pub fn on_act(watcher: impl Fn(Seen) + Send + Sync + 'static) {
    let _ = WATCHER.set(Box::new(watcher));
}

fn tell(seen: Seen) {
    if let Some(watcher) = WATCHER.get() {
        watcher(seen);
    }
}

/// Says she's done however the work ends.
struct AtWork;

impl Drop for AtWork {
    fn drop(&mut self) {
        tell(Seen::HandsOff);
    }
}

fn seen(step: &Step, view: View) -> Option<Seen> {
    let click = |x: i32, y: i32, how| view.place(x, y).ok().map(|(x, y)| Seen::Click { x, y, how });
    match step {
        Step::Click { x, y } => click(*x, *y, "once"),
        Step::DoubleClick { x, y } => click(*x, *y, "twice"),
        Step::RightClick { x, y } => click(*x, *y, "right"),
        Step::Move { x, y } => view.place(*x, *y).ok().map(|(x, y)| Seen::Move { x, y }),
        Step::Scroll { amount, .. } => Some(Seen::Scroll { amount: *amount }),
        Step::Type { text } => Some(Seen::Type { letters: text.chars().count() }),
        // One letter pressed is typing, and words aren't shown.
        Step::Press { keys } if letter(keys).is_some() => Some(Seen::Type { letters: 1 }),
        Step::Press { keys } => Some(Seen::Press { keys: keys.clone() }),
    }
}

/// What she typed in each window and hasn't sent with Enter, so words can't be split over requests to pass.
#[derive(Default)]
struct Before(HashMap<isize, Vec<Step>>);

static BEFORE: LazyLock<Mutex<Before>> = LazyLock::new(Mutex::default);

impl Before {
    /// One step, with the window that was in front when it began and the one after it.
    fn did(&mut self, step: &Step, from: isize, to: isize) {
        if matches!(step, Step::Move { .. } | Step::Scroll { .. }) {
            return;
        }
        let typed = self.0.entry(from).or_default();
        let text = match step {
            Step::Type { text } => Some(text.as_str()),
            Step::Press { keys } => letter(keys),
            _ => None,
        };
        match (typed.last_mut(), text) {
            _ if matches!(step, Step::Press { keys } if keys == "enter") => {
                // Only this field was sent; another one may still hold half a word.
                let field = typed.iter().rposition(|s| !in_the_field(s)).map_or(0, |at| at + 1);
                typed.truncate(field);
            }
            (Some(Step::Type { text }), Some(more)) => text.push_str(more),
            (_, Some(text)) => typed.push(Step::Type { text: text.into() }),
            (Some(Step::Type { text }), None) if in_the_field(step) && !text.is_empty() => {
                text.pop();
            }
            // One step is enough to tell two fields apart, and the one that moves the caret says the most.
            (Some(last), None) if !writes(last) => {
                if edits(step) {
                    *last = step.clone();
                } else if in_the_field(step) && !in_the_field(last) {
                    typed.push(step.clone()); // it deletes something she didn't type
                }
            }
            _ => typed.push(step.clone()),
        }
        if from == to {
            return;
        }
        if matches!(step, Step::Press { keys } if keys == "enter") {
            self.did(&Step::Press { keys: "tab".into() }, to, to); // nothing was sent there: another field, at most
        } else {
            self.did(step, to, to); // words too: some of them may have landed there
        }
    }

    fn steps(&self, window: isize) -> Vec<Step> {
        self.0.get(&window).cloned().unwrap_or_default()
    }

    /// Zach said yes there, so what was too much to judge doesn't have to be asked about forever. The latest
    /// half of it still counts.
    fn agreed(&mut self, window: isize) {
        let Some(typed) = self.0.get_mut(&window) else { return };
        while too_many(typed) {
            if typed.iter().filter(|s| writes(s)).count() > 1 {
                typed.drain(..typed.len() / 2);
                continue;
            }
            // One long text: its end is what new words would go on from, and what follows closes the field.
            typed.drain(..typed.iter().position(writes).unwrap_or(typed.len()));
            typed.truncate(3); // `did` keeps two after a text at most: what ends the field, and a backspace
            let Some(Step::Type { text }) = typed.first_mut() else { return };
            let skip = text.chars().count().saturating_sub(MOST_LETTERS / 2);
            *text = text.chars().skip(skip).collect();
        }
    }
}

/// What she typed earlier in the window that's in front now, and hasn't sent.
pub fn unsent() -> Vec<Step> {
    BEFORE.lock().unwrap_or_else(|e| e.into_inner()).steps(windows::front_id())
}

impl View {
    fn place(&self, x: i32, y: i32) -> Result<(i32, i32), String> {
        if x < 0 || y < 0 || x as u32 >= self.width || y as u32 >= self.height {
            return Err("That's outside the screenshot.".into());
        }
        let real = |v: i32| (f64::from(v) * self.scale).round() as i32;
        Ok((self.left + real(x), self.top + real(y)))
    }

    fn area(&self) -> Area {
        let real = |v: u32| (f64::from(v) * self.scale).round() as i32;
        Area { left: self.left, top: self.top, width: real(self.width), height: real(self.height) }
    }
}

fn said<E: std::fmt::Display>(what: &'static str) -> impl Fn(E) -> String {
    move |err| format!("{what} ({err}).")
}

pub fn clipboard() -> Result<String, String> {
    match arboard::Clipboard::new().and_then(|mut c| c.get_text()) {
        Ok(text) => Ok(shorten(&text)),
        Err(arboard::Error::ContentNotAvailable) => Ok("There's no text on the clipboard.".into()),
        Err(err) => Err(said("Couldn't read the clipboard")(err)),
    }
}

/// The screen she looked at last, so what she sees after clicking is the same one.
pub fn last_screen() -> usize {
    VIEW.lock().unwrap_or_else(|e| e.into_inner()).map_or(1, |v| v.screen)
}

/// Says that she has looked, for a screenshot that was asked for. The ones after each click would only flicker.
pub fn looked() {
    if let Some(view) = *VIEW.lock().unwrap_or_else(|e| e.into_inner()) {
        tell(Seen::Look { screen: view.area() });
    }
}

/// Where Zach's hand points, and when it last did. It goes before the mouse while it's up.
static HAND: Mutex<Option<((i32, i32), Instant)>> = Mutex::new(None);
const HAND_FRESH: Duration = Duration::from_millis(1500);
const AROUND: (u32, u32) = (1100, 800);
const RING: (f64, f64) = (24.0, 28.0);

pub fn points(at: (i32, i32)) {
    *HAND.lock().unwrap_or_else(|e| e.into_inner()) = Some((at, Instant::now()));
}

fn pointed() -> Option<(i32, i32)> {
    let hand = *HAND.lock().unwrap_or_else(|e| e.into_inner());
    hand.filter(|(_, at)| at.elapsed() < HAND_FRESH).map(|(at, _)| at).or_else(windows::pointer)
}

/// The part of a screen of this size to show around a point on it: (left, top, width, height), never past an edge.
fn part(at: (i32, i32), full: (u32, u32)) -> (u32, u32, u32, u32) {
    let along = |at: i32, full: u32, most: u32| {
        let length = most.min(full);
        ((at - length as i32 / 2).clamp(0, (full - length) as i32) as u32, length)
    };
    let ((left, width), (top, height)) = (along(at.0, full.0, AROUND.0), along(at.1, full.1, AROUND.1));
    (left, top, width, height)
}

/// Small enough for the model to read cheaply: the picture as base64 JPEG, its size, and how much it was shrunk.
fn encoded(shot: &image::RgbaImage) -> Result<(String, (u32, u32), f64), String> {
    let (full_width, full_height) = shot.dimensions();
    let scale = (f64::from(full_width.max(full_height)) / f64::from(LONGEST_EDGE)).max(1.0);
    let small = |v: u32| ((f64::from(v) / scale).round() as u32).max(1);
    let (width, height) = (small(full_width), small(full_height));
    let picture = image::imageops::resize(shot, width, height, image::imageops::FilterType::Triangle);
    let mut jpeg = Vec::new();
    let encoder = image::codecs::jpeg::JpegEncoder::new_with_quality(&mut jpeg, JPEG_QUALITY);
    image::DynamicImage::ImageRgba8(picture)
        .to_rgb8()
        .write_with_encoder(encoder)
        .map_err(said("Couldn't take a screenshot"))?;
    Ok((BASE64_STANDARD.encode(jpeg), (width, height), scale))
}

/// The part of a screen that a window covers: (left, top, width, height), or None if it's elsewhere.
fn covered(window: Area, screen: Area) -> Option<(u32, u32, u32, u32)> {
    let along = |from: i32, length: i32, begin: i32, whole: i32| {
        let start = (from - begin).max(0);
        let end = (from + length - begin).min(whole);
        (end > start).then_some((start as u32, (end - start) as u32))
    };
    let (left, width) = along(window.left, window.width, screen.left, screen.width)?;
    let (top, height) = along(window.top, window.height, screen.top, screen.height)?;
    Some((left, top, width, height))
}

/// The window he's in, for her to see by herself whether something in it matters (ADR 0034). Doesn't touch what her
/// clicks are measured by. Refused for what's private, and when he moved on while the picture was taken.
pub fn glance() -> Result<(String, String), String> {
    const NOT_NOW: &str = "There's nothing to look at now.";
    let failed = "Couldn't take a screenshot";
    let (handle, area) = windows::lookable().ok_or(NOT_NOW)?;
    let middle = (area.left + area.width / 2, area.top + area.height / 2);
    let place = |m: &xcap::Monitor| Area {
        left: m.x().unwrap_or(0),
        top: m.y().unwrap_or(0),
        width: m.width().unwrap_or(0) as i32,
        height: m.height().unwrap_or(0) as i32,
    };
    let monitors = xcap::Monitor::all().map_err(said(failed))?;
    let on = |a: Area| (a.left..a.left + a.width).contains(&middle.0) && (a.top..a.top + a.height).contains(&middle.1);
    let monitor = monitors.iter().find(|m| on(place(m))).ok_or(NOT_NOW)?;
    let (left, top, width, height) = covered(area, place(monitor)).ok_or(NOT_NOW)?;
    let shot = monitor.capture_image().map_err(said(failed))?;
    if windows::lookable().map(|(now, _)| now) != Some(handle) {
        return Err(NOT_NOW.into());
    }
    let (picture, _, _) = encoded(&image::imageops::crop_imm(&shot, left, top, width, height).to_image())?;
    Ok(("The window in front.".into(), picture))
}

fn ring(picture: &mut image::RgbaImage, at: (u32, u32)) {
    for (x, y, pixel) in picture.enumerate_pixels_mut() {
        let far = (f64::from(x) - f64::from(at.0)).hypot(f64::from(y) - f64::from(at.1));
        if (RING.0..=RING.1).contains(&far) {
            *pixel = image::Rgba([255, 40, 40, 255]);
        }
    }
}

/// What Zach is pointing at, in full sharpness and with a red ring around the spot.
pub fn around_pointer() -> Result<(String, String), String> {
    let failed = "Couldn't take a screenshot";
    let at = pointed().ok_or("There's no pointer to be found.")?;
    let mut monitors = xcap::Monitor::all().map_err(said(failed))?;
    monitors.sort_by_key(|m| !m.is_primary().unwrap_or(false));
    let on = |m: &xcap::Monitor| {
        let (left, top) = (m.x().unwrap_or(0), m.y().unwrap_or(0));
        let (width, height) = (m.width().unwrap_or(0) as i32, m.height().unwrap_or(0) as i32);
        (left..left + width).contains(&at.0) && (top..top + height).contains(&at.1)
    };
    let number = monitors.iter().position(on).ok_or("The pointer isn't on a screen.")?;
    let monitor = &monitors[number];
    let (x, y) = (monitor.x().unwrap_or(0), monitor.y().unwrap_or(0));
    let shot = monitor.capture_image().map_err(said(failed))?;
    let spot = (at.0 - x, at.1 - y);
    let (left, top, width, height) = part(spot, shot.dimensions());
    let mut picture = image::imageops::crop_imm(&shot, left, top, width, height).to_image();
    let here = (spot.0 as u32 - left, spot.1 as u32 - top);
    ring(&mut picture, here);
    let mut jpeg = Vec::new();
    let encoder = image::codecs::jpeg::JpegEncoder::new_with_quality(&mut jpeg, JPEG_QUALITY);
    image::DynamicImage::ImageRgba8(picture).to_rgb8().write_with_encoder(encoder).map_err(said(failed))?;
    *VIEW.lock().unwrap_or_else(|e| e.into_inner()) =
        Some(View { left: x + left as i32, top: y + top as i32, width, height, scale: 1.0, screen: number + 1 });
    let text = format!(
        "What's around the pointer on screen {}, {width} by {height}. They're pointing at {}, {}, inside the red ring.",
        number + 1,
        here.0,
        here.1
    );
    Ok((text, BASE64_STANDARD.encode(jpeg)))
}

/// A screen as (description, base64 JPEG), small enough for the model to read cheaply. 1 is the main one.
pub fn screenshot(screen: usize) -> Result<(String, String), String> {
    let failed = "Couldn't take a screenshot";
    let mut monitors = xcap::Monitor::all().map_err(said(failed))?;
    monitors.sort_by_key(|m| !m.is_primary().unwrap_or(false));
    let count = monitors.len();
    let main = monitors.get(screen - 1).ok_or(format!("There's no screen {screen}, only {count}."))?;
    let shot = main.capture_image().map_err(said(failed))?;
    let (picture, (width, height), scale) = encoded(&shot)?;
    let (left, top) = (main.x().unwrap_or(0), main.y().unwrap_or(0));
    *VIEW.lock().unwrap_or_else(|e| e.into_inner()) = Some(View { left, top, width, height, scale, screen });
    Ok((format!("Screen {screen} of {count}, {width} by {height}."), picture))
}

/// Keys held together, like ctrl+shift+t.
pub fn chord(keys: &str) -> Result<Vec<Key>, String> {
    let key = |name: &str| -> Option<Key> {
        Some(match name {
            "ctrl" => Key::Control,
            "alt" => Key::Alt,
            "shift" => Key::Shift,
            "win" => Key::Meta,
            "enter" => Key::Return,
            "tab" => Key::Tab,
            "esc" | "escape" => Key::Escape,
            "space" => Key::Space,
            "backspace" => Key::Backspace,
            "delete" => Key::Delete,
            "home" => Key::Home,
            "end" => Key::End,
            "pageup" => Key::PageUp,
            "pagedown" => Key::PageDown,
            "up" => Key::UpArrow,
            "down" => Key::DownArrow,
            "left" => Key::LeftArrow,
            "right" => Key::RightArrow,
            "f5" => Key::F5,
            "f11" => Key::F11,
            one => {
                let mut letters = one.chars();
                match (letters.next(), letters.next()) {
                    (Some(c), None) if c.is_ascii_alphanumeric() || ",./-=".contains(c) => Key::Unicode(c),
                    _ => return None,
                }
            }
        })
    };
    let found: Option<Vec<Key>> = keys.to_lowercase().split('+').map(|k| key(k.trim())).collect();
    match found {
        Some(found) if !found.is_empty() && found.len() <= 4 => Ok(found),
        _ => Err(format!("\"{keys}\" isn't a key I know.")),
    }
}

/// Whether she's using the mouse and keyboard. No question may be on screen then: her own click could answer it.
pub fn hands_busy() -> bool {
    matches!(HANDS.try_lock(), Err(std::sync::TryLockError::WouldBlock))
}

/// How he pressed with his own hand in front of the camera.
#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Press {
    Once,
    Right,
}

/// His own hand clicks here. Not while the mouse is hers, and not in one of her windows while she's `asking`
/// something: a hand that only scratches a nose would have said yes.
pub fn tap(x: i32, y: i32, how: Press, asking: bool) -> bool {
    let Ok(_hands) = HANDS.try_lock() else { return false };
    let Ok(mut hands) = Enigo::new(&Settings::default()) else { return false };
    let button = match how {
        Press::Once => Button::Left,
        Press::Right => Button::Right,
    };
    hands.move_mouse(x, y, Coordinate::Abs).is_ok()
        && may_tap(asking, || windows::hers_at(x, y))
        && hands.button(button, Direction::Click).is_ok()
}

fn may_tap(asking: bool, hers: impl FnOnce() -> bool) -> bool {
    !(asking && hers())
}

/// He scrolls what's here with his hand: 120 is one notch of a wheel, less is less.
pub fn roll(x: i32, y: i32, by: i32) {
    let Ok(_hands) = HANDS.try_lock() else { return };
    let Ok(mut hands) = Enigo::new(&Settings::default()) else { return };
    if windows::pointer() != Some((x, y)) {
        let _ = hands.move_mouse(x, y, Coordinate::Abs);
    }
    windows::roll(by);
}

const ASKS_HERE: &str =
    "Another window is in front now, and there this needs a yes. Ask for just the steps that are left: Zach is asked.";

const HER_OWN: &str = "That's my own window, and only Zach clicks or types there. Use my own tools for it instead, \
     or bring the program you need to the front.";

/// Whether a step could press a button in her own window, where the questions for Zach are. No yes covers that.
/// `front`: hers is the window in front. `under`: hers is the one at the place clicked.
fn answers_herself(step: &Step, front: bool, under: bool) -> bool {
    match step {
        Step::Click { .. } | Step::DoubleClick { .. } | Step::RightClick { .. } => under,
        Step::Type { .. } => front,
        // These only lead out of it. In exactly this order: "enter+win" would press Enter first.
        Step::Press { keys } => {
            let keys = keys.to_lowercase().replace(' ', "");
            front && !["win", "win+d", "win+e", "win+r", "win+s", "alt+tab"].contains(&keys.as_str())
        }
        Step::Move { .. } | Step::Scroll { .. } => false,
    }
}

/// `stop` is looked at before every step and every few letters. `asked`: Zach said yes to exactly this.
pub fn input(steps: &[Step], stop: &AtomicBool, asked: bool, caution: Caution) -> Result<(), String> {
    let _hands = HANDS.lock().unwrap_or_else(|e| e.into_inner());
    let view = VIEW.lock().unwrap_or_else(|e| e.into_inner()).ok_or("Take a screenshot first.")?;
    let failed = "The mouse or keyboard didn't respond";
    let mut hands = Enigo::new(&Settings::default()).map_err(said(failed))?;
    if asked {
        BEFORE.lock().unwrap_or_else(|e| e.into_inner()).agreed(windows::front_id());
    }
    tell(Seen::Hands { screen: view.area() });
    let _at_work = AtWork;
    let mut judged = None; // the window its words were judged for: a click can bring up another
    each_step(steps, view, stop, |at, step| {
        let under = match step {
            Step::Click { x, y } | Step::DoubleClick { x, y } | Step::RightClick { x, y } => {
                let (x, y) = view.place(*x, *y)?;
                windows::hers_at(x, y)
            }
            _ => false,
        };
        if answers_herself(step, windows::hers_in_front(), under) {
            return Err(HER_OWN.into());
        }
        if !asked && matches!(step, Step::Type { .. } | Step::Press { .. }) && judged != Some(windows::front_id()) {
            let rest = Plan::Input(steps[at..].to_vec());
            if rest.asks_there(&unsent(), caution, windows::place_in_front()) {
                return Err(ASKS_HERE.into());
            }
            judged = Some(windows::front_id());
        }
        if let Some(seen) = seen(step, view) {
            tell(seen);
        }
        let from = windows::front_id();
        let result = perform(&mut hands, step, view);
        BEFORE.lock().unwrap_or_else(|e| e.into_inner()).did(step, from, windows::front_id());
        result.map_err(|err| format!("{failed} ({err})."))
    })
}

fn each_step(
    steps: &[Step],
    view: View,
    stop: &AtomicBool,
    mut act: impl FnMut(usize, &Step) -> Result<(), String>,
) -> Result<(), String> {
    // Every place is checked before anything moves: half a list of steps is worse than none.
    for step in steps {
        if let Step::Click { x, y } | Step::DoubleClick { x, y } | Step::RightClick { x, y } | Step::Move { x, y } =
            step
        {
            view.place(*x, *y)?;
        }
    }
    let mut unless_stopped = |at: usize, step: &Step| {
        if stop.load(Ordering::SeqCst) {
            return Err("Stopped.".to_string());
        }
        act(at, step)
    };
    for (at, step) in steps.iter().enumerate() {
        if let Step::Type { text } = step {
            for piece in text.chars().collect::<Vec<_>>().chunks(TYPED_AT_ONCE) {
                unless_stopped(at, &Step::Type { text: piece.iter().collect() })?;
            }
        } else {
            unless_stopped(at, step)?;
        }
        std::thread::sleep(BETWEEN_STEPS);
    }
    Ok(())
}

fn perform(hands: &mut Enigo, step: &Step, view: View) -> Result<(), String> {
    let text = |err: enigo::InputError| err.to_string();
    let go = |hands: &mut Enigo, x: i32, y: i32| {
        let (x, y) = view.place(x, y)?;
        hands.move_mouse(x, y, Coordinate::Abs).map_err(text)
    };
    // Looked at again for every press of the button: a window can come up while the mouse is on its way.
    let press = |hands: &mut Enigo, button: Button, x: i32, y: i32| {
        let (x, y) = view.place(x, y)?;
        if windows::hers_at(x, y) {
            return Err(HER_OWN.to_string());
        }
        hands.button(button, Direction::Click).map_err(text)
    };
    match step {
        Step::Move { x, y } => go(hands, *x, *y),
        Step::Click { x, y } => {
            go(hands, *x, *y)?;
            press(hands, Button::Left, *x, *y)
        }
        Step::DoubleClick { x, y } => {
            go(hands, *x, *y)?;
            press(hands, Button::Left, *x, *y)?;
            press(hands, Button::Left, *x, *y)
        }
        Step::RightClick { x, y } => {
            go(hands, *x, *y)?;
            press(hands, Button::Right, *x, *y)
        }
        Step::Scroll { x, y, amount } => {
            if let (Some(x), Some(y)) = (x, y) {
                go(hands, *x, *y)?;
            }
            hands.scroll(*amount, Axis::Vertical).map_err(text)
        }
        Step::Type { text: words } => hands.text(words).map_err(text),
        Step::Press { keys } => {
            let keys = chord(keys)?;
            let (last, held) = keys.split_last().ok_or("no key")?;
            let mut result = Ok(());
            for key in held {
                result = result.and(hands.key(*key, Direction::Press));
            }
            result = result.and(hands.key(*last, Direction::Click));
            for key in held.iter().rev() {
                // Always let go, even after a failure: a stuck Ctrl is worse than a missed shortcut.
                let _ = hands.key(*key, Direction::Release);
            }
            result.map_err(text)
        }
    }
}

/// Ends a process and everything it started when dropped: on a stop, a time limit, or the app closing.
struct Tree {
    pid: Option<u32>,
    #[cfg(windows)]
    job: Option<crate::windows::Job>,
}

impl Tree {
    fn of(child: &Child) -> Self {
        Self {
            pid: child.id(),
            #[cfg(windows)]
            job: crate::windows::Job::holding(child),
        }
    }
}

impl Drop for Tree {
    fn drop(&mut self) {
        let Some(pid) = self.pid else { return };
        // Windows keeps the list itself, so nothing gets away between looking and ending.
        #[cfg(windows)]
        if self.job.as_ref().is_some_and(crate::windows::Job::end) {
            return;
        }
        let mut kill = std::process::Command::new("taskkill");
        kill.args(["/T", "/F", "/PID", &pid.to_string()]).stdout(Stdio::null()).stderr(Stdio::null());
        #[cfg(windows)]
        std::os::windows::process::CommandExt::creation_flags(&mut kill, NO_WINDOW);
        let _ = kill.status();
    }
}

fn quiet(program: impl AsRef<OsStr>) -> Command {
    let mut command = Command::new(program);
    #[cfg(windows)]
    command.creation_flags(NO_WINDOW);
    command.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped()).kill_on_drop(true);
    command
}

fn powershell(script: &str) -> Command {
    // Encoded so quotes survive the trip; UTF-8 so names and accents do.
    let full =
        format!("$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.Encoding]::UTF8;\n{script}");
    let bytes: Vec<u8> = full.encode_utf16().flat_map(u16::to_le_bytes).collect();
    let mut command = quiet("powershell.exe");
    command.args(["-NoLogo", "-NoProfile", "-NonInteractive", "-OutputFormat", "Text", "-EncodedCommand"]);
    command.arg(BASE64_STANDARD.encode(bytes));
    command
}

async fn finish(mut child: Child, limit: Duration) -> Result<(bool, String, String), String> {
    let mut tree = Tree::of(&child);
    let (mut out, mut err) = (Vec::new(), Vec::new());
    let (mut stdout, mut stderr) = (child.stdout.take().ok_or("no output")?, child.stderr.take().ok_or("no output")?);
    let all = async {
        let _ = tokio::join!(stdout.read_to_end(&mut out), stderr.read_to_end(&mut err));
        child.wait().await
    };
    let status = tokio::time::timeout(limit, all).await.map_err(|_| "It took too long, so it was stopped.")?;
    let status = status.map_err(said("It didn't run"))?;
    tree.pid = None;
    Ok((status.success(), String::from_utf8_lossy(&out).into_owned(), String::from_utf8_lossy(&err).into_owned()))
}

pub async fn command(script: &str, folder: Option<&Path>) -> Result<String, String> {
    let mut command = powershell(script);
    if let Some(folder) = folder {
        command.current_dir(folder);
    }
    let child = command.spawn().map_err(said("Couldn't start PowerShell"))?;
    let (ok, out, err) = finish(child, COMMAND_TIME).await?;
    let both = [out.trim(), err.trim()].into_iter().filter(|t| !t.is_empty()).collect::<Vec<_>>().join("\n");
    let both = if both.is_empty() { "No output.".to_string() } else { shorten(&both) };
    Ok(if ok { both } else { format!("It ended with an error.\n{both}") })
}

/// Everything that can be started by name, as "name<tab>what opens it": the Start menu, Steam's games, the shortcuts
/// on the desktop, and programs that only registered where they are.
const APPS: &str = r#"
Get-StartApps | ForEach-Object { "$($_.Name)`t$($_.AppID)" }
$steam = (Get-ItemProperty HKCU:\Software\Valve\Steam -ErrorAction SilentlyContinue).SteamPath
if ($steam) {
  "Steam`tsteam://open/main"
  $folders = Get-Content "$steam\steamapps\libraryfolders.vdf" -Encoding UTF8 -ErrorAction SilentlyContinue
  foreach ($line in $folders) {
    if ($line -notmatch '"path"\s+"(.+)"') { continue }
    $games = Get-ChildItem "$($Matches[1].Replace('\\', '\'))\steamapps\appmanifest_*.acf" -ErrorAction SilentlyContinue
    foreach ($game in $games) {
      $about = Get-Content $game.FullName -Raw -Encoding UTF8
      if ($about -match '"name"\s+"(.+)"') { "$($Matches[1])`tsteam://rungameid/$($game.BaseName -replace '\D')" }
    }
  }
}
foreach ($desktop in [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('CommonDesktopDirectory')) {
  Get-ChildItem "$desktop\*" -Include *.lnk, *.url -ErrorAction SilentlyContinue |
    ForEach-Object { "$($_.BaseName)`t$($_.FullName)" }
}
foreach ($hive in 'HKCU', 'HKLM') {
  $keys = Get-ChildItem "${hive}:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths" -ErrorAction SilentlyContinue
  foreach ($key in $keys) {
    $at = "$($key.GetValue(''))".Trim('"')
    if ($at -like '*.exe' -and (Test-Path -LiteralPath $at)) { "$($key.PSChildName -replace '\.exe$')`t$at" }
  }
}
"#;

/// The app or game with a name, as (name, what opens it). An exact name wins; otherwise it has to be the only match.
pub async fn find_app(name: &str) -> Result<(String, String), String> {
    let child = powershell(APPS).spawn().map_err(said("Couldn't read the list of apps"))?;
    let (_, out, _) = finish(child, Duration::from_secs(15)).await?;
    pick_app(name, &out)
}

/// The words of a name without capitals and punctuation: nobody says the colon in a title.
fn spoken(name: &str) -> Vec<String> {
    name.to_lowercase().split(|c: char| !c.is_alphanumeric()).filter(|w| !w.is_empty()).map(str::to_owned).collect()
}

struct Entry<'a> {
    name: &'a str,
    opens: &'a str,
    words: Vec<String>,
}

fn pick_app(name: &str, list: &str) -> Result<(String, String), String> {
    let wanted = spoken(name);
    if wanted.is_empty() {
        return Err("The request has no name to look for.".into());
    }
    let mut apps: Vec<Entry> = list
        .lines()
        .filter_map(|l| l.trim_end().split_once('\t'))
        .map(|(name, opens)| Entry { name, opens, words: spoken(name) })
        .collect();
    apps.sort_by_key(|e| e.opens.starts_with("http")); // some programs leave a link to their site under the same name
    let owned = |e: &Entry| (e.name.to_string(), e.opens.to_string());
    if let Some(app) = apps.iter().find(|e| e.words == wanted) {
        return Ok(owned(app));
    }
    let all = wanted.join(" ");
    let mut seen = std::collections::HashSet::new();
    let near: Vec<&Entry> = apps
        .iter()
        .filter(|e| e.words.join(" ").contains(&all) || wanted.iter().all(|w| e.words.contains(w)))
        .filter(|e| !e.words.iter().any(|w| w.contains("uninstall")))
        .filter(|e| seen.insert(e.words.clone()))
        .collect();
    match near.as_slice() {
        [] => Err(format!("There's no app or game called {name} on this PC.")),
        [one] => Ok(owned(one)),
        many => {
            let names: Vec<&str> = many.iter().take(5).map(|e| e.name).collect();
            Err(format!("Which one: {}?", names.join(", ")))
        }
    }
}

pub fn open_app(id: &str) -> Result<(), String> {
    let path = Path::new(id);
    let on_its_own = id.starts_with("steam://") || (path.is_absolute() && path.is_file());
    std::process::Command::new("explorer.exe")
        .arg(if on_its_own { id.to_string() } else { format!("shell:AppsFolder\\{id}") })
        .spawn()
        .map(|_| ())
        .map_err(said("Couldn't open it"))
}

/// The PATH without the folder a session works in. Compared resolved: capitals, short names and links all
/// give one folder many spellings.
fn path_outside(path: &OsStr, folder: &Path) -> Vec<PathBuf> {
    std::env::split_paths(path).filter(|dir| dir.is_absolute() && is_outside(dir, folder)).collect()
}

/// False too when either can't be resolved.
fn is_outside(path: &Path, folder: &Path) -> bool {
    match (path.canonicalize(), folder.canonicalize()) {
        (Ok(path), Ok(folder)) => !path.starts_with(folder),
        _ => false,
    }
}

/// Claude Code as installed on this PC, never one lying in the folder it's about to work in.
fn find_claude(dirs: &[PathBuf], folder: &Path) -> Option<PathBuf> {
    dirs.iter()
        .flat_map(|dir| ["claude.exe", "claude.cmd"].map(|name| dir.join(name)))
        .find(|file| file.is_file() && is_outside(file, folder))
}

/// It edits files and nothing else, which is what the question promises. The folder's own settings, hooks and
/// MCP servers are left out: whoever wrote the project would otherwise get to run commands here.
const CODE_ARGS: [&str; 10] = [
    "-p",
    "--output-format",
    "json",
    "--permission-mode",
    "acceptEdits",
    "--setting-sources",
    "user",
    "--strict-mcp-config",
    "--disallowedTools",
    "Bash,PowerShell",
];

/// A Claude Code session in a folder.
pub fn start_code(folder: &Path, task: &str) -> Result<Coding, String> {
    let path = std::env::var_os("PATH").unwrap_or_default();
    let dirs = path_outside(&path, folder);
    let claude = find_claude(&dirs, folder).ok_or("Claude Code isn't installed on this PC.")?;
    let mut command = quiet(&claude);
    command.args(CODE_ARGS);
    // claude.cmd starts node by name, and cmd.exe would look for that in the working folder first.
    command.env("NoDefaultCurrentDirectoryInExePath", "1");
    command.env("PATH", std::env::join_paths(&dirs).map_err(said("Couldn't start Claude Code"))?);
    // The task goes in through stdin, so nothing in it can be read as part of a command line.
    command.current_dir(folder).stdin(Stdio::piped()).env_remove("CLAUDECODE").env_remove("CLAUDE_CODE_ENTRYPOINT");
    let child = command.spawn().map_err(said("Couldn't start Claude Code"))?;
    Ok(Coding { child, task: task.to_string(), _folder: folder.to_path_buf() })
}

pub struct Coding {
    child: Child,
    task: String,
    _folder: PathBuf,
}

impl Coding {
    /// Waits for it to end: (went well, what it reported).
    pub async fn report(mut self) -> (bool, String) {
        if let Some(mut stdin) = self.child.stdin.take() {
            let _ = stdin.write_all(self.task.as_bytes()).await;
        }
        match finish(self.child, CODE_TIME).await {
            Ok((ok, out, err)) => read_report(ok, &out, &err),
            Err(problem) => (false, problem),
        }
    }
}

fn read_report(ok: bool, out: &str, err: &str) -> (bool, String) {
    let parsed: Option<serde_json::Value> = serde_json::from_str(out.trim()).ok();
    match parsed.as_ref().and_then(|v| Some((v, v.get("result")?.as_str()?))) {
        Some((v, text)) => (ok && v.get("is_error").and_then(|e| e.as_bool()) != Some(true), shorten(text)),
        None => (false, shorten(if err.trim().is_empty() { "It ended without a report." } else { err.trim() })),
    }
}

pub(crate) fn shorten(text: &str) -> String {
    if text.chars().count() <= MAX_OUTPUT {
        return text.to_string();
    }
    let half = MAX_OUTPUT / 2;
    let start: String = text.chars().take(half).collect();
    let end: Vec<char> = text.chars().rev().take(half).collect();
    format!("{start}\n[...]\n{}", end.into_iter().rev().collect::<String>())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_window_is_cut_out_of_its_screen_and_never_past_the_edge() {
        let screen = Area { left: 2560, top: 174, width: 1920, height: 1080 };
        let window = |left, top, width, height| covered(Area { left, top, width, height }, screen);
        assert_eq!(window(2660, 274, 800, 600), Some((100, 100, 800, 600)));
        assert_eq!(window(2552, 166, 1936, 1096), Some((0, 0, 1920, 1080)), "maximized ones stick out a little");
        assert_eq!(window(0, 0, 800, 600), None);
    }

    #[test]
    fn the_effects_show_where_she_is_but_not_what_she_types() {
        let view = View { left: 2560, top: 174, width: 1280, height: 720, scale: 1.5, screen: 2 };
        let at = Seen::Click { x: 2710, y: 324, how: "twice" };
        assert_eq!(seen(&Step::DoubleClick { x: 100, y: 100 }, view), Some(at));
        assert_eq!(seen(&Step::Click { x: 5000, y: 1 }, view), None);
        assert_eq!(seen(&Step::Type { text: "h\u{e9}llo".into() }, view), Some(Seen::Type { letters: 5 }));
        assert_eq!(seen(&Step::Press { keys: "a".into() }, view), Some(Seen::Type { letters: 1 }));
        assert_eq!(seen(&Step::Press { keys: "ctrl+s".into() }, view), Some(Seen::Press { keys: "ctrl+s".into() }));
        assert_eq!(view.area(), Area { left: 2560, top: 174, width: 1920, height: 1080 });
        let sent = serde_json::to_value(Seen::HandsOff).unwrap();
        assert_eq!(sent, serde_json::json!({"do": "hands_off"}));
    }

    #[test]
    fn a_hand_cant_answer_her_question() {
        assert!(may_tap(false, || true) && may_tap(true, || false));
        assert!(!may_tap(true, || true));
    }

    #[test]
    fn clicks_land_where_the_picture_showed_them() {
        let view = View { left: 100, top: 0, width: 1280, height: 720, scale: 2.0, screen: 1 };
        assert_eq!(view.place(10, 20), Ok((120, 40)));
        assert!(view.place(1280, 0).is_err() && view.place(-1, 0).is_err());
    }

    #[test]
    fn keys_are_known_or_refused() {
        assert_eq!(chord("Ctrl+S").unwrap(), vec![Key::Control, Key::Unicode('s')]);
        assert!(chord("ctrl+banana").is_err() && chord("").is_err() && chord("a+b+c+d+e").is_err());
    }

    #[test]
    fn an_app_is_found_by_name_or_asked_about() {
        let list = "Spotify\tSpotify.exe\r\nVisual Studio Code\tcode\r\nVisual Studio 2026\tvs\r\nUninstall Zed\tu\r\n";
        assert_eq!(pick_app("spotify", list).unwrap().1, "Spotify.exe");
        assert_eq!(pick_app("studio code", list).unwrap().1, "code");
        assert!(pick_app("visual studio", list).unwrap_err().contains("Which one"));
        assert!(pick_app("zed", list).is_err());
    }

    #[test]
    fn games_are_found_however_their_name_is_written() {
        let list = "Discord\thttps://a.test/discord\nDiscord\tcom.squirrel.Discord\nSteam\tsteam://open/main\n\
            Steam Support Center\thttps://help.test\nHollow Knight\tsteam://rungameid/1\n\
            Hollow Knight: Silksong\tsteam://rungameid/2\nHollow Knight: Silksong\tC:\\Desktop\\Silksong.url\n";
        for name in ["Hollow Knight Silksong", "hollow knight: silksong", "silksong", "Silksong Hollow Knight"] {
            assert_eq!(pick_app(name, list).unwrap().1, "steam://rungameid/2", "{name}");
        }
        assert_eq!(pick_app("hollow knight", list).unwrap().1, "steam://rungameid/1");
        assert_eq!(pick_app("Steam", list).unwrap().1, "steam://open/main");
        assert_eq!(pick_app("discord", list).unwrap().1, "com.squirrel.Discord");
        assert!(pick_app("!!", list).is_err());
    }

    #[test]
    fn stopped_input_does_nothing_more() {
        let stop = AtomicBool::new(true);
        let steps = [Step::Type { text: "x".into() }];
        let view = View { left: 0, top: 0, width: 10, height: 10, scale: 1.0, screen: 1 };
        let mut done = 0;
        let result = each_step(&steps, view, &stop, |_, _| {
            done += 1;
            Ok(())
        });
        assert!(result.is_err());
        assert_eq!(done, 0);
    }

    #[test]
    fn long_text_is_typed_in_pieces_so_a_stop_can_land() {
        let stop = AtomicBool::new(false);
        let view = View { left: 0, top: 0, width: 10, height: 10, scale: 1.0, screen: 1 };
        let mut typed = Vec::new();
        let result = each_step(&[Step::Type { text: "x".repeat(100) }], view, &stop, |_, step| {
            if let Step::Type { text } = step {
                typed.push(text.len());
            }
            stop.store(true, Ordering::SeqCst);
            Ok(())
        });
        assert!(result.is_err());
        assert_eq!(typed, [TYPED_AT_ONCE]);
    }

    #[test]
    fn claude_code_is_never_taken_from_the_project_folder() {
        let (project, tools) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
        for dir in [&project, &tools] {
            std::fs::write(dir.path().join("claude.cmd"), "").unwrap();
        }
        let shouted = PathBuf::from(project.path().to_string_lossy().to_uppercase()); // the same folder to Windows
        let dirs = [Path::new("."), Path::new(""), project.path(), &shouted, tools.path()];
        let path = std::env::join_paths(dirs).unwrap();
        let kept = path_outside(&path, project.path());
        assert_eq!(kept, [tools.path()]);
        assert_eq!(find_claude(&kept, project.path()), Some(tools.path().join("claude.cmd")));
    }

    #[test]
    fn a_project_cannot_give_its_coding_session_more_rights() {
        let after = |flag: &str| CODE_ARGS.iter().skip_while(|a| **a != flag).nth(1).copied();
        assert_eq!(after("--setting-sources"), Some("user")); // not the folder's own hooks and permissions
        assert_eq!(after("--disallowedTools"), Some("Bash,PowerShell"));
        assert!(CODE_ARGS.contains(&"--strict-mcp-config"));
    }

    #[test]
    fn long_output_keeps_both_ends() {
        let text = format!("start{}end", "x".repeat(20_000));
        let short = shorten(&text);
        assert!(short.starts_with("start") && short.ends_with("end") && short.chars().count() < 8100);
    }

    fn typed(text: &str) -> Step {
        Step::Type { text: text.into() }
    }

    fn press(keys: &str) -> Step {
        Step::Press { keys: keys.into() }
    }

    #[test]
    fn what_was_typed_is_kept_where_it_was_typed() {
        let click = Step::Click { x: 1, y: 1 };
        let mut before = Before::default();
        for step in [typed("a"), press("b"), typed("cx"), press("backspace")] {
            before.did(&step, 1, 1);
        }
        assert_eq!(before.steps(1), [typed("abc")]);
        before.did(&click, 1, 2);
        before.did(&typed("c"), 2, 2);
        assert_eq!(before.steps(1), [typed("abc"), click.clone()]);
        assert_eq!(before.steps(2), [click.clone(), typed("c")]);
        before.did(&press("enter"), 2, 2);
        assert_eq!(before.steps(2), std::slice::from_ref(&click), "sent, so it's gone");
        assert_eq!(before.steps(1), [typed("abc"), click], "nothing was sent here");
        before.did(&press("backspace"), 2, 2);
        before.did(&press("tab"), 2, 2);
        assert_eq!(before.steps(2), [Step::Click { x: 1, y: 1 }, press("backspace")]);
    }

    #[test]
    fn enter_that_brings_up_another_window_sends_nothing_there() {
        let mut before = Before::default();
        before.did(&typed("power"), 2, 2);
        before.did(&typed("a"), 1, 1);
        before.did(&press("enter"), 1, 2);
        assert!(before.steps(1).is_empty());
        assert_eq!(before.steps(2), [typed("power"), press("tab")]);
        before.did(&typed("b"), 1, 2);
        assert_eq!(before.steps(2)[2], typed("b"), "it may have come up halfway");
    }

    #[test]
    fn a_yes_keeps_the_end_of_a_long_text() {
        let mut before = Before::default();
        before.did(&typed(&format!("{}power", "é ".repeat(3000))), 1, 1);
        before.did(&press("tab"), 1, 1);
        before.agreed(1);
        let kept = before.steps(1);
        assert!(!too_many(&kept));
        assert!(Plan::Input(vec![typed("shell")]).asks_after(&kept, Caution::Screen));
        let mut other = Before::default();
        for step in [typed(&format!("{}power", "a ".repeat(3000))), press("tab"), press("backspace")] {
            other.did(&step, 1, 1);
        }
        other.agreed(1);
        assert_eq!(other.steps(1)[1..], [press("tab"), press("backspace")], "deleted in the next field, not here");
        before.did(&typed("hi"), 1, 1);
        let back = Plan::Input(vec![press("shift+tab"), typed("shell")]);
        assert!(back.asks_after(&before.steps(1), Caution::Screen), "it's still a field of its own");
    }

    #[test]
    fn enter_in_one_field_leaves_what_is_in_another() {
        let mut before = Before::default();
        for step in [typed("half"), press("tab"), typed("hi"), press("enter")] {
            before.did(&step, 1, 1);
        }
        assert_eq!(before.steps(1), [typed("half"), press("tab")]);
    }

    #[test]
    fn nothing_pushes_unsent_words_out() {
        let mut before = Before::default();
        before.did(&typed("half"), 1, 1);
        before.did(&press("left"), 1, 1);
        for _ in 0..500 {
            before.did(&press("tab"), 1, 1);
        }
        assert_eq!(before.steps(1), [typed("half"), press("left")], "moving the caret is what matters");
        for _ in 0..500 {
            before.did(&typed("x"), 1, 1);
            before.did(&press("tab"), 1, 1);
        }
        let steps = before.steps(1);
        assert_eq!((steps.len(), &steps[0]), (1002, &typed("half")));
        assert!(Plan::Input(vec![typed("hello")]).asks_after(&steps, Caution::Screen));
        before.agreed(1);
        let kept = before.steps(1);
        assert!(!too_many(&kept) && kept.iter().any(writes), "after a yes the latest are still judged");
        before.agreed(1);
        assert_eq!(before.steps(1), kept, "nothing goes when it can be judged");
    }

    #[test]
    fn a_report_is_read_from_claude_codes_json() {
        assert_eq!(read_report(true, r#"{"result":"Fixed it.","is_error":false}"#, ""), (true, "Fixed it.".into()));
        assert_eq!(read_report(true, r#"{"result":"No.","is_error":true}"#, ""), (false, "No.".into()));
        assert_eq!(read_report(false, "", "not logged in"), (false, "not logged in".into()));
    }

    #[cfg(windows)]
    #[tokio::test]
    async fn a_command_runs_as_written() {
        let out = command("Write-Output \"it's `\"quoted`\" \u{e9}\"", None).await.unwrap();
        assert_eq!(out, "it's \"quoted\" \u{e9}");
        assert!(command("exit 3", None).await.unwrap().contains("ended with an error"));
    }

    #[cfg(windows)]
    #[tokio::test]
    async fn stopping_a_command_ends_what_it_started() {
        let dir = tempfile::tempdir().unwrap();
        let mark = dir.path().join("late.txt");
        let script = format!("cmd /c \"ping -n 4 127.0.0.1 >nul & echo late> {}\"", mark.display());
        let stopped = tokio::time::timeout(Duration::from_millis(1200), command(&script, None)).await;
        assert!(stopped.is_err());
        tokio::time::sleep(Duration::from_secs(4)).await;
        assert!(!mark.exists());
    }

    #[cfg(windows)]
    #[tokio::test]
    async fn stopping_reaches_what_was_started_by_something_already_gone() {
        let dir = tempfile::tempdir().unwrap();
        let (began, late) = (dir.path().join("began.txt"), dir.path().join("late.txt"));
        let inner =
            format!("/c echo x> {} & ping -n 7 127.0.0.1 >nul & echo late> {}", began.display(), late.display());
        let script = format!(
            "powershell -NoProfile -Command {{ Start-Process cmd -WindowStyle Hidden -ArgumentList '{inner}' }}; \
             Start-Sleep 20"
        );
        let stopped = tokio::time::timeout(Duration::from_secs(4), command(&script, None)).await;
        assert!(stopped.is_err());
        assert!(began.exists(), "it was running when it was stopped");
        tokio::time::sleep(Duration::from_secs(6)).await;
        assert!(!late.exists());
    }

    #[test]
    fn she_never_clicks_or_types_in_her_own_window() {
        let click = Step::Click { x: 5, y: 5 };
        for step in [&click, &Step::DoubleClick { x: 5, y: 5 }, &Step::RightClick { x: 5, y: 5 }] {
            assert!(answers_herself(step, false, true), "{step:?}");
            assert!(!answers_herself(step, true, false), "what is clicked counts, not what is in front: {step:?}");
        }
        for step in [
            typed("yes"),
            press("enter"),
            press("space"),
            press("tab"),
            press("ctrl+v"),
            press("enter+win"),
            press("space+win"),
            press("tab+win"),
            press("win+enter"),
            press("enter+alt+tab"),
        ] {
            assert!(answers_herself(&step, true, false), "{step:?}");
            assert!(!answers_herself(&step, false, true), "{step:?}");
        }
        for step in [press("win"), press("win+e"), press("alt+tab"), Step::Move { x: 5, y: 5 }] {
            assert!(!answers_herself(&step, true, true), "that only gets out of it: {step:?}");
        }
    }

    #[test]
    fn what_is_around_the_pointer_stays_on_the_screen() {
        assert_eq!(part((1280, 720), (2560, 1440)), (730, 320, 1100, 800));
        assert_eq!(part((3, 2), (2560, 1440)), (0, 0, 1100, 800));
        assert_eq!(part((2559, 1439), (2560, 1440)), (1460, 640, 1100, 800));
        assert_eq!(part((500, 400), (1024, 768)), (0, 0, 1024, 768), "a small screen is shown whole");
    }

    #[test]
    fn a_ring_marks_the_spot_and_leaves_it_visible() {
        let mut picture = image::RgbaImage::from_pixel(100, 100, image::Rgba([9, 9, 9, 255]));
        ring(&mut picture, (50, 50));
        assert_eq!(picture.get_pixel(50, 50).0[0], 9);
        assert_eq!(picture.get_pixel(76, 50).0[0], 255);
        ring(&mut picture, (0, 0)); // at the edge there's just less of it
    }

    #[test]
    fn a_hand_goes_before_the_mouse_only_while_it_is_up() {
        points((-40, 12));
        assert_eq!(pointed(), Some((-40, 12)));
        *HAND.lock().unwrap() = Instant::now().checked_sub(HAND_FRESH * 2).map(|then| ((-40, 12), then));
        assert_ne!(pointed(), Some((-40, 12)));
    }

    #[test]
    #[ignore = "looks at the real screen: cargo test -- --ignored the_real_pointer --nocapture"]
    fn the_real_pointer_can_be_looked_at() {
        let (text, picture) = around_pointer().unwrap();
        println!("{text}");
        assert!(picture.len() > 1000);
    }
}
