# Google Drive

- Needs git-annex 10 or newer and rclone 1.67 or newer.
- The user makes the rclone remote themselves with `rclone config` in their own terminal. rclone keeps the login in its own file; `rclone config file` prints where. Never read that file.
- Settings: `docs/guide/large-files.md`, section 3, "Google Drive". Ask for the name of the rclone remote and a folder name for `rcloneprefix`.
