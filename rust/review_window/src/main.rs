use std::env;
use std::ffi::{OsStr, OsString};
use std::fs::{self, OpenOptions};
use std::io::{self, IsTerminal, Write};
use std::path::Path;
use std::process::ExitCode;

use review_window::model::ReviewItem;
use review_window::{HUMAN_ONLY, require_human, ui};

const USAGE: &str =
    "사용법 / Usage: review_window <queue.json> <verdicts.json> | --export-queue <queue.json>";

fn main() -> ExitCode {
    let args: Vec<_> = env::args_os().skip(1).collect();
    match run(&args) {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("{message}");
            ExitCode::FAILURE
        }
    }
}

fn run(args: &[OsString]) -> Result<(), Box<dyn std::error::Error>> {
    if let [flag, queue] = args
        && flag == "--export-queue"
    {
        let items = read_queue(queue)?;
        let mut output = io::stdout().lock();
        serde_json::to_writer_pretty(&mut output, &items)?;
        writeln!(output)?;
        return Ok(());
    }
    require_human(
        env::vars_os().map(|(key, _)| key),
        io::stdin().is_terminal(),
        display_available(),
    )?;
    let [queue, verdicts] = args else {
        return Err(USAGE.into());
    };
    if [queue, verdicts]
        .iter()
        .any(|arg| arg.to_string_lossy().starts_with('-'))
    {
        return Err(USAGE.into());
    }
    let items = read_queue(queue)?;
    let saved = ui::open(items).map_err(|error| format!("{HUMAN_ONLY}\n{error}"))?;
    if let Some(decisions) = saved {
        let data = serde_json::to_vec(&decisions)?;
        let mut output = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(verdicts)?;
        output.write_all(&data)?;
    }
    Ok(())
}

fn read_queue(path: &OsStr) -> Result<Vec<ReviewItem>, Box<dyn std::error::Error>> {
    Ok(serde_json::from_slice(&fs::read(Path::new(path))?)?)
}

fn display_available() -> bool {
    if cfg!(any(target_os = "macos", target_os = "windows")) {
        return true; // eframe checks the native display when opening the window.
    }
    ["DISPLAY", "WAYLAND_DISPLAY"]
        .iter()
        .any(|name| env::var_os(name).is_some_and(|value| !value.is_empty()))
}
