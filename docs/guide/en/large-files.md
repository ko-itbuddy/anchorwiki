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
- **Keep DDL and code sources as regular Git files.** Symlinks are skipped during DDL scanning; apply `git-annex` only to separate heavy asset directories such as `assets/`.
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
git annex add assets/demo-video.mp4
git commit -m "chore: track demo-video.mp4 with git-annex"
```

### AWS S3 (`type=S3`)

```sh
export AWS_ACCESS_KEY_ID="<access-key>"
export AWS_SECRET_ACCESS_KEY="<secret-key>"

git annex initremote s3-assets type=S3 \
  bucket=<bucket-name> \
  region=ap-northeast-2 \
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
git annex copy --to <remote> assets/demo-video.mp4   # upload to cloud
git annex get assets/demo-video.mp4                  # fetch only what you need
git annex whereis assets/demo-video.mp4              # verify remote copies
git annex drop assets/demo-video.mp4                 # free local disk after verifying
```

Always check `git annex whereis` before running `git annex drop` so you never delete the last copy.

### Notes for Unity and Game Engines

- **Do not run `git annex drop` on unlocked files inside `Assets/`:** Dropping replaces the asset with a ~100B pointer file, causing Unity import errors. Move unused assets outside `Assets/` (for example, into `ArchiveAssets/`) before running `git annex drop`.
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
