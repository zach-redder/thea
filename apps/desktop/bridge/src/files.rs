//! Looking after files, once the policy has allowed it. Nothing here deletes for good: what's replaced or
//! thrown away goes to the Recycle Bin.

use std::collections::VecDeque;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime};

use crate::act::shorten;
use crate::policy::FileJob;

const MAX_LISTED: usize = 200;
const MAX_FOUND: usize = 50;
const MAX_COPIED: usize = 5000;
const MAX_READ_BYTES: u64 = 5_000_000;
const SEARCH_TIME: Duration = Duration::from_secs(10);
/// Full of files nobody means when they look for something of theirs.
const NOT_SEARCHED: [&str; 7] =
    ["appdata", "node_modules", ".git", ".venv", "target", "$recycle.bin", "system volume information"];

fn failed(what: &str) -> impl Fn(std::io::Error) -> String + '_ {
    move |err| format!("Couldn't {what} ({err}).")
}

pub fn run(job: &FileJob) -> Result<String, String> {
    match job {
        FileJob::List(folder) => list(folder),
        FileJob::Search { folder, name } => search(folder, name),
        FileJob::Read { path, from_line } => read(path, *from_line),
        FileJob::Write { path, text } => write(path, text),
        FileJob::Append { path, text } => append(path, text),
        FileJob::Move { from, to } => {
            free(to)?;
            fs::rename(from, to).map_err(failed("move it"))?;
            Ok(format!("Moved to {}.", to.display()))
        }
        FileJob::Copy { from, to } => {
            free(to)?;
            if to.starts_with(from) {
                return Err("A folder can't be copied into itself.".into());
            }
            copy(from, to, &mut 0)?;
            Ok(format!("Copied to {}.", to.display()))
        }
        FileJob::NewFolder(path) => {
            free(path)?;
            fs::create_dir(path).map_err(failed("make the folder"))?;
            Ok(format!("Made {}.", path.display()))
        }
        FileJob::Trash(path) => {
            trash(path)?;
            Ok("It's in the Recycle Bin.".into())
        }
    }
}

fn free(path: &Path) -> Result<(), String> {
    match path.symlink_metadata() {
        Ok(_) => Err(format!("There's already something at {}.", path.display())),
        Err(_) => Ok(()),
    }
}

fn ago(when: Option<SystemTime>) -> String {
    let Some(past) = when.and_then(|w| w.elapsed().ok()) else { return "just now".into() };
    match past.as_secs() {
        0..60 => "just now".into(),
        s @ 60..3600 => format!("{} min ago", s / 60),
        s @ 3600..86400 => format!("{} h ago", s / 3600),
        s => format!("{} days ago", s / 86400),
    }
}

fn size(bytes: u64) -> String {
    match bytes {
        0..1000 => format!("{bytes} B"),
        1000..1_000_000 => format!("{} KB", bytes / 1000),
        1_000_000..1_000_000_000 => format!("{:.1} MB", bytes as f64 / 1e6),
        _ => format!("{:.1} GB", bytes as f64 / 1e9),
    }
}

/// Newest first: that's nearly always the one that's meant.
fn list(folder: &Path) -> Result<String, String> {
    let mut found: Vec<(Option<SystemTime>, String)> = fs::read_dir(folder)
        .map_err(failed("look in there"))?
        .flatten()
        .filter_map(|entry| {
            let about = entry.metadata().ok()?;
            let (name, when) = (entry.file_name().to_string_lossy().into_owned(), about.modified().ok());
            let what = if about.is_dir() { format!("{name}\\") } else { format!("{name}, {}", size(about.len())) };
            Some((when, format!("{what}, {}", ago(when))))
        })
        .collect();
    found.sort_by_key(|(when, _)| std::cmp::Reverse(*when));
    let more = found.len().saturating_sub(MAX_LISTED);
    let mut lines: Vec<String> = found.into_iter().take(MAX_LISTED).map(|(_, line)| line).collect();
    if more > 0 {
        lines.push(format!("and {more} more"));
    }
    Ok(if lines.is_empty() { "It's empty.".into() } else { shorten(&lines.join("\n")) })
}

