# Another S3-compatible storage

- Settings: as "AWS S3" in `docs/guide/large-files.md`, section 3, with `host=<address without https>`, `protocol=https`, and, when the service asks for it, `requeststyle=path`, `region=<region>` or `signature=v4`. The documentation of the service says which.
- Login: the same two variables as for AWS, set by the user in their own terminal. git-annex then keeps them, readable, in `.git/annex/creds/` of that clone; tell the user.
- A server on this computer or on a private network: git-annex refuses the address until `annex.security.allowed-ip-addresses` allows it. That is a protection of the user: name it and let them set it.
