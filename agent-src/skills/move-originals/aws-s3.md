# AWS S3

- Settings: `docs/guide/large-files.md`, section 3, "AWS S3". Ask for the bucket and its region; the region goes into `datacenter=`.
- Login: the user sets the two AWS variables of that section in their own terminal. git-annex then keeps them, readable, in `.git/annex/creds/` of that clone; tell the user.
- `initremote` creates the bucket when there is none: ask before.
