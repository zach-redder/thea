//! The windows on screen: which there are, and moving them about.

use crate::policy::WindowAct;

#[derive(Debug, Clone, PartialEq)]
struct Open {
    handle: isize,
    title: String,
}

/// The one window meant by part of a title. An exact title wins.
fn pick<'a>(wanted: &str, open: &'a [Open]) -> Result<&'a Open, String> {
    let wanted = wanted.to_lowercase();
    if let Some(window) = open.iter().find(|w| w.title.to_lowercase() == wanted) {
        return Ok(window);
    }
    match open.iter().filter(|w| w.title.to_lowercase().contains(&wanted)).collect::<Vec<_>>().as_slice() {
        [] => Err("No open window is called that.".into()),
        [one] => Ok(one),
        many => {
            let titles: Vec<&str> = many.iter().take(5).map(|w| w.title.as_str()).collect();
            Err(format!("Which one: {}?", titles.join("; ")))
        }
    }
}

pub fn list() -> Result<String, String> {
    let titles: Vec<String> = system::open().into_iter().map(|w| w.title).collect();
    Ok(if titles.is_empty() { "No windows are open.".into() } else { titles.join("\n") })
}

/// The full title of the window meant, so that's what Zach is asked about and what is changed.
pub fn find(title: &str) -> Result<String, String> {
    pick(title, &system::open()).map(|w| w.title.clone())
}

pub fn change(act: WindowAct, title: &str) -> Result<String, String> {
    let open = system::open();
    let window = pick(title, &open)?;
    system::change(act, window.handle);
    Ok(match act {
        WindowAct::Focus => format!("{} is in front.", window.title),
        WindowAct::Minimize => format!("Minimized {}.", window.title),
        WindowAct::Maximize => format!("Maximized {}.", window.title),
        // Asked, not forced: a program with unsaved work asks him about it.
        WindowAct::Close => format!("Asked {} to close.", window.title),
    })
}

pub fn active() -> Result<String, String> {
    let title = system::front().0;
    Ok(if title.is_empty() { "No window is in front.".into() } else { title })
}

pub fn terminal_in_front() -> bool {
    is_terminal(&system::front().1)
}

fn is_terminal(class: &str) -> bool {
    matches!(class, "ConsoleWindowClass" | "CASCADIA_HOSTING_WINDOW_CLASS" | "mintty" | "PseudoConsoleWindow")
}

#[cfg(windows)]
mod system {
    use windows_sys::core::BOOL;
    use windows_sys::Win32::Foundation::{HWND, LPARAM};
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        EnumWindows, GetClassNameW, GetForegroundWindow, GetWindow, GetWindowLongW, GetWindowTextW, IsIconic,
        IsWindowVisible, PostMessageW, SetForegroundWindow, ShowWindow, GWL_EXSTYLE, GW_OWNER, SW_MAXIMIZE,
        SW_MINIMIZE, SW_RESTORE, WM_CLOSE, WS_EX_TOOLWINDOW,
    };

    use super::Open;
    use crate::policy::WindowAct;

    fn title(window: HWND) -> String {
        let mut text = [0u16; 512];
        // SAFETY: the buffer outlives the call and its real length is passed; a dead window returns 0.
        let length = unsafe { GetWindowTextW(window, text.as_mut_ptr(), text.len() as i32) };
        String::from_utf16_lossy(&text[..length.max(0) as usize])
    }

    /// (title, class) of the window in front.
    pub fn front() -> (String, String) {
        let mut class = [0u16; 256];
        // SAFETY: as above.
        let window = unsafe { GetForegroundWindow() };
        let length = unsafe { GetClassNameW(window, class.as_mut_ptr(), class.len() as i32) };
        (title(window), String::from_utf16_lossy(&class[..length.max(0) as usize]))
    }

    unsafe extern "system" fn collect(window: HWND, found: LPARAM) -> BOOL {
        // SAFETY: `found` is the Vec that open() lends for the length of EnumWindows.
        let found = unsafe { &mut *(found as *mut Vec<Open>) };
        // SAFETY: these only read, and a window that has gone gives zeros.
        let shown = unsafe {
            IsWindowVisible(window) != 0
                && GetWindow(window, GW_OWNER).is_null()
                && GetWindowLongW(window, GWL_EXSTYLE) as u32 & WS_EX_TOOLWINDOW == 0
        };
        let title = title(window);
        if shown && !title.is_empty() && title != "Program Manager" {
            found.push(Open { handle: window as isize, title });
        }
        1
    }

    /// Front to back.
    pub fn open() -> Vec<Open> {
        let mut found: Vec<Open> = Vec::new();
        // SAFETY: the callback is only called during this call, while `found` is alive and not used here.
        unsafe { EnumWindows(Some(collect), &raw mut found as LPARAM) };
        found
    }

    pub fn change(act: WindowAct, handle: isize) {
        let window = handle as HWND;
        // SAFETY: plain messages to a window; one that has gone since is ignored.
        unsafe {
            match act {
                WindowAct::Focus => {
                    if IsIconic(window) != 0 {
                        ShowWindow(window, SW_RESTORE);
                    }
                    SetForegroundWindow(window);
                    if GetForegroundWindow() != window {
                        // Windows keeps a background program from taking the front, except this way.
                        ShowWindow(window, SW_MINIMIZE);
                        ShowWindow(window, SW_RESTORE);
                    }
                }
                WindowAct::Minimize => {
                    ShowWindow(window, SW_MINIMIZE);
                }
                WindowAct::Maximize => {
                    ShowWindow(window, SW_MAXIMIZE);
                }
                WindowAct::Close => {
                    PostMessageW(window, WM_CLOSE, 0, 0);
                }
            }
        }
    }
}

#[cfg(not(windows))]
mod system {
    use super::Open;
    use crate::policy::WindowAct;

    pub fn front() -> (String, String) {
        Default::default()
    }
    pub fn open() -> Vec<Open> {
        vec![]
    }
    pub fn change(_: WindowAct, _: isize) {}
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_window_is_found_by_part_of_its_title_or_asked_about() {
        let open: Vec<Open> = ["Inbox - Chrome", "Docs - Chrome", "Spotify"]
            .iter()
            .enumerate()
            .map(|(i, t)| Open { handle: i as isize, title: t.to_string() })
            .collect();
        assert_eq!(pick("spotify", &open).unwrap().handle, 2);
        assert_eq!(pick("inbox", &open).unwrap().handle, 0);
        assert!(pick("chrome", &open).unwrap_err().contains("Which one"));
        assert!(pick("word", &open).is_err());
    }

    #[test]
    fn terminals_are_known_by_their_kind_not_their_title() {
        assert!(is_terminal("CASCADIA_HOSTING_WINDOW_CLASS") && is_terminal("ConsoleWindowClass"));
        assert!(!is_terminal("Chrome_WidgetWin_1"));
    }
}
