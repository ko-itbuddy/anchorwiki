# Large Files and Cloud Storage (git-annex · S3 · NCP · Google Drive)

Committing large binaries, videos, design masters, or datasets directly into Git slows down clones and pushes and hits repository size limits. Gungye Wiki's own `dumps/` directory is automatically sharded per table to stay below Git's 100 MB file limit.

Keep large assets in **external cloud storage** and commit only lightweight pointers and metadata documents to Git.

## 1. Which Tool Fits Best?

| Tool | Stored in Git | Google Drive | AWS S3 / NCP Object Storage | Best for |
|---|---|---|---|---|
| **git-annex** | Small symlink / pointer | **Native** via `type=rclone` | **Native** via `type=S3` | Mixing multiple clouds/disks, selective download (`get`/`drop`), avoiding LFS billing |
| **Git LFS** | 130B text pointer | Not built-in | Custom transfer required | GitHub/GitLab team repos including Windows (watch free LFS storage/bandwidth caps) |
| **DVC** | `.dvc` pointer file | Native (`gdrive://`) | `s3://` + NCP endpoint | ML datasets and model versioning |

> **Windows note:** Native `git-annex` support on Windows is limited. When Windows teammates collaborate on large files, run `git-annex` inside `WSL` or prefer `DVC` / `Git LFS`.

## 2. Rules When Using Together with Gungye Wiki

- **Never track `kb/dumps/*.sql` or `kb.db*` with `git-annex` or `Git LFS`.** Gungye Wiki rejects symlinks inside `dumps/` for integrity.
- **Keep DDL and code sources as regular Git files.** Symlinks are skipped during DDL scanning. Use `git-annex` for heavy files such as video, images and raw data, and for documents you want to move away. Commit a document that the wiki reads as an original as a plain file before you move it.
- Index lightweight summaries, purposes, paths, and links in Gungye Wiki instead of raw binaries. (See issue `#127` for external Drive/video URL citations and issue `#364` for `git-annex` pointer detection.)
- **When a document the wiki reads as an original is a `git-annex` file:** if the content is on this computer, it is read and the evidence is checked again. If it is not, the row stays, and the git history of that document (up to the commit being checked, same path) decides what is told. History from before a rename is not followed.

  | git history of a document whose content is not here | `update`, `check` | merge gate (`check --gate merge`) |
  | --- | --- | --- |
  | A plain version holds the quoted text and has the size and hash of the key committed now | 0, warning "kept elsewhere" | 0, warning |
  | Plain versions hold the quoted text, but none has that hash | 1, "changed" | 1 |
  | No plain version holds the quoted text | 0, warning "cannot be told" | 1 |
  | Shallow clone or missing git objects, and no matching version found | 0, warning that the history is incomplete | 1 |
  | A plain folder outside git, or a key without `SHA256` | 0, warning "cannot be told" | 1 |

  On "cannot be told", get the content and run `check` again. Content whose size or hash differs from what was committed is not read and is reported as a failure (1).
  - Only `SHA256` and `SHA256E` keys are read, and only when the content has the size and hash written in the key. For other keys the program only says that the content cannot be read here.
  - Only files with a document ending (`.md`, `.txt`, `.pdf`, `.docx` and so on) up to 20 MB are read. Source code, videos and other files are not copied, and are reported as not read here even when their content is present.
  - The content of a file that is not opened because of its name (a name that looks like keys or passwords) is not read under another name either. If such a file was removed earlier, the program does not recognise its content: drop it from the clone as well (`git annex drop`).
  - In a repository without `origin`, an unlocked file is read from the working folder as it is; a damaged object that git-annex keeps is not reported.
  - A link from a plain folder to another repository is not checked again.
  - Behaviour on Windows has not been run; the tests imitate keys and pointer files.
- **Never commit credentials.** Keep access keys, secret keys, and `rclone.conf` in environment variables or local config only.
- **One-time trust approval (`gye trust`):** `git-annex` writes `annex.*`, `remote.*.annex-*`, and `filter.annex.*` keys into `.git/config`, which can make `gye check`, `gye eval`, or `gye update` stop with `exit 4` (`not_trusted`). After checking that you or your tool wrote those settings, run `gye trust --kb <kb-dir>` once in your own terminal (agents do not approve it for you).

