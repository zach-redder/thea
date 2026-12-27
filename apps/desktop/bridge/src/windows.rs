//! The windows on screen: which there are, and moving them about.

use std::sync::Mutex;

use crate::policy::Place;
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

/// What `clear` put away, front to back, for `restore`.
static AWAY: Mutex<Vec<isize>> = Mutex::new(Vec::new());

fn others(seen: &[isize], front: isize) -> Vec<isize> {
    seen.iter().copied().filter(|w| *w != front).collect()
}

/// Windows put away twice in a row still all come back, in the order they were in.
fn remember(away: &mut Vec<isize>, more: Vec<isize>) {
    let before: Vec<isize> = away.drain(..).filter(|w| !more.contains(w)).collect();
    away.extend(more);
    away.extend(before);
}

pub fn clear() -> Result<String, String> {
    let seen: Vec<isize> = system::places().into_iter().map(|(handle, _)| handle).collect();
    let putting_away = others(&seen, system::front_id());
    for handle in &putting_away {
        system::put_away(*handle);
    }
    let count = putting_away.len();
    remember(&mut AWAY.lock().unwrap_or_else(|e| e.into_inner()), putting_away);
    Ok(if count == 0 {
        "Nothing else was open.".into()
    } else {
        format!("Minimized {count}, all but the one in front.")
    })
}

pub fn restore() -> Result<String, String> {
    let away = std::mem::take(&mut *AWAY.lock().unwrap_or_else(|e| e.into_inner()));
    let front = system::front_id();
    let count = away.iter().rev().filter(|handle| system::bring_back(**handle)).count();
    if count > 0 {
        system::to_front(front);
    }
    Ok(if count == 0 { "There was nothing to bring back.".into() } else { format!("Brought {count} back.") })
}

pub fn active() -> Result<String, String> {
    let title = system::front().0;
    Ok(if title.is_empty() { "No window is in front.".into() } else { title })
}

/// The window he's in.
#[derive(Debug, Clone, PartialEq)]
pub struct Front {
    pub program: String,
    pub title: String,
    pub game: bool,
}

/// By where it's installed. Stores also bring things that aren't games.
fn is_game(path: &str) -> bool {
    const GAMES: [&str; 9] = [
        r"\steamapps\common\",
        r"\epic games\",
        r"\riot games\",
        r"\xboxgames\",
        r"\gog games\",
        r"\gog galaxy\games\",
        r"\ea games\",
        r"\ubisoft game launcher\games\",
        r"\rockstar games\",
    ];
    const NOT: [&str; 11] = [
        r"\wallpaper_engine\",
        r"\steamvr\",
        r"\soundpad\",
        r"\blender\",
        r"\aseprite\",
        r"\obs studio\",
        r"\borderless gaming\",
        r"\epic games\launcher\",
        r"\epic games\ue_",
        r"\riot client\",
        r"\rockstar games\launcher\",
    ];
    let path = path.to_lowercase();
    GAMES.iter().any(|g| path.contains(g)) && !NOT.iter().any(|n| path.contains(n))
}

const AWAY_MS: u32 = 5 * 60 * 1000;

/// What he's in now, for her to say something about. None when he's away from the PC, in her own window, or in
/// something that is nobody's business.
pub fn in_front() -> Option<Front> {
    if system::idle_ms() > AWAY_MS {
        return None;
    }
    let own = std::env::current_exe().ok()?.file_name()?.to_string_lossy().into_owned();
    let (path, title) = (system::front_path(), system::front().0);
    let program = path.rsplit('\\').next().unwrap_or_default().to_string();
    tellable(Some(Front { program, title, game: is_game(&path) }), &own)
}

/// The window he's in, if she may look at what's in it: its handle and where it is.
pub fn lookable() -> Option<(isize, crate::act::Area)> {
    let handle = system::front_id();
    let front = in_front()?;
    let area = system::area(handle)?;
    // The three were read one after the other; he may have moved on in between.
    (pictured(&front) && !front.game && system::front_id() == handle).then_some((handle, area))
}

/// Its name may be told, but what's in some windows is more than she needs. Best effort, by the title.
fn pictured(front: &Front) -> bool {
    const KEPT_OUT: [&str; 21] = [
        "bank",
        "credit union",
        "paypal",
        "venmo",
        "cash app",
        "zelle",
        "coinbase",
        "robinhood",
        "fidelity",
        "sign in",
        "signin",
        "log in",
        "login",
        "checkout",
        "payment",
        "turbotax",
        "mychart",
        "patient",
        "social security",
        "authenticator",
        ".env",
    ];
    let all = format!("{} {}", front.program, front.title).to_lowercase();
    !KEPT_OUT.iter().any(|word| all.contains(word))
}

