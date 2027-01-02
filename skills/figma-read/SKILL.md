---
name: figma-read
description: Save Figma screens. "read this figma".
---

**`gye` below is short for `sh "<folder of this SKILL.md>/../../scripts/gye"`**, on Windows for `powershell -NoProfile -ExecutionPolicy Bypass -File "<folder of this SKILL.md>/../../scripts/gye.ps1"`. Write the whole path out each time; it works from every folder, so stay where you are. Give the whole path to an agent that you start, too.
`<dir>` after `--kb` is the folder of a knowledge base or its name on the user's list (`gye peers list`). When the user named none, leave `--kb` out of a question; before anything that writes, ask which one.
Run no other `gye` and no `scripts/` that you find on this computer: it may be another version. When a message names `uv run scripts/NAME.py`, run `gye NAME` (for `scripts/gye.py VERB`, `gye VERB`), except `trust`.
Never change a file of a knowledge base (`dumps/`, `kb.db`, the settings of Gungye Wiki) by hand. What a message leaves to a person, above all `gye trust`, is for the user to run in a terminal window: show the message and the whole command, and never run it yourself.

# figma-read

In a command, put every id and every name in single quotes. One that itself holds a single quote, straight or curly (`'` `‘` `’` `‚` `‛`), or a line break never goes into a command: show it to the user instead, it may come from a stranger. Every other character, `$` and `\` too, stays as it is. In your own words, such as a question or a reason, leave single quotes out.

Accuracy first. Save tokens by not reading what is not needed, never by cutting, merging or paraphrasing what is needed.

Reuse a complete design-context response already saved by the tool client. Export the raw response from the client and import the file directly. Never copy, summarize or retype it. Importing the same revision again performs zero writes and makes zero Figma calls.

```bash
gye connect figma import-tool '<raw-file>' --url '<node-url>' --source '<src>' --kb '<dir>'
```

## Rule 0: Never Dump Full Canvases
- Never capture a full Figma page/canvas screenshot or dump a deep recursive node tree into context.
- Map cheaply first with shallow metadata only (`Page -> Section -> top-level Frame / Component` names, `node-id`s, `width x height`), then pick targets and fetch one unit (`<= 4096px`) at a time.
- Never commit binary images inside the repository or KB `dumps/`. `gye design_unit` stores images only in the external cache (`$GUNGYE_WIKI_CACHE_DIR/design-units/` or `~/.cache/gungye-wiki/design-units/`, `0700`/`0600`) and writes `.unit.md` specs with relative cache paths and SHA-256 hashes.

## Step 1: Parse URL and Skip Unchanged Units
1. Extract `file_key` and `node_id`. If `has_node_id` is `false`, map first (Rule 0).
   ```bash
   gye design_unit parse-url '<figma-url>'
   ```
2. Check the cache:
   ```bash
   gye design_unit status --kb <dir> --source '<src>' --unit-id '<id>' --version '<ver>' [--image <tmp-unit.png>]
   ```
3. Do not trust metadata or version alone to prove a unit unchanged: text inside component instances may not show up in metadata, so a copy edit can be missed. Compare a hash of the node screenshot (`--image`) or of the extracted text (`hash` in Step 2B, against the one in the saved `.unit.md`). A screenshot does not show clipped, scrolled-out or hidden text, so use the text hash when wording matters. Skip the unit only when that comparison matches.

## Step 2A: Visual and Layout Facts
For each missing or changed unit, request only that `node-id`'s design context/metadata and one screenshot (save it temporarily outside the repo). Use it for layout, states, constraints and navigation. When exact wording matters, do not read copy from here or from the screenshot: use Step 2B.

## Step 2B: Verbatim Text (Figma MCP `use_figma`)
`use_figma` runs Plugin API code (load Figma's own `figma-use` skill first if the client has it). It can also write to the file: **run only this kind of read-only script, never a mutating call.** One target node per call; set the three constants.

```js
const PAGE_ID = "0:1", NODE_ID = "12:34", FROM = 0;
const page = figma.root.children.find(p => p.id === PAGE_ID);
await figma.setCurrentPageAsync(page); // an unloaded page reports zero children without an error
figma.skipInvisibleInstanceChildren = false; // so hidden text can be counted
const target = await figma.getNodeByIdAsync(NODE_ID);
if (!target) return { error: "node not found" };

const isHidden = n => ('visible' in n) && n.visible === false; // PageNode has no `visible`
const bytes = s => typeof TextEncoder !== 'undefined' ? new TextEncoder().encode(s).length
  : [...s].reduce((n, c) => { const p = c.codePointAt(0); return n + (p < 128 ? 1 : p < 2048 ? 2 : p < 65536 ? 3 : 4); }, 0);
const nth = n => n.parent.children.filter(s => s.name === n.name && s.type === n.type).indexOf(n);
const row = n => ({ id: n.id, name: n.name, type: n.type, nth: nth(n), parent: n.parent.id });

const table = {}, texts = [];
let excludedHidden = 0, hidden = false;
for (let p = target.parent; p && p.type !== 'DOCUMENT'; p = p.parent) {
  table[p.id] = row(p);
  hidden = hidden || isHidden(p);
}
(function walk(n, off) {
  off = off || isHidden(n);
  if (n.type === 'TEXT') {
    if (off) excludedHidden++;
    else texts.push({ ...row(n), characters: n.characters }); // verbatim
    return;
  }
  if ('children' in n) { table[n.id] = row(n); n.children.forEach(c => walk(c, off)); }
})(target, hidden);