## 3. `git-annex` Examples (AWS S3 · NCP Object Storage · Google Drive)

Basic setup:

```sh
git annex init "<machine-name>"
git rm --cached assets/demo-video.mp4   # only for a file git tracks already
git annex add assets/demo-video.mp4
git annex lookupkey assets/demo-video.mp4   # stop when no key is printed
git commit -m "chore: track demo-video.mp4 with git-annex"
```

### AWS S3 (`type=S3`)

```sh
export AWS_ACCESS_KEY_ID="<access-key>"
export AWS_SECRET_ACCESS_KEY="<secret-key>"

git annex initremote s3-assets type=S3 \
  bucket=<bucket-name> \
  datacenter=ap-northeast-2 \
  fileprefix=annex/ \
  chunk=50MiB \
  encryption=none
```

### NCP Object Storage (`type=S3` + compatible endpoint)

Naver Cloud Platform Object Storage uses an S3-compatible API, so pass `host` and `requeststyle=path`.

```sh
export AWS_ACCESS_KEY_ID="<ncp-access-key>"
export AWS_SECRET_ACCESS_KEY="<ncp-secret-key>"

git annex initremote ncp-assets type=S3 \
  host=kr.object.ncloudstorage.com \
  protocol=https \
  requeststyle=path \
  bucket=<bucket-name> \
  region=kr-standard \
  fileprefix=annex/ \
  chunk=50MiB \
  encryption=none
```

### Google Drive (native `type=rclone`)

Configure a `gdrive` remote with `rclone config` first (`git-annex 10+`, `rclone >= 1.67`).

```sh
git annex initremote gdrive-assets type=rclone \
  rcloneremotename=gdrive \
  rcloneprefix=git-annex/<project-name> \
  rclonelayout=lower \
  chunk=50MiB \
  encryption=none
```

*(The legacy `git-annex-remote-rclone` wrapper uses `type=external externaltype=rclone target=gdrive prefix=... rclone_layout=lower`. For sensitive data, use `encryption=hybrid` with GPG or an `rclone` crypt remote.)*

### Everyday Commands

```sh
git annex lookupkey assets/demo-video.mp4            # must print a key and end 0: the file is in git-annex
git annex copy --to <remote> assets/demo-video.mp4   # upload to cloud
git annex find --not --in <remote> assets/demo-video.mp4   # must print nothing: it was uploaded
git annex fsck --from <remote> assets/demo-video.mp4 # check the content of the uploaded copy (must end 0)
git annex drop assets/demo-video.mp4                 # free local disk, only after these checks
git annex get assets/demo-video.mp4                  # fetch it again when needed
```

`git annex drop` asks the remote only whether the file is there, not what it holds. Do not drop unless `git annex fsck --from <remote>` ends 0.

### Upload from the computer that moved them, fetch in a fresh clone

On the computer that moved the files, upload them to the remote, commit, then push the branch with the links together with the `git-annex` branch. A fresh clone learns the remote and where each file is from the `git-annex` branch.

```sh
git push origin HEAD git-annex
```

In a fresh clone, enable the remote, look at its settings and approve them, then fetch the file.

```sh
git annex init
git annex enableremote <remote>                   # type=directory also needs directory=<folder>
git annex verifyremote <remote>                   # shows the remote's settings and prints `--safe <number>`
git annex verifyremote <remote> --safe <number>   # only when the settings name a storage you know
git annex get --from <remote> assets/demo-video.mp4
```

