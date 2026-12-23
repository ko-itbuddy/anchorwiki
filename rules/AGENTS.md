# AnchorWiki

`anc` below is the program `scripts/anc` in the folder of this plugin, one folder above this file. Each skill of the plugin says how to start it.

## Rules
1. Answer in plain Korean with real citations from `anc query`.
2. Mark claims without evidence as `미확인` (`heuristic`); never invent citations.
3. Single write gateway: never edit `kb/**/dumps/*`, `kb.db*`, or applied `packs/*/migrations/*` directly. Use `anc record`, `anc review`, `anc promote`, `anc build`, `anc migrate`.
4. Never read `.env*` (except `.env.example`), keys/certs (`*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`), or `*secret*`/`*credential*` files.
5. Exit code `4` = stale fetch or unreachable `origin`; run `anc fetch --kb <dir>` and retry. If it says `git was not started` or `names places outside its own repository`, show the user the message and ask them to run `anc trust --kb <dir>` themselves in a terminal window; never run it or edit `trusted-folders.txt` yourself. If a row is refused because of another knowledge base, show the user the message; never change `visibility` or the KB list yourself to get it written. Git sources with an `origin` outside the KB's repository are always read from the pushed remote state; never substitute local content. `anc answer` and `anc query` never write dumps; items listed under changed originals or counted as gone are not verified facts. Report a "KB repository is behind" warning to the user.
6. Independent review: never promote your own rows; delegate to `kb-reviewer` with only row + evidence.