fn tellable(front: Option<Front>, own: &str) -> Option<Front> {
    // Best effort: a browser only gives private windows away by their title.
    const PRIVATE: [&str; 14] = [
        "inprivate",
        "incognito",
        "private browsing",
        "private window",
        "password",
        "passkey",
        "sign in",
        "log in",
        "login",
        "bank",
        "1password",
        "bitwarden",
        "keepass",
        "credential",
    ];
    front.filter(|f| {
        let all = format!("{} {}", f.program, f.title).to_lowercase();
        !f.program.is_empty()
            && !f.title.trim().is_empty()
            && !f.program.eq_ignore_ascii_case(own)
            && !PRIVATE.iter().any(|word| all.contains(word))
    })
}

/// Notices when he has moved on to something else. Asked every couple of seconds; a window counts once it has
/// been there twice in a row, and a counter or a spinner in a title isn't a change.
#[derive(Default)]
pub struct Watch {
    before: Option<String>,
    told: Option<String>,
}

impl Watch {
    /// What to tell her, if anything: the window, or that there's nothing to tell any more.
    pub fn next(&mut self, front: Option<Front>) -> Option<Option<Front>> {
        let key = front.as_ref().map_or(String::new(), |f| {
            f.title.chars().filter(|c| c.is_alphabetic()).collect::<String>() + "|" + &f.program
        });
        let settled = self.before.replace(key.clone()).is_some_and(|b| b == key);
        let known = self.told.as_deref().unwrap_or_default() == key;
        if !settled || known {
            return None;
        }
        self.told = Some(key);
        Some(front)
    }
}

/// What words typed now could do.
pub fn place_in_front() -> Place {
    place(&system::front().1, &system::front_program())
}

/// Which window is in front, to tell it from others.
pub fn front_id() -> isize {
    system::front_id()
}

/// Where the window with this title is, for the brackets around it. It's the title `find` gave.
pub fn area(title: &str) -> Option<crate::act::Area> {
    system::area(pick(title, &system::open()).ok()?.handle)
}

/// Where the mouse is.
pub fn pointer() -> Option<(i32, i32)> {
    system::pointer()
}

/// Turns the mouse wheel where the pointer is, in parts of a notch if need be.
pub fn roll(by: i32) {
    system::roll(by);
}

/// Takes hold of the program's window at a place, for his own hands in front of the camera: which it is and where it
/// is now. One that fills the screen comes loose first.
pub fn grab(x: i32, y: i32) -> Option<(isize, crate::act::Area)> {
    let handle = topmost(&system::places(), (x, y))?;
    let loose = system::loosen(handle)?;
    let at = below(loose, (x, y));
    if at != loose {
        system::carry(handle, at);
    }
    Some((handle, at))
}

const SMALLEST: (i32, i32) = (240, 160);

/// Puts a window he holds somewhere, at a size.
pub fn carry(handle: isize, to: crate::act::Area) {
    system::carry(
        handle,
        crate::act::Area { width: to.width.max(SMALLEST.0), height: to.height.max(SMALLEST.1), ..to },
    );
}

/// Where a window he lets go of at the edge of a screen goes.
#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum Side {
    Full,
    Left,
    Right,
    TopLeft,
    TopRight,
    BottomLeft,
    BottomRight,
}

/// Lays a window against that side of the screen this place is on, beside the taskbar.
pub fn snap(handle: isize, at: (i32, i32), side: Side) {
    let Some(desk) = system::desk_at(at) else { return };
    let to = part(desk, side);
    let (Some(whole), Some(seen)) = (system::loosen(handle), system::area(handle)) else { return };
    system::carry(handle, with_border(to, whole, seen));
    if side == Side::Full {
        system::change(WindowAct::Maximize, handle); // on the screen it has just been put on
    }
}

fn part(desk: crate::act::Area, side: Side) -> crate::act::Area {
    use Side::{BottomLeft, BottomRight, Full, Left, Right, TopLeft, TopRight};
    let (half, low) = (desk.width / 2, desk.height / 2);
    let (left, width) = match side {
        Full => (desk.left, desk.width),
        Left | TopLeft | BottomLeft => (desk.left, half),
        Right | TopRight | BottomRight => (desk.left + half, desk.width - half),
    };
    let (top, height) = match side {
        Full | Left | Right => (desk.top, desk.height),
        TopLeft | TopRight => (desk.top, low),
        BottomLeft | BottomRight => (desk.top + low, desk.height - low),
    };
    crate::act::Area { left, top, width, height }
}

/// Windows counts an invisible border to a window: without it there'd be a gap at the edges.
fn with_border(to: crate::act::Area, whole: crate::act::Area, seen: crate::act::Area) -> crate::act::Area {
    crate::act::Area {
        left: to.left - (seen.left - whole.left),
        top: to.top - (seen.top - whole.top),
        width: to.width + whole.width - seen.width,
        height: to.height + whole.height - seen.height,
    }
}

fn contains(a: &crate::act::Area, (x, y): (i32, i32)) -> bool {
    x >= a.left && y >= a.top && x < a.left + a.width && y < a.top + a.height
}

fn topmost(front_to_back: &[(isize, crate::act::Area)], at: (i32, i32)) -> Option<isize> {
    front_to_back.iter().find(|(_, area)| contains(area, at)).map(|(handle, _)| *handle)
}