- `get` fails before `verifyremote` (checked with git-annex 10.20261221). The official description is [git-annex verifyremote](https://git-annex.branchable.com/git-annex-verifyremote/).
- Each call of `verifyremote` prints a new number. Use the one of the settings you just looked at.
- A remote made with `autoenable=true` is enabled without `enableremote`, but uploading (`copy --to`) and pushing stay blocked until it is verified.
- In a repository the wiki reads, the first `gye update` after `git annex init` stops with exit code 4. The person looks at the new settings, runs `gye trust --kb <KB path>` once in a terminal, then `gye update --kb <KB path>` and `gye check --kb <KB path>`.

### Notes for Unity and Game Engines

- **Do not run `git annex drop` on unlocked files inside `Assets/`:** Dropping replaces the asset with a ~100B pointer file, causing Unity import errors. Move unused assets outside `Assets/` (for example, into `ArchiveAssets/`) before running `git annex drop` with the checks under Everyday Commands.
- **Pin text and engine metadata to plain Git:** Keep `.meta`, shader, and assembly definition files out of annex via `.gitattributes`:

```gitattributes
*.meta annex.largefiles=nothing
*.shader annex.largefiles=nothing
*.hlsl annex.largefiles=nothing
*.cginc annex.largefiles=nothing
*.asmdef annex.largefiles=nothing
*.cs annex.largefiles=nothing
*.json annex.largefiles=nothing
```

## 4. Using `Git LFS` Alongside Gungye Wiki's `push_check` Hook

If you turn on `git-lfs` inside an Gungye Wiki KB repo later, both tools touch `.git/hooks/pre-push`:

1. `gye push_check --off --kb <kb-dir>`
2. `git lfs install`
3. `gye push_check --on --kb <kb-dir>` — prints the single line to add to the `git-lfs` `pre-push` hook.
4. Paste that line near the top of `.git/hooks/pre-push`.

See [Company security settings by Git host](company-security.md) for Git host visibility and certificate setup.

## 5. Ask for the move (skill `move-originals`)

Say "move these files to S3" or "move these files to Drive" and the skill guides the whole move. Storage: AWS S3, NCP Object Storage, other S3-compatible storage, Google Drive through rclone, Confluence.

1. It first shows the rows that cite the files and the documents that link to them.
2. You choose the storage.
3. With git-annex it says beforehand that `gye` stops with `exit 4` until a person accepts once with `gye trust --kb <KB path>` in a terminal.
4. It first tries a small new copy made for this, never a file of yours: `annex add`, `annex lookupkey` (no key: stop), `copy --to`, `fsck --from` (not 0: stop, nothing is dropped), `drop`, `get --from`; the sha256 before and after must be the same. The copy is not deleted unasked.
5. For each other file: `git rm --cached` when git tracks it already, then `annex add`, `annex lookupkey`, `copy --to`; then the links are committed. An interruption loses nothing: the content is still on this computer, go on with the same file.
6. `git annex find --not --in <remote> <files>` must print nothing, and only a file for which `git annex fsck --from <remote>` ends 0 is dropped, after your yes. Never `--force` or `rm`.
7. With an `origin`, after your yes the branch with the links is pushed (this reaches the wiki only when it is the branch the wiki reads; otherwise that branch has to get the links first, for example by a merged pull request), and after another yes the `git-annex` branch (it shows the names of storage and buckets). Before the first push the check still reads the files as they were. Then `update`, `check` and a question show that the citations still hold.

Worth knowing:

- **A document that the wiki reads as an original may move into a git-annex link.** First commit the plain file in git, then move it under the same path: after the local copy is dropped, only that history can prove that the document did not change. [The table in section 2](#2-rules-when-using-together-with-gungye-wiki) says what `update`, `check` and the merge gate answer when the content is here, dropped, changed, or the history is missing. `git annex get <file>` brings the content back. Keep code and DDL that the wiki reads as normal files.
- A file that was committed before stays in the git history after the move.
- Without encryption (`encryption=none`) git-annex keeps the S3 keys, readable, in `.git/annex/creds/` of that clone.
- For Confluence our connector only reads, so a person uploads the page and attachments. Register the page with `confluence-read` and cite the new place before the local file goes.
- The skill never says that a storage is allowed in finance or another regulated field. Your company's security rules decide.

**Your own storage form:** copy the blank form `agent-src/skills/move-originals/form.md` into `~/.config/gungye-wiki/storage/` (with `GUNGYE_WIKI_CONFIG_DIR`, into `storage/` inside it) and fill it in; it is offered beside the shipped ones. Write no keys or passwords in it. An update never writes there. `gye self uninstall` with `--config` or `--all` removes it with the settings folder.

Tried with a local S3-compatible test server and an rclone local remote. **Not tried on real AWS, NCP, Google Drive or Confluence accounts.**