fn search(folder: &Path, name: &str) -> Result<String, String> {
    let wanted: Vec<String> = name.to_lowercase().split_whitespace().map(str::to_owned).collect();
    let (began, mut left, mut found, mut ended) = (Instant::now(), VecDeque::from([folder.to_path_buf()]), vec![], "");
    'folders: while let Some(next) = left.pop_front() {
        for entry in fs::read_dir(&next).into_iter().flatten().flatten() {
            if began.elapsed() > SEARCH_TIME || found.len() >= MAX_FOUND {
                ended = "\nThere may be more; I stopped looking.";
                break 'folders;
            }
            let Ok(kind) = entry.file_type() else { continue };
            let known_as = entry.file_name().to_string_lossy().to_lowercase();
            if wanted.iter().all(|w| known_as.contains(w)) {
                found.push(entry.path().display().to_string());
            }
            if kind.is_dir() && !NOT_SEARCHED.contains(&known_as.as_str()) {
                left.push_back(entry.path());
            }
        }
    }
    if found.is_empty() {
        return Ok(format!("Nothing by that name in {}.{ended}", folder.display()));
    }
    Ok(found.join("\n") + ended)
}

fn read(path: &Path, from_line: usize) -> Result<String, String> {
    if path.metadata().map_err(failed("read it"))?.len() > MAX_READ_BYTES {
        return Err("That's too big to read.".into());
    }
    let bytes = fs::read(path).map_err(failed("read it"))?;
    if bytes.contains(&0) {
        return Err("That isn't a text file. Open it and look at the screen instead.".into());
    }
    let text = String::from_utf8_lossy(&bytes);
    let rest = text.lines().skip(from_line.saturating_sub(1)).collect::<Vec<_>>().join("\n");
    Ok(if rest.trim().is_empty() { "There's nothing in it.".into() } else { shorten(&rest) })
}

/// The new version is complete before the old one goes, and the old one can be fetched back.
fn write(path: &Path, text: &str) -> Result<String, String> {
    let replaces = path.exists();
    if path.is_dir() {
        return Err("That's a folder.".into());
    }
    let mut unfinished = path.as_os_str().to_owned();
    unfinished.push(".thea-new");
    let unfinished = PathBuf::from(unfinished);
    free(&unfinished)?;
    fs::write(&unfinished, text).map_err(failed("write it"))?;
    let placed = if replaces { trash(path) } else { Ok(()) }
        .and_then(|()| fs::rename(&unfinished, path).map_err(failed("write it")));
    if placed.is_err() {
        let _ = fs::remove_file(&unfinished);
    }
    placed?;
    Ok(if replaces { "Written. The version before is in the Recycle Bin." } else { "Written." }.into())
}

fn append(path: &Path, text: &str) -> Result<String, String> {
    use std::io::Write;
    let starts_a_line = fs::read(path).map_err(failed("read it"))?.last().is_none_or(|b| *b == b'\n');
    let mut file = fs::OpenOptions::new().append(true).open(path).map_err(failed("write to it"))?;
    let gap = if starts_a_line { "" } else { "\n" };
    file.write_all(format!("{gap}{text}\n").as_bytes()).map_err(failed("write to it"))?;
    Ok("Added at the end.".into())
}

fn copy(from: &Path, to: &Path, count: &mut usize) -> Result<(), String> {
    *count += 1;
    if *count > MAX_COPIED {
        return Err("That's a lot of files, so I stopped partway.".into());
    }
    let about = from.symlink_metadata().map_err(failed("copy it"))?;
    if about.is_symlink() {
        return Ok(()); // it leads somewhere that wasn't checked
    }
    if !about.is_dir() {
        return fs::copy(from, to).map(|_| ()).map_err(failed("copy it"));
    }
    fs::create_dir(to).map_err(failed("copy it"))?;
    for entry in fs::read_dir(from).map_err(failed("copy it"))?.flatten() {
        copy(&entry.path(), &to.join(entry.file_name()), count)?;
    }
    Ok(())
}