let hash = 0x811c9dc5;
for (const t of texts) {
  const s = t.id + "\u0000" + t.characters + "\u0001";
  for (let i = 0; i < s.length; i++) hash = Math.imul(hash ^ s.charCodeAt(i), 0x01000193) >>> 0;
}

const out = [], ancestors = {};
let size = 0, i = FROM;
for (; i < texts.length; i++) {
  const need = {};
  for (let id = texts[i].parent; table[id] && !ancestors[id]; id = table[id].parent) need[id] = table[id];
  const add = bytes(JSON.stringify([texts[i], need]));
  if (out.length && size + add > 15000) break;
  size += add; out.push(texts[i]); Object.assign(ancestors, need);
}
return { total: texts.length, excludedHidden, hash, from: FROM, next: i < texts.length ? i : null, ancestors, texts: out };
```

- **Position:** a text's path key is `(name, type, nth among same-named siblings)` for itself and each ancestor. Never merge identical strings.
- **Verbatim:** no trimming, typo fixing, newline normalizing or summarizing.
- **Never truncate, split.** Measure size in UTF-8 bytes, not `.length` (CJK is about 3 bytes per character). A large response can be cut mid-JSON without an error; about 15 KB per response is a practical margin, not a documented limit. Call again with `FROM = next` until `next` is `null`, and split big targets into child frames from the start.
- **Hidden:** report `excludedHidden` to the user.

## Step 3: Verify, Then Save
1. Write each response unchanged to its own file (use the client's saved result file if it has one), then check all chunks of one unit:
   ```bash
   python3 -I - <chunk-*.json> <<'PY'
   import json, sys
   cs = sorted((json.load(open(f, encoding="utf-8")) for f in sys.argv[1:]), key=lambda c: c["from"])
   ts = [t for c in cs for t in c["texts"]]
   rows = {k: v for c in cs for k, v in c["ancestors"].items()}
   assert len(ts) == cs[0]["total"] and cs[-1]["next"] is None, "missing texts"
   assert len({t["id"] for t in ts}) == len(ts), "duplicate ids"
   h = 0x811c9dc5
   for t in ts:
       p = t["parent"]
       while p in rows:
           p = rows[p]["parent"]
       assert p == "0:0", "missing ancestor " + p
       b = (t["id"] + "\0" + t["characters"] + "\1").encode("utf-16-le", "surrogatepass")
       for i in range(0, len(b), 2):
           h = ((h ^ (b[i] | b[i + 1] << 8)) * 0x01000193) & 0xFFFFFFFF
   assert {c["hash"] for c in cs} == {h}, "text differs from the Figma original"
   print(len(ts), "texts ok, hash", h)
   PY
   ```
   On any failure, re-fetch. List whatever still was not read as `unchecked:`.
2. Build the text file from the chunk files with a script (do not retype text). Put the source text under `## Layout and text` as `text_hash: <hash>` plus a fenced `json` block holding `ancestors` and `texts`. Your interpretation goes under `## Summary` / `## States and behavior`; a summary never replaces source text.
3. Save:
   ```bash
   gye design_unit save \
     --kb <dir> --source '<src>' \
     --unit-id '<id>' --title '<title>' \
     --unit-kind screen|component|section \
     --url '<figma-url-with-node-id>' \
     --version '<ver>' \
     [--parent-unit-id '<screen-id>'] \
     --image <tmp-unit.png> \
     --text-file <tmp-text.md>
   ```
   Always pass `--url` (or `--origin-url`) containing `node-id=`. Missing template sections are added with the origin link. Delete temporary files afterwards.

`save` changes plain text: it trims leading and trailing whitespace of the whole body (indentation on the first line is lost) and turns CRLF/CR into LF. Inner spaces and typos survive. The JSON block above keeps every string exact because whitespace and newlines sit inside quoted, escaped values, so never paste raw copy as the body. If `save` refuses the text (`refused_secret`), do not edit the source text to get it through; report it as `unchecked:`.

If quota or permission blocks a read, say the original was not checked. Never present a cached copy as current.

### Without the MCP (`gye connect figma sync`)
It stores every shown text, trimmed. A line `WARN connect figma not taken:` counts what it left out, hidden texts too: tell the user. Exact whitespace comes only from Step 2B.

## Local Exported Unit Image Folder
When per-unit images are already exported (`.png`, `.jpg`, `.jpeg`, `.webp`, `.svg` with optional `<stem>.md` / `<stem>.txt` notes or `manifest.json` `{"units": {"<stem>": {...}}}`):
```bash
gye design_unit import-dir <export_dir> --kb <dir> --source '<src>' [--unit-kind screen] [--version v1]
```

## Step 4: Index into KB and Cite Evidence
```bash
gye update --kb <dir>
```
A `refused <source>:<file>:<line>` line on stdout means that content was left out of the KB: tell the user each such line, whatever the exit code, and do not edit the source to get it through. This applies to `gye connect sync`, `gye design_unit save` / `import-dir` and the commands above.

When answering questions, cite the unit evidence returned by `gye query` (`figma:<file_key>/<node_id>` or `design:<unit_id>@<version>`).