/// Where it goes so the hand still has it: a window that comes loose from the edges gets smaller.
fn below(a: crate::act::Area, at: (i32, i32)) -> crate::act::Area {
    if contains(&a, at) {
        return a;
    }
    crate::act::Area { left: at.0 - a.width / 2, top: at.1 - (a.height / 2).min(40), ..a }
}

/// Whether what's in front fills its whole screen: a game, a film, a presentation. A maximized window doesn't, and
/// neither does `own`, which lies over all the screens itself.
pub fn fills_the_screen(own: isize) -> bool {
    system::front_id() != own && !part_of_windows(&system::front().1) && system::fills_the_screen()
}

/// The desktop, the taskbar, the Start menu, search and Alt+Tab: as large as the screen, but nothing is going on there.
fn part_of_windows(class: &str) -> bool {
    const PARTS: [&str; 8] = [
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "XamlExplorerHostIslandWindow",
        "MultitaskingViewFrame",
        "ForegroundStaging",
        "Windows.UI.Core.CoreWindow",
    ];
    PARTS.contains(&class)
}

/// Shows or hides a window of the app without bringing it to the front: whoever has the keyboard keeps it.
pub fn reveal(handle: isize, shown: bool) {
    system::reveal(handle, shown);
}

/// Makes a window of the app float over everything without being in the way: not in Alt+Tab, never in front by
/// itself. `through`: the mouse goes to what's under it. `keys`: it may have the keyboard.
pub fn float(handle: isize, through: bool, keys: bool) {
    system::float(handle, through, keys);
}

/// Gives one of the app's own windows the keyboard. False if Windows wouldn't.
pub fn take_keys(handle: isize) -> bool {
    system::take_keys(handle)
}

/// Back on top of the other windows that stay on top, without the keyboard.
pub fn raise(handle: isize) {
    system::raise(handle);
}

/// Whether her own window is in front, where a press could answer a question that is meant for Zach.
pub fn hers_in_front() -> bool {
    is_hers(system::front_program(), &system::front().0)
}

/// Whether a click there would land in her own window, in front or not.
pub fn hers_at(x: i32, y: i32) -> bool {
    let (program, title) = system::at(x, y);
    is_hers(program, &title)
}

fn is_hers(program: String, title: &str) -> bool {
    let own = std::env::current_exe().ok().and_then(|p| Some(p.file_name()?.to_string_lossy().into_owned()));
    hers(&program, title, own.as_deref().unwrap_or("thea-desktop.exe"))
}

/// The app, or a browser showing the same pages: every one of them is titled THEA. A program that
/// isn't known counts as a browser.
fn hers(program: &str, title: &str, own: &str) -> bool {
    // The project's folder is called thea too.
    const NO_BROWSER: &str = "code cursor windsurf devenv idea64 pycharm64 webstorm64 rider64 studio64 sublime_text \
        zed explorer notepad windowsterminal conhost powershell pwsh cmd obsidian notion spotify githubdesktop";
    let (program, title) = (program.to_lowercase(), title.trim().to_lowercase());
    let name = program.strip_suffix(".exe").unwrap_or(&program);
    if program == own.to_lowercase() || ["thea", "thea-desktop"].contains(&name) {
        return true;
    }
    let rest = title.strip_prefix("thea");
    !NO_BROWSER.split_whitespace().any(|n| n == name)
        && rest.is_some_and(|r| {
            r.is_empty() || [" - ", " \u{2013} ", " \u{2014} ", " and "].iter().any(|s| r.starts_with(s))
        })
}

fn place(class: &str, program: &str) -> Place {
    const CONSOLES: &[&str] = &[
        "ConsoleWindowClass",
        "CASCADIA_HOSTING_WINDOW_CLASS",
        "mintty",
        "PseudoConsoleWindow",
        "VirtualConsoleClass",
    ];
    const TERMINALS: &str = "windowsterminal conhost openconsole cmd powershell pwsh powershell_ise wsl bash mintty \
        alacritty wezterm-gui kitty hyper tabby conemu conemu64 warp putty mobaxterm regedit code cursor \
        windsurf devenv idea64 pycharm64 webstorm64 rider64 studio64 sublime_text zed";
    const SENDS: &str = "discord discordptb discordcanary slack ms-teams teams outlook olk thunderbird whatsapp \
        whatsapp.root telegram signal messenger";
    const PLAIN: &str = "chrome msedge firefox brave opera opera_gx vivaldi arc zen comet spotify notepad \
        winword excel powerpnt onenote acrobat acrord32 sumatrapdf obsidian notion calculatorapp calculator photos \
        mspaint vlc steam steamwebhelper epicgameslauncher obs64 figma blender photoshop illustrator zoom claude chatgpt \
        libreoffice soffice soffice.bin";
    let name = program.to_lowercase();
    let name = name.strip_suffix(".exe").unwrap_or(&name);
    let known = |list: &str| list.split_whitespace().any(|n| n == name);
    if CONSOLES.contains(&class) || known(TERMINALS) || name.starts_with("code - ") {
        Place::Terminal
    } else if class == "#32770" {
        Place::Starts // the Run box or a file window, whichever program it belongs to
    } else if known(SENDS) {
        Place::Sends
    } else if known(PLAIN) {
        Place::Plain
    } else {
        Place::Starts // an elevated program doesn't even say what it is
    }
}

