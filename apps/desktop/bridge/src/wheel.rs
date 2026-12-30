//! The middle mouse button, held still: her menu, wherever the pointer is (docs/desktop.md#the-wheel).
//!
//! Programs need that button too. A click, and a press that moves (panning a drawing, turning a camera), still reach
//! them; only holding it still is hers. What's pressed by software isn't looked at, so she can't open it herself.

use std::sync::atomic::{AtomicBool, Ordering};

/// Held this long without moving, it's for her.
const HOLD_MS: u32 = 220;
const STILL_PX: i32 = 7;

/// Whether holding the button does anything at all right now.
static ON: AtomicBool = AtomicBool::new(false);

pub fn listen(on: bool) {
    ON.store(on, Ordering::SeqCst);
}

pub type At = (i32, i32);

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Wheel {
    Open(At),
    Release(At),
}

/// What to do with a mouse event: whether the program under the pointer gets it, and what else there is to do.
#[derive(Debug, Clone, Copy, PartialEq, Default)]
struct Verdict {
    swallow: bool,
    then: Option<Then>,
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Then {
    Tell(Wheel),
    /// It wasn't for her: press the button there after all.
    Press(At),
    Click(At),
}

#[derive(Debug, Clone, Copy, PartialEq, Default)]
enum Button {
    #[default]
    Up,
    /// Down, and nobody has been told yet.
    Waiting {
        at: At,
        since: u32,
    },
    /// The program under the pointer has it.
    Theirs,
    Open,
}

impl Button {
    fn down(&mut self, at: At, now: u32, on: bool) -> Verdict {
        if !on {
            *self = Self::Theirs;
            return Verdict::default();
        }
        *self = Self::Waiting { at, since: now };
        Verdict { swallow: true, then: None }
    }

    fn moved(&mut self, to: At) -> Verdict {
        match *self {
            Self::Waiting { at, .. } if (to.0 - at.0).abs().max((to.1 - at.1).abs()) > STILL_PX => {
                *self = Self::Theirs;
                Verdict { swallow: false, then: Some(Then::Press(at)) }
            }
            _ => Verdict::default(),
        }
    }

    fn up(&mut self, at: At) -> Verdict {
        match std::mem::take(self) {
            Self::Waiting { at, .. } => Verdict { swallow: true, then: Some(Then::Click(at)) },
            Self::Open => Verdict { swallow: true, then: Some(Then::Tell(Wheel::Release(at))) },
            Self::Theirs | Self::Up => Verdict::default(),
        }
    }

    fn tick(&mut self, now: u32) -> Option<Then> {
        match *self {
            Self::Waiting { at, since } if now.wrapping_sub(since) >= HOLD_MS => {
                *self = Self::Open;
                Some(Then::Tell(Wheel::Open(at)))
            }
            _ => None,
        }
    }
}

/// Starts looking at the mouse, in a thread of its own: Windows waits for the answer to every movement.
pub fn start(tell: impl Fn(Wheel) + Send + 'static) {
    #[cfg(windows)]
    std::thread::spawn(move || hook::run(tell));
    #[cfg(not(windows))]
    drop(tell);
}

#[cfg(windows)]
mod hook {
    use std::cell::{Cell, RefCell};
    use std::collections::VecDeque;
    use std::ptr::null_mut;
    use std::sync::atomic::Ordering;

    use windows_sys::Win32::Foundation::{LPARAM, LRESULT, WPARAM};
    use windows_sys::Win32::System::SystemInformation::GetTickCount;
    use windows_sys::Win32::System::Threading::GetCurrentThreadId;
    use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
        SendInput, INPUT, INPUT_0, INPUT_MOUSE, MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, MOUSEINPUT,
        MOUSE_EVENT_FLAGS,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        CallNextHookEx, GetMessageW, PostThreadMessageW, SetTimer, SetWindowsHookExW, HC_ACTION, LLMHF_INJECTED, MSG,
        MSLLHOOKSTRUCT, WH_MOUSE_LL, WM_APP, WM_MBUTTONDOWN, WM_MBUTTONUP, WM_MOUSEMOVE, WM_TIMER,
    };

    use super::{Button, Then, Wheel, ON};

    const LOOK_EVERY_MS: u32 = 30;

    thread_local! {
        static BUTTON: Cell<Button> = const { Cell::new(Button::Up) };
        static TODO: RefCell<VecDeque<Then>> = const { RefCell::new(VecDeque::new()) };
    }

