# Fill the gaps

Give the places the tool left empty, because it was not sure, to an AI. What the AI fills in is reviewed separately by another AI, and only what passes is confirmed.

Start from where you finished [Connect repositories and draw the map](connect-repositories.md).

## 1. Hand it over

Open an agent such as Claude Code in the `gungye-wiki` folder and say this.

```text
Fill in the map. The KB folder is ../team-wiki/kb.
```

This is what the agent does.

1. It draws the map again and first links what the tool can link.
2. It takes only the remaining places one at a time, reads the code and writes down an answer. If the evidence is not enough, it writes nothing and leaves the gap open.
3. Another agent looks for evidence that the answer is wrong. Only answers for which none is found are confirmed.

Run with Claude Code (Sonnet), the 2 gaps of the bookshop example cost 0.65–0.97 US dollars in about 3 minutes 20 seconds, and 60 gaps cost 2.43 US dollars in 12 minutes. These values were measured once or twice.

In the bookshop example both gaps were filled. Results can differ a little from run to run. For places that were not filled, [a person can supply the answer](#3-have-a-person-confirm).

| Gap | Answer filled in |
|---|---|
| The screen's `/api` | `/api` of the `api` server |
| The server's DB | `bookshop` schema |

Once these two were decided, the 2 requests from the screen were linked to the server, and 2 server functions were linked to tables. The tool drew the links. The AI only decided which server `/api` is and which schema the DB is.

When a cited code line names a new table in the source or gives an HTTP method and route path, use `--gap GAP_ID` and `--name NAME` with `record.py` to fill the gap with that item. Pair `--gaps-file FILE` with `--dry-run` to validate and count a batch of answers before writing.

## 2. See the result

```bash
uv run scripts/update.py --kb ../team-wiki/kb
uv run scripts/map.py --kb ../team-wiki/kb --status
```

`update.py` draws the map again with the confirmed addresses, puts it into the search and runs the checks. On the bookshop example it shows one `NOT YET` and ends with exit code 0: no relation between words is recorded yet, so that check had nothing to look at. The last line of `--status` looks like this.

```text
relations drawn by tool=16 model=0 person=0, not reviewed 0 | open 0, for a model 0
```

It means the tool drew all 16 links and there are no gaps left (`open`). In your own repositories it is fine if `open` is not 0. Use `--gaps` to see what is left and why.

## 3. Have a person confirm

Which address belongs to which server is often not written in the code. Have someone who knows the answer leave a confirmation.

If the AI left a gap open or chose wrongly, tell the agent the fact. For example: "web's /api is the api server. Check it and fill it in." Then leave a person's confirmation as follows.

First find the number of the row to confirm (the row key).

- If the answer carries `[address reviewed by a model only: bind.web//api]`, the row key is `node:bind.web//api`.
- If the second column (ID) of the evidence table (`근거 명세표`) in the answer has a name starting with `bind.`, put `node:` in front of it.
- For rows that are filled but still `미확인` (unverified), the command below shows them one at a time with their `row_key`. If none are left, no row appears.

```bash
uv run scripts/review.py next --filled --kb ../team-wiki/kb
```

The commands below are run **by a person, directly in a terminal**. If an agent runs the first command, it is blocked. Replace the row key and the reason with your own. The first command asks you to type the row key once more.

```bash
uv run scripts/review.py add --kb ../team-wiki/kb --row-key "node:bind.web//api" --verdict pass --reason "배포 설정에서 확인했다" --by-person
uv run scripts/promote.py "node:bind.web//api" --kb ../team-wiki/kb
```

The reason in the first command is in Korean and means "I checked it in the deployment settings."

If it is wrong, write `refuted` instead of `pass`. Every connection made by that address is then left out of answers at once, and the address becomes a gap again. In that case run `update.py` instead of `promote.py`, which draws the map again.

When the AI session that wrote an item also records its review, `review.py` and `promote.py` say so in one line. Nothing is stopped. If a helper such as `kb-reviewer` gave the verdict, all is well. The line only compares the session numbers that the tools hand over; it is a hint and no evidence of anything. It appears only in wikis of the format `sqldump-5` or `sqldump-6`.

The name of the person who confirmed is not stored. Only the fact that a person confirmed, the reason and the time remain. You can see who did it in the commits of `team-wiki`.

In the following two cases an AI review alone does not confirm the row, so a person's confirmation is required: when two servers can receive the same address equally, and when the chosen server can receive only some of the requests for that address. If the address has a host such as `https://api.example.org`, it is confirmed only if that host is written in the server's settings or a person confirms it.

Pass several row keys to `promote.py`, or use `--all-passed` to promote every eligible row whose latest review passed. `--dry-run` lists eligible and refused rows without writing. If a person refuted a row, the preflight shows the refutation reason before the general review check. Adding parameter signatures preserves existing reviews.

## Independent review and handoff

Send claims and original excerpts to an independent reviewer before promotion. A person can open the Rust review window from an interactive terminal with a display. Use `context-pack` to pass the task and evidence to another session, and record work steps as workflow nodes.

## How much can you trust it

The test results are in the [README](../../i18n/README.en.md#how-far-it-has-been-checked). If a link will be used for an important decision, open the evidence line yourself.

After filling the gaps, commit and push as in [Catch up after changes](update.md#share-with-the-team) so that team members can see them too.

Next: [Ask questions](ask.md)