#[cfg(windows)]
pub use job::Job;

#[cfg(windows)]
mod job {
    use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};

    use windows_sys::Win32::System::JobObjects::{AssignProcessToJobObject, CreateJobObjectW, TerminateJobObject};

    /// A process and everything that comes from it, however far down and whoever has already gone.
    pub struct Job(OwnedHandle);

    impl Job {
        pub fn holding(child: &tokio::process::Child) -> Option<Self> {
            let process = child.raw_handle()?;
            // SAFETY: both may be null (no name, usual rights); null back means it failed.
            let job = unsafe { CreateJobObjectW(std::ptr::null(), std::ptr::null()) };
            if job.is_null() {
                return None;
            }
            // SAFETY: a new handle nobody else owns.
            let job = Self(unsafe { OwnedHandle::from_raw_handle(job) });
            // SAFETY: both handles are open for the length of the call.
            let held = unsafe { AssignProcessToJobObject(job.0.as_raw_handle(), process) } != 0;
            held.then_some(job)
        }

        /// Ends them all. Closing it without this leaves them running.
        pub fn end(&self) -> bool {
            // SAFETY: the handle is ours and open.
            unsafe { TerminateJobObject(self.0.as_raw_handle(), 1) != 0 }
        }
    }
}

#[cfg(windows)]
mod system {
    use windows_sys::core::BOOL;
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE, HWND, LPARAM, POINT, RECT};
    use windows_sys::Win32::Graphics::Dwm::{DwmGetWindowAttribute, DWMWA_CLOAKED, DWMWA_EXTENDED_FRAME_BOUNDS};
    use windows_sys::Win32::Graphics::Gdi::{
        GetMonitorInfoW, MonitorFromPoint, MonitorFromWindow, MONITORINFO, MONITOR_DEFAULTTONEAREST,
    };
    use windows_sys::Win32::System::SystemInformation::GetTickCount;
    use windows_sys::Win32::System::Threading::{
        OpenProcess, QueryFullProcessImageNameW, PROCESS_QUERY_LIMITED_INFORMATION,
    };
    use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
        GetLastInputInfo, SendInput, INPUT, INPUT_0, INPUT_MOUSE, LASTINPUTINFO, MOUSEEVENTF_WHEEL, MOUSEINPUT,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        EnumWindows, GetAncestor, GetClassNameW, GetCursorPos, GetForegroundWindow, GetWindow, GetWindowLongW,
        GetWindowRect, GetWindowTextW, GetWindowThreadProcessId, IsIconic, IsWindowVisible, IsZoomed, PostMessageW,
        SetForegroundWindow, SetPropW, SetWindowLongW, SetWindowPos, ShowWindow, WindowFromPoint, GA_ROOT, GWL_EXSTYLE,
        GW_OWNER, HWND_TOPMOST, SWP_ASYNCWINDOWPOS, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE, SWP_NOZORDER, SW_HIDE,
        SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE, SW_SHOWMINNOACTIVE, SW_SHOWNOACTIVATE, WM_CLOSE, WS_EX_APPWINDOW,
        WS_EX_LAYERED, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST, WS_EX_TRANSPARENT,
    };

    use super::Open;
    use crate::act::Area;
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

    pub fn pointer() -> Option<(i32, i32)> {
        let mut at = POINT { x: 0, y: 0 };
        // SAFETY: the struct outlives the call.
        (unsafe { GetCursorPos(&mut at) } != 0).then_some((at.x, at.y))
    }

    pub fn roll(by: i32) {
        let turn =
            MOUSEINPUT { dx: 0, dy: 0, mouseData: by as u32, dwFlags: MOUSEEVENTF_WHEEL, time: 0, dwExtraInfo: 0 };
        let input = INPUT { r#type: INPUT_MOUSE, Anonymous: INPUT_0 { mi: turn } };
        // SAFETY: one input, with its real size.
        unsafe {
            SendInput(1, &input, size_of::<INPUT>() as i32);
        }
    }

    pub fn area(handle: isize) -> Option<Area> {
        let mut r = RECT { left: 0, top: 0, right: 0, bottom: 0 };
        // Without the invisible border Windows counts to a window.
        // SAFETY: the struct outlives the call and its size is passed; a dead window gives an error.
        let failed = unsafe {
            let size = size_of::<RECT>() as u32;
            DwmGetWindowAttribute(handle as HWND, DWMWA_EXTENDED_FRAME_BOUNDS as u32, (&raw mut r).cast(), size)
        } != 0;
        // SAFETY: only reads.
        let gone = failed || unsafe { IsIconic(handle as HWND) } != 0;
        (!gone).then_some(Area { left: r.left, top: r.top, width: r.right - r.left, height: r.bottom - r.top })
    }

    pub fn fills_the_screen() -> bool {
        let mut info = MONITORINFO { cbSize: size_of::<MONITORINFO>() as u32, ..unsafe { std::mem::zeroed() } };
        let mut r = RECT { left: 0, top: 0, right: 0, bottom: 0 };
        // SAFETY: both structs outlive the calls; null (no window in front) makes them fail.
        let known = unsafe {
            let window = GetForegroundWindow();
            GetWindowRect(window, &mut r) != 0
                && GetMonitorInfoW(MonitorFromWindow(window, MONITOR_DEFAULTTONEAREST), &mut info) != 0
        };
        let m = info.rcMonitor;
        known && r.left <= m.left && r.top <= m.top && r.right >= m.right && r.bottom >= m.bottom
    }

    pub fn float(handle: isize, through: bool, keys: bool) {
        let window = handle as HWND;
        let mut style = WS_EX_TOOLWINDOW | WS_EX_TOPMOST;
        if through {
            style |= WS_EX_TRANSPARENT | WS_EX_LAYERED;
        }
        if !keys {
            style |= WS_EX_NOACTIVATE;
        }
        // SAFETY: plain changes to a window of this app; one that has gone is ignored.
        unsafe {
            let kept = GetWindowLongW(window, GWL_EXSTYLE) as u32
                & !(WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_APPWINDOW);
            SetWindowLongW(window, GWL_EXSTYLE, (kept | style) as i32);
            // It covers the screens but isn't a full-screen program: without this the taskbar could step aside.
            let name: Vec<u16> = "NonRudeHWND\0".encode_utf16().collect();
            SetPropW(window, name.as_ptr(), 1 as HANDLE);
        }
    }

    pub fn reveal(handle: isize, shown: bool) {
        // SAFETY: as above.
        unsafe {
            ShowWindow(handle as HWND, if shown { SW_SHOWNOACTIVATE } else { SW_HIDE });
        }
    }

    fn whole(window: HWND) -> Option<Area> {
        let mut r = RECT { left: 0, top: 0, right: 0, bottom: 0 };
        // SAFETY: the struct outlives the call; a dead window gives 0.
        (unsafe { GetWindowRect(window, &mut r) } != 0).then_some(Area {
            left: r.left,
            top: r.top,
            width: r.right - r.left,
            height: r.bottom - r.top,
        })
    }

    /// The windows that can really be seen, front to back.
    pub fn places() -> Vec<(isize, Area)> {
        let seen = |handle: isize| {
            let mut cloaked = 0u32;
            // SAFETY: the number outlives the call and its size is passed.
            unsafe {
                let size = size_of::<u32>() as u32;
                DwmGetWindowAttribute(handle as HWND, DWMWA_CLOAKED as u32, (&raw mut cloaked).cast(), size);
            }
            cloaked == 0 // Windows keeps some that were closed, or are on another desktop
        };
        open().into_iter().filter(|w| seen(w.handle)).filter_map(|w| Some((w.handle, area(w.handle)?))).collect()
    }

    /// The part of the screen at this place that the taskbar leaves free.
    pub fn desk_at((x, y): (i32, i32)) -> Option<Area> {
        let mut info = MONITORINFO { cbSize: size_of::<MONITORINFO>() as u32, ..unsafe { std::mem::zeroed() } };
        // SAFETY: the struct outlives the call and says its own size.
        let known = unsafe { GetMonitorInfoW(MonitorFromPoint(POINT { x, y }, MONITOR_DEFAULTTONEAREST), &mut info) };
        let r = info.rcWork;
        (known != 0).then_some(Area { left: r.left, top: r.top, width: r.right - r.left, height: r.bottom - r.top })
    }

    pub fn loosen(handle: isize) -> Option<Area> {
        let window = handle as HWND;
        // SAFETY: a plain change to a window; one that has gone is ignored.
        unsafe {
            if IsZoomed(window) != 0 {
                ShowWindow(window, SW_SHOWNOACTIVATE);
            }
        }
        whole(window)
    }

    pub fn carry(handle: isize, to: Area) {
        let how = SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS; // without waiting for a program that hangs
                                                                      // SAFETY: as above.
        unsafe {
            SetWindowPos(handle as HWND, std::ptr::null_mut(), to.left, to.top, to.width, to.height, how);
        }
    }

    pub fn put_away(handle: isize) {
        // SAFETY: a plain change to a window; one that has gone is ignored.
        unsafe {
            ShowWindow(handle as HWND, SW_SHOWMINNOACTIVE);
        }
    }

    /// Only one that's still in the taskbar: he may have opened or closed it himself.
    pub fn bring_back(handle: isize) -> bool {
        // SAFETY: as above.
        unsafe {
            let there = IsIconic(handle as HWND) != 0;
            if there {
                ShowWindow(handle as HWND, SW_RESTORE);
            }
            there
        }
    }

    pub fn to_front(handle: isize) {
        // SAFETY: as above.
        unsafe {
            SetForegroundWindow(handle as HWND);
        }
    }

    pub fn take_keys(handle: isize) -> bool {
        // SAFETY: as above; the struct outlives the call and its size is passed.
        unsafe {
            if front_id() != handle && SetForegroundWindow(handle as HWND) == 0 {
                // Only the program that had the last input may come forward. The click went to the web view, which is
                // another process, so this one gives itself some: a mouse move by nothing.
                let nothing = INPUT { r#type: INPUT_MOUSE, Anonymous: INPUT_0 { mi: MOUSEINPUT::default() } };
                SendInput(1, &nothing, size_of::<INPUT>() as i32);
                SetForegroundWindow(handle as HWND);
            }
        }
        front_id() == handle
    }

    pub fn raise(handle: isize) {
        // SAFETY: as above.
        unsafe {
            SetWindowPos(handle as HWND, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
        }
    }

    pub fn front_id() -> isize {
        // SAFETY: takes nothing and may return null, which is only compared.
        unsafe { GetForegroundWindow() as isize }
    }

    /// How long the mouse and keyboard have been still.
    pub fn idle_ms() -> u32 {
        let mut last = LASTINPUTINFO { cbSize: size_of::<LASTINPUTINFO>() as u32, dwTime: 0 };
        // SAFETY: the struct outlives the call and says its own size.
        unsafe {
            if GetLastInputInfo(&mut last) == 0 {
                return 0;
            }
            GetTickCount().wrapping_sub(last.dwTime)
        }
    }

    /// The file name of the program in front, or nothing if Windows won't say.
    pub fn front_program() -> String {
        // SAFETY: takes nothing and may return null, which program_of allows.
        program_of(unsafe { GetForegroundWindow() })
    }

    /// The whole path of the program in front.
    pub fn front_path() -> String {
        // SAFETY: takes nothing and may return null, which path_of allows.
        path_of(unsafe { GetForegroundWindow() })
    }

    /// (program, title) of the whole window at a place on the screen.
    pub fn at(x: i32, y: i32) -> (String, String) {
        // SAFETY: these only read, and null is allowed. The page inside a window is another program's: the root isn't.
        let window = unsafe { GetAncestor(WindowFromPoint(POINT { x, y }), GA_ROOT) };
        (program_of(window), title(window))
    }

    fn program_of(window: HWND) -> String {
        path_of(window).rsplit('\\').next().unwrap_or_default().to_string()
    }

    fn path_of(window: HWND) -> String {
        let mut path = [0u16; 1024];
        let mut length = path.len() as u32;
        // SAFETY: the handle is checked and closed, and the buffer's real length is passed.
        let found = unsafe {
            let mut id = 0;
            GetWindowThreadProcessId(window, &mut id);
            let process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, id);
            if process.is_null() {
                return String::new();
            }
            let found = QueryFullProcessImageNameW(process, 0, path.as_mut_ptr(), &mut length);
            CloseHandle(process);
            found
        };
        if found == 0 {
            return String::new();
        }
        String::from_utf16_lossy(&path[..length as usize])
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
    use crate::act::Area;
    use crate::policy::WindowAct;

    pub fn pointer() -> Option<(i32, i32)> {
        None
    }
    pub fn roll(_: i32) {}
    pub fn area(_: isize) -> Option<Area> {
        None
    }
    pub fn fills_the_screen() -> bool {
        false
    }
    pub fn float(_: isize, _: bool, _: bool) {}
    pub fn take_keys(_: isize) -> bool {
        false
    }
    pub fn raise(_: isize) {}
    pub fn put_away(_: isize) {}
    pub fn bring_back(_: isize) -> bool {
        false
    }
    pub fn to_front(_: isize) {}
    pub fn places() -> Vec<(isize, Area)> {
        vec![]
    }
    pub fn desk_at(_: (i32, i32)) -> Option<Area> {
        None
    }
    pub fn loosen(_: isize) -> Option<Area> {
        None
    }
    pub fn carry(_: isize, _: Area) {}
    pub fn reveal(_: isize, _: bool) {}
    pub fn front() -> (String, String) {
        Default::default()
    }
    pub fn front_program() -> String {
        String::new()
    }
    pub fn front_path() -> String {
        String::new()
    }
    pub fn front_id() -> isize {
        0
    }
    pub fn at(_: i32, _: i32) -> (String, String) {
        Default::default()
    }
    pub fn idle_ms() -> u32 {
        0
    }
    pub fn open() -> Vec<Open> {
        vec![]
    }
    pub fn change(_: WindowAct, _: isize) {}
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The chat couldn't be typed in: shown without the keyboard, the window never got it afterwards either.
    #[cfg(windows)]
    #[test]
    #[ignore = "takes the keyboard for a moment"]
    fn a_window_shown_without_the_keyboard_can_still_get_it() {
        use windows_sys::Win32::UI::WindowsAndMessaging::{CreateWindowExW, DestroyWindow, WS_EX_NOACTIVATE, WS_POPUP};
        let class: Vec<u16> = "STATIC\0".encode_utf16().collect();
        let none = std::ptr::null_mut();
        // SAFETY: a plain window of this thread, gone at the end.
        let window = unsafe {
            let (class, title) = (class.as_ptr(), std::ptr::null());
            CreateWindowExW(WS_EX_NOACTIVATE, class, title, WS_POPUP, 0, 0, 2, 2, none, none, none, std::ptr::null())
        };
        let before = front_id();
        reveal(window as isize, true);
        float(window as isize, true, false);
        assert_ne!(front_id(), window as isize, "it takes nothing by itself");
        float(window as isize, false, true);
        let got = take_keys(window as isize);
        // SAFETY: made above.
        unsafe { DestroyWindow(window) };
        take_keys(before);
        assert!(got);
    }

    /// On a real window: `THEA_TEST_WINDOW=<title> cargo test -- --ignored snaps_a_real`.
    #[cfg(windows)]
    #[test]
    #[ignore = "moves a window on the screen"]
    fn snaps_a_real_window() {
        let title = std::env::var("THEA_TEST_WINDOW").expect("a window's title");
        let handle = system::open().into_iter().find(|w| w.title == title).expect("it's open").handle;
        let desk = system::desk_at((10, 10)).unwrap();
        for side in [Side::Full, Side::Left, Side::BottomRight] {
            snap(handle, (10, 10), side);
            std::thread::sleep(std::time::Duration::from_millis(500));
            assert_eq!(system::area(handle), Some(part(desk, side)), "{side:?}");
        }
    }

    #[test]
    fn a_window_let_go_at_an_edge_takes_its_part_of_the_screen() {
        use crate::act::Area;
        let desk = Area { left: 2560, top: 174, width: 1920, height: 1032 };
        assert_eq!(part(desk, Side::Full), desk);
        assert_eq!(part(desk, Side::Right), Area { left: 3520, top: 174, width: 960, height: 1032 });
        assert_eq!(part(desk, Side::BottomLeft), Area { left: 2560, top: 690, width: 960, height: 516 });
        // 7 pixels left, right and below that can't be seen.
        let whole = Area { left: 0, top: 0, width: 814, height: 607 };
        let seen = Area { left: 7, top: 0, width: 800, height: 600 };
        let to = with_border(part(desk, Side::Left), whole, seen);
        assert_eq!(to, Area { left: 2553, top: 174, width: 974, height: 1039 });
    }

    #[test]
    fn the_start_menu_and_the_desktop_are_not_a_full_screen_program() {
        assert!(part_of_windows("Windows.UI.Core.CoreWindow") && part_of_windows("Progman"));
        assert!(!part_of_windows("UnityWndClass") && !part_of_windows("Tauri Window"));
    }

    #[test]
    fn clearing_leaves_the_window_in_front_and_twice_loses_none() {
        assert_eq!(others(&[1, 2, 3], 2), vec![1, 3]);
        let mut away = vec![];
        remember(&mut away, vec![1, 3]);
        remember(&mut away, vec![]);
        remember(&mut away, vec![4, 1]);
        assert_eq!(away, vec![4, 1, 3]);
    }

    #[test]
    fn a_hand_takes_the_window_it_can_see_and_keeps_it() {
        let area = |left, top, width, height| crate::act::Area { left, top, width, height };
        let open = [(1, area(0, 0, 100, 100)), (2, area(50, 50, 500, 500))];
        assert_eq!(topmost(&open, (60, 60)), Some(1));
        assert_eq!(topmost(&open, (300, 300)), Some(2));
        assert_eq!(topmost(&open, (900, 900)), None);
        assert_eq!(below(open[1].1, (60, 60)), open[1].1);
        // Maximized before: it's somewhere else once it's loose.
        assert_eq!(below(area(0, 0, 400, 300), (1000, 700)), area(800, 660, 400, 300));
    }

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

    fn front(program: &str, title: &str) -> Option<Front> {
        Some(Front { program: program.into(), title: title.into(), game: false })
    }

    #[test]
    fn a_game_is_known_by_where_it_is_installed() {
        for (path, game) in [
            (r"D:\SteamLibrary\steamapps\common\Hades II\Ship\Hades2.exe", true),
            (r"C:\Program Files\Epic Games\Fortnite\FortniteClient.exe", true),
            (r"C:\Riot Games\VALORANT\live\VALORANT.exe", true),
            (r"C:\XboxGames\Forza\Content\forza.exe", true),
            (r"C:\Program Files (x86)\Steam\steam.exe", false),
            (r"C:\Program Files (x86)\Steam\steamapps\common\wallpaper_engine\wallpaper64.exe", false),
            (r"C:\Program Files\Epic Games\UE_5.6\Engine\UnrealEditor.exe", false),
            (r"C:\Program Files (x86)\Epic Games\Launcher\EpicGamesLauncher.exe", false),
            (r"C:\Riot Games\Riot Client\RiotClientServices.exe", false),
            (r"C:\Windows\notepad.exe", false),
            ("", false),
        ] {
            assert_eq!(is_game(path), game, "{path}");
        }
    }

    #[test]
    fn some_windows_are_nobodys_business() {
        for (program, title) in [
            ("msedge.exe", "New tab - [InPrivate] - Microsoft Edge"),
            ("chrome.exe", "Something - Google Chrome (Incognito)"),
            ("firefox.exe", "Page — Mozilla Firefox Private Browsing"),
            ("Bitwarden.exe", "Bitwarden"),
            ("chrome.exe", "Sign in - Some Bank"),
            ("chrome.exe", "Reset your password"),
            ("excel.exe", ""),
            ("", "No name"),
        ] {
            assert!(tellable(front(program, title), "thea.exe").is_none(), "{program} {title}");
        }
        assert!(tellable(front("THEA.exe", "THEA"), "thea.exe").is_none());
        assert!(tellable(front("excel.exe", "Budget"), "thea.exe").is_some());
    }

    #[test]
    fn she_doesnt_look_into_what_is_nobodys_business() {
        for title in ["First National Bank - Accounts", "Sign in - GitHub", "PayPal: Summary", "MyChart", ".env - Code"]
        {
            assert!(!pictured(&front("chrome.exe", title).unwrap()), "{title}");
        }
        for title in ["main.py - thea", "Inbox - Gmail", "Flight to Denver - Google Search"] {
            assert!(pictured(&front("chrome.exe", title).unwrap()), "{title}");
        }
    }

    #[test]
    fn a_window_is_told_once_he_stays_in_it_and_again_only_when_it_changes() {
        let mut watch = Watch::default();
        assert_eq!(watch.next(front("a.exe", "One")), None);
        assert_eq!(watch.next(front("a.exe", "One")), Some(front("a.exe", "One")));
        assert_eq!(watch.next(front("a.exe", "(3) One")), None, "a counter isn't a change");
        assert_eq!(watch.next(front("b.exe", "Two")), None);
        assert_eq!(watch.next(front("a.exe", "One")), None, "back before it counted");
        assert_eq!(watch.next(front("a.exe", "One")), None);
        assert_eq!(watch.next(None), None);
        assert_eq!(watch.next(None), Some(None), "gone is told too");
        assert_eq!(watch.next(None), None);
    }

    #[test]
    fn what_typed_words_can_do_is_known_by_the_window_not_its_title() {
        for (class, program, expected) in [
            ("CASCADIA_HOSTING_WINDOW_CLASS", "WindowsTerminal.exe", Place::Terminal),
            ("ConsoleWindowClass", "chrome.exe", Place::Terminal),
            ("#32770", "explorer.exe", Place::Starts), // the Run box
            ("CabinetWClass", "Explorer.EXE", Place::Starts),
            ("Windows.UI.Core.CoreWindow", "SearchHost.exe", Place::Starts),
            ("Chrome_WidgetWin_1", "Code.exe", Place::Terminal), // it has a terminal inside
            ("Anything", "", Place::Starts),                     // it won't say what it is
            ("#32770", "notepad.exe", Place::Starts),            // a file window can open what is typed in it
            ("Chrome_WidgetWin_1", "Discord.exe", Place::Sends),
            ("Chrome_WidgetWin_1", "Chrome.exe", Place::Plain),
            ("UnityWndClass", "SomeGame.exe", Place::Starts), // not known
        ] {
            assert_eq!(place(class, program), expected, "{class} {program}");
        }
    }

    #[test]
    fn her_own_window_is_known_in_the_app_and_in_a_browser() {
        for (program, title) in [
            ("thea-desktop.exe", "THEA"),
            ("THEA.exe", "THEA is asking"),
            ("bridge-test.exe", ""), // whatever this program is called
            ("chrome.exe", "THEA - Google Chrome"),
            ("msedge.exe", "THEA and 3 more pages - Personal - Microsoft Edge"),
            ("firefox.exe", "THEA \u{2014} Mozilla Firefox"),
            ("chrome.exe", "THEA"),                       // installed from the browser
            ("librewolf.exe", "THEA \u{2014} LibreWolf"), // a browser nobody listed
            ("", "THEA - Google Chrome"),                 // an elevated one doesn't say what it is
        ] {
            assert!(hers(program, title, "bridge-test.exe"), "{program} {title}");
        }
        for (program, title) in [
            ("Code.exe", "thea - Visual Studio Code"), // the project is called that too
            ("explorer.exe", "thea - File Explorer"),
            ("chrome.exe", "Theatre tickets - Google Chrome"),
            ("chrome.exe", "Inbox - Google Chrome"),
            ("", ""),
        ] {
            assert!(!hers(program, title, "bridge-test.exe"), "{program} {title}");
        }
    }
}