    unsafe extern "system" fn seen(code: i32, message: WPARAM, detail: LPARAM) -> LRESULT {
        if code == HC_ACTION as i32 {
            // SAFETY: for this code Windows passes a MSLLHOOKSTRUCT that lives as long as the call.
            let event = unsafe { &*(detail as *const MSLLHOOKSTRUCT) };
            let at = (event.pt.x, event.pt.y);
            if event.flags & LLMHF_INJECTED == 0 {
                let mut button = BUTTON.get();
                let verdict = match message as u32 {
                    WM_MBUTTONDOWN => button.down(at, event.time, ON.load(Ordering::SeqCst)),
                    WM_MBUTTONUP => button.up(at),
                    WM_MOUSEMOVE => button.moved(at),
                    _ => Default::default(),
                };
                BUTTON.set(button);
                if let Some(then) = verdict.then {
                    // Not from in here: what's sent now would come back to this hook before it has answered.
                    TODO.with_borrow_mut(|todo| todo.push_back(then));
                    // SAFETY: a message without pointers, to this thread.
                    unsafe { PostThreadMessageW(GetCurrentThreadId(), WM_APP, 0, 0) };
                }
                if verdict.swallow {
                    return 1;
                }
            }
        }
        // SAFETY: the arguments as they came in.
        unsafe { CallNextHookEx(null_mut(), code, message, detail) }
    }

    fn press(flags: &[MOUSE_EVENT_FLAGS]) {
        let inputs: Vec<INPUT> = flags
            .iter()
            .map(|&flags| INPUT {
                r#type: INPUT_MOUSE,
                Anonymous: INPUT_0 {
                    mi: MOUSEINPUT { dx: 0, dy: 0, mouseData: 0, dwFlags: flags, time: 0, dwExtraInfo: 0 },
                },
            })
            .collect();
        // SAFETY: the array outlives the call; its length and the size of an entry are passed.
        unsafe { SendInput(inputs.len() as u32, inputs.as_ptr(), size_of::<INPUT>() as i32) };
    }

    fn carry_out(then: Then, tell: &impl Fn(Wheel)) {
        match then {
            Then::Tell(news) => tell(news),
            // Where the pointer is by now: a few pixels on, and moving it back would show.
            Then::Press(_) => press(&[MOUSEEVENTF_MIDDLEDOWN]),
            Then::Click(_) => press(&[MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP]),
        }
    }

    pub fn run(tell: impl Fn(Wheel)) {
        // SAFETY: the hook lives as long as this thread, which runs until the app ends.
        unsafe {
            if SetWindowsHookExW(WH_MOUSE_LL, Some(seen), null_mut(), 0).is_null() {
                return;
            }
            SetTimer(null_mut(), 0, LOOK_EVERY_MS, None);
            let mut message: MSG = std::mem::zeroed();
            while GetMessageW(&mut message, null_mut(), 0, 0) > 0 {
                if message.message == WM_TIMER {
                    let mut button = BUTTON.get();
                    let due = button.tick(GetTickCount());
                    BUTTON.set(button);
                    if let Some(then) = due {
                        carry_out(then, &tell);
                    }
                }
                while let Some(then) = TODO.with_borrow_mut(VecDeque::pop_front) {
                    carry_out(then, &tell);
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const HERE: At = (500, 400);
    const KEPT: Verdict = Verdict { swallow: true, then: None };

    #[test]
    fn held_still_it_opens_and_letting_go_picks() {
        let mut button = Button::default();
        assert_eq!(button.down(HERE, 1000, true), KEPT);
        assert_eq!(button.moved((503, 398)), Verdict::default(), "a hand is never quite still");
        assert_eq!(button.tick(1100), None);
        assert_eq!(button.tick(1000 + HOLD_MS), Some(Then::Tell(Wheel::Open(HERE))));
        assert_eq!(button.tick(2000), None, "once");
        assert_eq!(button.moved((700, 400)), Verdict::default(), "the pointer still moves");
        let picked = Verdict { swallow: true, then: Some(Then::Tell(Wheel::Release((700, 400)))) };
        assert_eq!(button.up((700, 400)), picked);
        assert_eq!(button, Button::Up);
    }

    #[test]
    fn a_click_is_still_a_click() {
        let mut button = Button::default();
        button.down(HERE, 0, true);
        assert_eq!(button.up((501, 400)), Verdict { swallow: true, then: Some(Then::Click(HERE)) });
        assert_eq!(button.tick(5000), None);
    }

    #[test]
    fn a_drag_belongs_to_the_program() {
        let mut button = Button::default();
        button.down(HERE, 0, true);
        assert_eq!(button.moved((520, 400)), Verdict { swallow: false, then: Some(Then::Press(HERE)) });
        assert_eq!(button.moved((560, 400)), Verdict::default());
        assert_eq!(button.tick(5000), None, "however long it takes");
        assert_eq!(button.up((560, 400)), Verdict::default());
    }

    #[test]
    fn switched_off_nothing_is_kept() {
        let mut button = Button::default();
        assert_eq!(button.down(HERE, 0, false), Verdict::default());
        assert_eq!((button.tick(5000), button.up(HERE)), (None, Verdict::default()));
    }

    #[test]
    fn the_clock_may_start_over_while_it_is_held() {
        let mut button = Button::default();
        button.down(HERE, u32::MAX - 100, true);
        assert_eq!(button.tick(HOLD_MS), Some(Then::Tell(Wheel::Open(HERE))));
    }
}
