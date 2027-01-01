# Install (AI Plugin & One-line CLI)

## 0.10.0 migration and CLI installation

`anc` is retired and has no compatibility shim. Use `gye`. `gye setup` automatically removes the old `~/.local/bin/anc` shim (`anc.cmd` on Windows) when it finds `LEGACY_SHIM_MARK`, preserving foreign binaries. If the old settings directory exists and the new one is absent, setup prompts you to copy only settings files that exist to `~/.config/gungye-wiki/`. The repository is now `ko-itbuddy/gungye-wiki`, the Python package is `gungye_wiki/`, the environment prefix is `GUNGYE_WIKI_*`, and the command is `gye`. Existing `kb.toml`, `kag.yaml`, and `sqldump-6` files are compatible.

After moving from 0.9.5, the old `~/.config/anchorwiki/` settings and `~/.local/share/anchorwiki/program/` program remain. First check whether either settings folder already has files with the same names. Create the new folder with `install -d -m 700 ~/.config/gungye-wiki`, then copy only files that exist in the old folder and protect each copied file with `chmod 600`. Before your first KB check, run `gye build --kb <name or path>` once. The default `gye self uninstall` removes the new program, `gye` command, and AI integrations, while keeping your KBs, both settings folders, and the old program folder. Keep the old program until each wiki’s push check has been migrated and verified. Check your settings and work log connection, and reinstall any language servers you need. See the [update guide](update.md#from-095-to-0100) for the full steps.

Choose an installation command for your platform or package manager.

npm runs `gye` from PATH when available. Otherwise it runs `uvx`, which requires uv to be installed.

```sh
uv tool install gungye-wiki
pipx install gungye-wiki
npm i -g gungye-wiki
npx gungye-wiki --version
brew install ko-itbuddy/tap/gungye-wiki
scoop bucket add gungye-wiki https://github.com/ko-itbuddy/scoop-bucket && scoop install gungye-wiki
```

WinGet installation will be available after the package is listed in the community catalog. Follow [#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575) for its status.

```sh
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh
```

```powershell
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
```

## Install as an AI plugin

Run the [one-line installer](#install-with-one-line-cli) (`install.sh` on macOS/Linux, `install.ps1` on Windows) or `gye self plugins --yes` to configure plugins, skills, and hooks for detected `claude`, `codex`, and `agy` homes. The commands below are for manual setup. Once the plugin is installed, you can ask grounded questions and keep work logs and lessons from any project folder without cloning Gungye Wiki into each one. Install Git and uv before using the one-line installer. The first run fetches the parser packages (~5 MB).

```sh
# Claude Code
claude plugin marketplace add ko-itbuddy/gungye-wiki
claude plugin install gungye-wiki@gungye-wiki-marketplace

# Codex CLI
codex plugin marketplace add ko-itbuddy/gungye-wiki
codex plugin add gungye-wiki@gungye-wiki-marketplace

# Antigravity (agy): pass the extracted plugin folder
agy plugin install <folder>

# Gemini CLI: pass the extracted plugin folder (asks to trust once)
gemini extensions install <folder>

# Fetch parser packages once
gye install parsers --yes
```

If a corporate proxy causes a TLS certificate error during parser installation, retry with `gye install parsers --yes --system-certificates`.

- Restart your AI agent after installing. In Codex CLI, approve the guard hook under `/hooks`.
- Refer to a KB by its folder path or its local name from `gye peers list`.
- Whenever an agent asks for `trust`, paste the printed command into your own terminal. Only a person approves trust.
- Removing or reinstalling the plugin leaves your knowledge bases and `@work` log untouched.
- For the 5 automatic hooks, 20 skills, and copy-paste prompts, see [How Hooks & Skills Work — Practical Prompt Guide](hooks-and-prompts.md).
- To make and change wikis, you can [open an AI tool in the folder of Gungye Wiki](open-ai.md).

---

## Install with one line (CLI)

On macOS and Linux, one line installs Gungye Wiki, and `gye` then works in any folder. [Git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/) have to be there first. If one is missing, the script says which and stops. It does not install them for you.

```bash
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh
```

You can read [install.sh](../../../install.sh) before you run it. To choose a version, end the line with `| sh -s -- X.Y.Z`. The current script installs version 0.10.0 and later. For earlier versions, use the script from the matching tag, such as [v0.9.5/install.sh](https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/v0.9.5/install.sh).
To install only the CLI and skip automatic plugin setup, set `GUNGYE_WIKI_SKIP_PLUGINS=1`; you can sync plugins later with `gye self plugins --yes`.

Then ask like this.

```bash
gye ask "where is the refund period checked?" --kb ../team-wiki/kb
```

- **Windows (PowerShell):** install with one line below. You can read [install.ps1](../../../install.ps1) before you run it.
  ```powershell
  irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
  ```
  Or use `git clone` as in the [README](../../i18n/README.en.md#try-it-in-5-minutes), then run `uv run scripts/gye.py setup` in that folder.
- **The example knowledge bases:** a program installed this way holds no examples and no tests. To try an example, get [examples](https://github.com/ko-itbuddy/gungye-wiki/tree/main/examples) and follow its README.

## What changes on your computer

| Place | What |
|---|---|
| `~/.local/share/gungye-wiki/program` | the program; when `GUNGYE_WIKI_HOME` is set, `program` below that folder |
| `~/.local/bin/gye` (`~/.local/bin/gye.cmd` on Windows) | the command |
| `~/.cache/gungye-wiki` | temporary files that can be made again |

Run the installer as a regular user on macOS and Linux. It refuses UID 0, including root shells started without `sudo`. On Windows, downloads require `curl.exe`. The installer leaves your shell profile alone and tells you to add `~/.local/bin` if needed. The installer uses Python 3.11 or newer and downloads it with uv when needed.

If you set `GUNGYE_WIKI_HOME`, use an absolute path within your active home. If you set `HOME` or `USERPROFILE` to a separate folder within your account's home, put the program inside that folder. The installer stops if the program or `gye` command path goes through a symbolic link or Windows junction. Only one installation can run per account. If a forced stop leaves `.gungye-wiki-install.lock` in your account's home, confirm that all installers have stopped and remove the empty lock folder before retrying.

If the old version still starts after installation, check the command path with `command -v gye` on macOS or Linux, or `Get-Command gye` in PowerShell. Put the new home directory’s `.local/bin` ahead of the old command directory on `PATH` and open a new terminal.

## What is checked, and what is not

The script downloads the archive of a published release and compares its SHA-256 with the file `SHA256SUMS` of the same release. If they differ, nothing is installed.

Each download has a 10-minute deadline. The archive can be up to 200 MB and `SHA256SUMS` up to 64 KiB. The unpacker accepts at most 20,000 entries, 500 MB of file contents, and 512 MB of uncompressed tar data including headers and padding. If setup or the first launch check fails, the installer restores the previous managed commands and removes unchanged program files placed by that run. Run the installer again to complete an interrupted installation or restore files listed in the `.shipped` release file index. It preserves user files in the version folder. For an installed version, the installer checks for the required program files and every file in the index. This check only looks for the files. During repair, the installer stops if an existing file at a release path differs from the downloaded file.

- **What this shows:** the file was not damaged or changed on the way to you.
- **What it does not show:** who made it. Both files come from the same place, so whoever can change the release can change both. `install.sh` comes from the same repository too. In the end you trust this GitHub repository.

## Get a new version

```sh
gye self           # the version, its folder, and whether it updates by itself
gye self update    # installs a higher version and syncs detected AI plugins/skills/hooks (claude, codex, agy)
gye self update --no-plugins  # update only the CLI
gye self plugins --yes  # detect & sync AI tool plugins, instructions, skills, and hooks (--dry-run to preview)
```

`gye self update` updates the CLI and then synchronizes plugins, instructions, skills, and hooks for initialized AI tools (Antigravity, Claude Code, Codex, and existing local Gemini CLI extensions) in both interactive terminals and AI sessions (pass `--no-plugins` to skip). Only the background daily updater (`gye self auto on`) leaves a `gye self plugins` reminder instead of modifying plugin folders. Restart each changed AI tool after syncing plugins so the new instructions load.

**Copy-paste prompts for your AI:**
- Auto-install & wire: `Run install.sh (or install.ps1 on Windows) to auto-configure Gungye Wiki plugins, skills, and hooks for Claude Code, Codex, and Antigravity, then run "gye install parsers --yes" and "gye doctor --no-lsp" and report the result.`
- Update: `Run "gye self update" and "gye doctor --no-lsp" to update Gungye Wiki and every detected AI tool's plugins, skills, and hooks to the latest version.`
- Clean uninstall (preserves KBs, @work logs, and GitHub repos): `Run "gye self uninstall --dry-run" first to show what will be removed and preserved; after I confirm, run "gye self uninstall --yes".`

- **Antigravity (`agy plugin install`):** `program/versions/<version>/` may contain a `.venv` symlink that `agy` refuses. `gye self plugins` stages a clean copy without `.venv`, `.git`, or symlinks before installing. If installing manually, use a fresh release archive or a copy without `.venv`.

Automatic update is **off**. Only a person can turn it on, in a terminal.

```bash
gye self auto on
gye self auto off
```

When it is on, it looks for a new version at most once a day, after an `gye` command has ended. While it is on, it installs new versions published in this repository without asking you again.

- It installs only a published version higher than yours, with the same comparison as above. A version whose first number changes (1.x to 2.x) is only announced.
- It changes nothing while another `gye` command is running. The new version is used from the next command on. It cannot see a script that was started without `gye`, but the new version goes into another folder, so the files of that script do not change.
- If the new version does not start, you keep the one you had. The version just before stays, older ones are deleted.
- The next command tells you once what was done, or why it could not be done. `gye self` shows it again.
- Knowledge bases are not moved or changed. If a new version needs something from you, the [change log](https://github.com/ko-itbuddy/gungye-wiki/blob/main/CHANGELOG.md) says so (Korean).

If you installed with `git clone` or as a plugin, `gye self` changes nothing. A clone gets new versions with `git pull`, a plugin through the AI tool.

## Uninstall

**Your knowledge bases (KBs), work logs (`@work`), and GitHub repositories are never deleted under any flag.**

```sh
gye self uninstall --dry-run   # preview what will be removed and what stays safe
gye self uninstall             # remove program, gye command, and AI tool plugins/hooks
gye self uninstall --all       # also remove cache, language servers, and settings
```

After moving from 0.9.5 to 0.10.0, the default uninstall removes only the new program, `gye` command, and AI integrations. The old program under `~/.local/share/anchorwiki/program/` and settings under `~/.config/anchorwiki/` and `~/.config/gungye-wiki/` remain. Migrate and verify [each wiki’s push check](update.md#from-095-to-0100) before removing the old program.

Pick specific parts with `--cache`, `--lsp`, `--config`, `--no-plugins`, or `--yes`. Non-interactive runs require `--yes`, and active `commands.lock` prevents removal while printing leftover items and manual cleanup commands. If you made files of your own inside the program folder, that version's folder is kept and you are told where it is.
