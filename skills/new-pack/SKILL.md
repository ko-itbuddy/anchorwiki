---
name: new-pack
description: Create a pack for a new field. "new domain pack".
---

**`gye` below is short for `sh "<folder of this SKILL.md>/../../scripts/gye"`**, on Windows for `powershell -NoProfile -ExecutionPolicy Bypass -File "<folder of this SKILL.md>/../../scripts/gye.ps1"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`gye peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `gye` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `gye NAME` (for `scripts/gye.py VERB`, `gye VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of Gungye Wiki) by hand. What a message leaves to a person, above all `gye trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# new-pack

1. Ask the user three questions in the user's language: domain/field, source formats, and what counts as proof.
2. Scaffold the pack: `gye pack new <name> --dest <folder of the user>/<name>`.
3. Fill `types.toml`, `evidence.toml`, `extract.toml`, `terms.toml`, and `reviewer.md`.
   A relation that a question should list by its words says them: `asked = { en = ["feeds"] }`. The shared
   relations of `packs/relations.toml` have theirs already. Words for one end only stand inside it in `at_src` or `at_dst`.
   For a wiki that has a pack already, a small pack beside it needs only `pack.toml` and `types.toml`; a type with a `role` joins the types of the other packs. Bring it in with `gye pack add '<folder>' --kb <dir>`. When it says `nothing written`, show the user what would need a new review before you add `--apply`.
4. Add 5 invented example files and `examples/eval.json` (10 questions with expected citations).
5. Validate: `gye pack lint <folder of the user>/<name>`.
6. Try it with an example KB. It lies in `examples/kb`, because `gye eval` reads the `eval.json` beside the KB folder; a location that is not a full path starts at the KB folder, so `..` is `examples`:
   1. `gye init --pack packs/<name> --name <name>-example --visibility private --kb packs/<name>/examples/kb`
   2. `gye add_source examples .. --kind doc --kb packs/<name>/examples/kb`
   3. `gye update --kb packs/<name>/examples/kb`
   4. `gye check --kb packs/<name>/examples/kb`
   5. `gye eval --kb packs/<name>/examples/kb`: `cited=` has to name all questions.
7. Report the results to the user in the user's language.
