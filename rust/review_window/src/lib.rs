pub mod diff;
pub mod model;
pub mod ui;

use std::ffi::OsStr;

pub const HUMAN_ONLY: &str = "검토 창은 사람이 터미널과 화면에서 직접 열어야 합니다. A person must open the review window from an interactive terminal with a display.";
const AI_SESSION_VARS: [&str; 6] = [
    "CLAUDECODE",
    "CODEX_SANDBOX",
    "HARNESS_TEAM_PROJECT",
    "HARNESS_TEAM_ROLE",
    "ANTIGRAVITY_CLI",
    "CI",
];

pub fn require_human(
    keys: impl IntoIterator<Item = impl AsRef<OsStr>>,
    stdin_tty: bool,
    display: bool,
) -> Result<(), &'static str> {
    if !stdin_tty
        || !display
        || keys.into_iter().any(|key| {
            AI_SESSION_VARS
                .iter()
                .any(|name| key.as_ref().eq_ignore_ascii_case(name))
        })
    {
        return Err(HUMAN_ONLY);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn refuses_each_ai_marker_and_headless_inputs() {
        for marker in AI_SESSION_VARS {
            assert_eq!(require_human([marker], true, true), Err(HUMAN_ONLY));
        }
        assert_eq!(require_human(["TERM"], false, true), Err(HUMAN_ONLY));
        assert_eq!(require_human(["TERM"], true, false), Err(HUMAN_ONLY));
        assert_eq!(require_human(["TERM"], true, true), Ok(()));
    }
}
