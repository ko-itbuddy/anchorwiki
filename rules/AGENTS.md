# Gungye Wiki

`gye` below is the program `scripts/gye` in the folder of this plugin, one folder above this file. Each skill of the plugin says how to start it.

## Rules
1. Answer in the user's language with real citations from `gye query`.
2. Mark claims without evidence as unconfirmed (`heuristic`); never invent citations.
3. Single gateway: never open or edit `kb/**/dumps/*`, `kb.db*`, nor edit applied `packs/*/migrations/*`. Use `gye record`, `gye review`, `gye promote`, `gye build`, `gye migrate`.
4. Never read `.env*` (except `.env.example`), keys/certs (`*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`), or `*secret*`/`*credential*` files.
5. Exit code `4` = stale fetch or unreachable `origin`; run `gye fetch --kb <dir>` and retry. If it says `git was not started` or `names places outside its own repository`, show the user the message and ask them to run `gye trust --kb <dir>` in a terminal; never run it or edit `trusted-folders.txt` yourself. If a row is refused because of another knowledge base, show the user the message; never change `visibility` or the KB list yourself to get it written. Git sources with an `origin` outside the KB's repository are always read from the pushed remote state; never substitute local content. `gye answer` and `gye query` never write dumps; items listed under changed originals or counted as gone are not verified facts. Report a "KB repository is behind" warning to the user.
6. Independent review: never promote your own rows; delegate to `kb-reviewer` with only row + evidence.
