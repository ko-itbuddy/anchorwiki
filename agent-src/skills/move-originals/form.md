# <name of your storage>

Copy this file into the folder `storage` of the Gungye Wiki settings (`~/.config/gungye-wiki/storage/`, or `storage` in `GUNGYE_WIKI_CONFIG_DIR`) and fill it in. Write no key, token or password here: write where the tool itself keeps them.

- Kind: S3-compatible / rclone / other git-annex remote / Confluence
- `git annex initremote` line, without keys:
- Where the login is kept (environment variables, `rclone config`, a browser sign-in):
- Bucket, folder or space to use:
- Which files may go there, and which may not (rules of your company):
