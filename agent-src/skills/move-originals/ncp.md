# NCP Object Storage

- Settings: `docs/guide/large-files.md`, section 3, "NCP Object Storage" (`host=kr.object.ncloudstorage.com`, `requeststyle=path`). Ask for the bucket.
- Login: the user sets the keys of NCP in the two variables of that section, in their own terminal. git-annex then keeps them, readable, in `.git/annex/creds/` of that clone; tell the user.
- `initremote` creates the bucket when there is none: ask before.
