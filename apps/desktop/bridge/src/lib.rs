//! The desktop bridge: the part of the app that decides and acts (docs/desktop.md, ADR 0016).
//!
//! `policy::check` turns a request into a `Plan` or refuses it. The app shows the plan, word for word,
//! and only a yes in that window leads to `act`. Nothing here listens on a port.

pub mod act;
pub mod files;
pub mod policy;
pub mod protocol;
pub mod wheel;
pub mod windows;