#[cfg(windows)]
fn trash(path: &Path) -> Result<(), String> {
    use std::os::windows::ffi::OsStrExt;
    use windows_sys::Win32::UI::Shell::{
        SHFileOperationW, FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_NOERRORUI, FOF_SILENT, FOF_WANTNUKEWARNING, FO_DELETE,
        SHFILEOPSTRUCTW,
    };
    // Two zeros: it takes a list of names and this ends it.
    let from: Vec<u16> = path.as_os_str().encode_wide().chain([0, 0]).collect();
    // SAFETY: all zeros is a valid value for every field of this struct.
    let mut job: SHFILEOPSTRUCTW = unsafe { std::mem::zeroed() };
    job.wFunc = FO_DELETE;
    job.pFrom = from.as_ptr();
    // WANTNUKEWARNING: where there is no Recycle Bin, Windows asks instead of deleting for good.
    job.fFlags = (FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_NOERRORUI | FOF_SILENT | FOF_WANTNUKEWARNING) as u16;
    // SAFETY: `from` outlives the call and ends in two zeros, and the struct is complete.
    let code = unsafe { SHFileOperationW(&mut job) };
    if code != 0 || job.fAnyOperationsAborted != 0 {
        return Err("Couldn't put it in the Recycle Bin. Something may still have it open.".into());
    }
    Ok(())
}

#[cfg(not(windows))]
fn trash(_: &Path) -> Result<(), String> {
    Err("That only works on Windows.".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn dir() -> tempfile::TempDir {
        let dir = tempfile::tempdir().unwrap();
        fs::write(dir.path().join("Lease 2026.txt"), "one\ntwo\nthree").unwrap();
        fs::create_dir(dir.path().join("sub")).unwrap();
        fs::write(dir.path().join("sub").join("old lease.txt"), "x").unwrap();
        dir
    }

    #[test]
    fn finds_and_reads() {
        let dir = dir();
        let at = |n: &str| dir.path().join(n);
        let listed = run(&FileJob::List(dir.path().into())).unwrap();
        assert!(listed.contains("Lease 2026.txt, 13 B, just now") && listed.contains("sub\\"), "{listed}");
        let found = run(&FileJob::Search { folder: dir.path().into(), name: "LEASE".into() }).unwrap();
        assert_eq!(found.lines().count(), 2);
        assert_eq!(run(&FileJob::Read { path: at("Lease 2026.txt"), from_line: 2 }).unwrap(), "two\nthree");
        fs::write(at("picture.png"), [1, 0, 2]).unwrap();
        assert!(run(&FileJob::Read { path: at("picture.png"), from_line: 1 }).is_err());
    }

    #[test]
    fn writes_moves_and_copies_without_running_over_anything() {
        let dir = dir();
        let at = |n: &str| dir.path().join(n);
        run(&FileJob::Write { path: at("new.txt"), text: "a".into() }).unwrap();
        run(&FileJob::Append { path: at("new.txt"), text: "b".into() }).unwrap();
        assert_eq!(fs::read_to_string(at("new.txt")).unwrap(), "a\nb\n");
        for job in [
            FileJob::Move { from: at("new.txt"), to: at("Lease 2026.txt") },
            FileJob::Copy { from: at("new.txt"), to: at("Lease 2026.txt") },
            FileJob::NewFolder(at("sub")),
            FileJob::Copy { from: at("sub"), to: at("sub").join("again") },
        ] {
            assert!(run(&job).is_err(), "{job:?}");
        }
        run(&FileJob::Copy { from: at("sub"), to: at("copy") }).unwrap();
        run(&FileJob::Move { from: at("new.txt"), to: at("moved.txt") }).unwrap();
        assert!(at("copy").join("old lease.txt").exists() && at("moved.txt").exists() && !at("new.txt").exists());
    }

    #[cfg(windows)]
    #[test]
    fn a_new_version_replaces_the_old_one() {
        let dir = dir();
        let path = dir.path().join("Lease 2026.txt");
        let said = run(&FileJob::Write { path: path.clone(), text: "new".into() }).unwrap();
        assert!(said.contains("Recycle Bin") && fs::read_to_string(&path).unwrap() == "new");
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 2); // nothing half-written left behind
    }
}
