# Ask questions

## Ask in everyday language

With the plugin or one-line install, open Claude Code, Codex CLI, Antigravity or Gemini CLI in any project folder and just ask. If you cloned the repository directly, open your agent in the `gungye-wiki` folder.

```text
Which table is an order saved to? The knowledge base (KB) folder is ../team-wiki/kb.
```

If your folder is somewhere else, change the path.

The agent searches the knowledge base first and explains with the evidence it found attached. The confirmation marks are attached only to evidence. Treat any explanation without evidence attached as unverified.

## Ask by date or by who decided

You do not need a word to look for. Ask by when something was written or by who decided it.

```text
Show me what we wrote down last week.
Which decisions changed in December?
Only what the planning team decided, please.
```

When you say "last week", the agent tells you from which day to which day it looked. There are four dates: the day something was written into the wiki, the day it last changed, the day of a decision, and the day it was deleted. Look which one was used, and say so if you meant another.

"Show me what we deleted last week" gives a list of its own: what was deleted, why and when.

Entries without a recorded date or team are left out, and you are told how many.

## Ask with a command

You can find evidence without AI too. In this case you get an evidence table and the original text instead of an explanation in sentences.

```bash
gye answer --kb ../team-wiki/kb "주문하면 어느 테이블에 저장돼?"
```

If a knowledge base lives in the current folder or you set one with `gye default`, you can omit `--kb` and run `gye ask "question"`. From a repository clone without `gye`, run `uv run scripts/answer.py` instead (for `map`/`ddl`, use `uv run --extra map --extra ddl scripts/...`).

The question means "Which table is an order saved to?"

Here is a compact preview of how the output sections appear (`1a`, `1b`, `1c`, `2a`, `4b` and `4d` show up only when relevant):

```text
## 1. 핵심 결과 (DB Query Summary)
- 조회 건수: 근거 사실 4건, 관계 경로 3건
### 1a. 물은 이름의 관계
- order_daily_info ← OrderStore.save [creates] api:OrderStore.java:14
### 1b. 지우거나 바꾸면 깨질 수 있는 곳
- 여기까지만 확인했습니다: … (2-hop → web:OrderPage.tsx:22)
## 2. 근거 명세표 (Provenance Table)
| [tool-checked] | `fn.api/OrderStore.java::save` | `api` | `OrderStore.java:14` | `git:…` | … |
## 4. 원문 발췌 (Verified Excerpts)
### 4b. 바뀐 원본 (recorded vs. current excerpt side by side)
## 5. 미확인 · 주의사항 (Unverified / Drift Notes)
```

Read the result like this. The section names are printed in Korean.

| Section | Content |
|---|---|
| `1. 핵심 결과` (key results) | How many pieces of evidence were found |
| `1a. 물은 이름의 관계` (relations of the name) | Appears when the question has the exact name of a table or function. Lists all first-hop direct relations and shows incoming entry points by screen, API, and job |
| `1b. 지우거나 바꾸면 깨질 수 있는 곳` (what may break) | Follows links across any number of steps to list every screen, API, schedule and queue that removing or changing the item can reach |
| `1c. 값이 비면` (if the value is empty) | Only when you ask about an empty value and give the exact name of the column. See "Ask what becomes of an empty value" below |
| `2. 근거 명세표` (evidence table) | For each piece of evidence, how far it can be trusted, file and line number, commit |
| `2a. 낱말만 겹치는 것` (only shares words) | Appears only together with 1a. Rows that only have words of the question and may be about something else |
| `3. 관계 경로` (relation paths) | What calls, reads and writes what |
| `4. 원문 발췌` (original excerpts) | What is actually written at that place. The text in the block is what the document says, not what Gungye Wiki says |
| `4b. 바뀐 원본` (changed originals) | Evidence whose original changed after it was recorded (omits current text and notes only file, line and kind when unallowed new personal data was added). Appears only when something changed |
| `4d. 확인하지 못한 원본` (could not be checked) | Evidence whose original cannot be opened now, so nobody knows whether it changed. Appears only when there is some |
| `5. 미확인 · 주의사항` (unverified items and cautions) | Things to read with care |

When you ask with an exact name, you can rely on the number of relations.

- `who writes order_daily_info?` lists every writer and says `30개 중 30개` (30 of 30). Ask for readers and callers in the same way.
- The arrow in the list heading shows direction: `order_daily_info ← *` means what the other side does to the table, and `OrderService.place → *` means what this code does to the other side. A relation without direction uses `↔`.
- The name alone lists all relations by kind.
- A table name alone prints a CRUD table with one row per piece of code. `:27` in a cell is the line where the evidence stands. An empty cell means it was read and none was found; `?` means the code could not decide it.
- `order_daily_info 테이블 바꾸면 뭐 봐야 해?` ("what should I look at before I change the table order_daily_info?") lists all code, rules and tickets that are directly linked, and what is linked to the columns and functions in it. Of what is one step further it gives the number of each kind and shows some. They are places to look at because they are linked; nobody has verified that the change affects them.
- The same question also gives `1b`. You may ask `이 함수 지우면 어디가 깨져?` ("what breaks if I remove this function?") too. From a function, an API or a table it follows the links to the last step, however many there are, and lists by repository every screen, API, schedule and queue that it reaches. Each has its distance, the chain that leads to it, and the file and line.
  - The first line says how far it could look. When a repository was not read, a connection is not decided or a linked wiki was not asked, it says `여기까지만 확인했습니다` (checked only up to here) and names them. A repository that is not registered cannot be known.
  - One link in a chain that is unconfirmed (`미확인`), or whose original has changed, makes the whole chain unconfirmed. When a longer chain without such a link exists, that is said.
  - A link that review refuted is not followed. Rules, tickets and documents stand in `1a` only.
- `30개 중 28개, 2개는 원본이 바뀜` means that 28 of 30 hold now and that the original of 2 has changed. `--include-stale` lists those too, marked.
- If the name is an everyday word such as `order`, add its type (`the order table`) or ask with the name alone.

When documents were not stored in full, the answer reports how many. It counts distinct documents even when their names are masked or a filename rule excluded them. The answer also shows the warning from the first copy of a legacy database.

Ask the `impact-report` skill for an impact map and a before/after screen report. `mark_diagram.py` and `mark_screen.py` render the report data as HTML. [Impact report format](../../impact-report-format.md)

## Ask what becomes of an empty value

Pick one column and ask what becomes of its value when it is empty (NULL), or whether it can be empty at all. Write the column as `table.column`.

```bash
gye answer --kb ../team-wiki/kb "what if orders.receiver_name is empty?"
gye answer --kb ../team-wiki/kb "can score.receiver_name be null?"
```

For a column that is asked about for the first time the answer says `아직 따라가지 않습니다` (not followed yet) and gives the command to run. Run it once and ask again. From then on the column is read along each time the wiki is brought up to date.

- "What if it is empty?" lists in order the places that use the value and hand it on. Each says what it does with an empty one (passes it on, puts another value there, leaves the row out and so on), with file, line and commit. When places do different things, that is said. Which one is right is for a person to decide.
- "Can it be empty?" begins with `생길 수 있음` (can come to be), `비는 경우를 찾지 못함` (no way found) or `모름` (unknown). The first two show the lines of code behind it. `모름` gives the first thing that is missing and what to do next. A script judges, not the AI. `비는 경우를 찾지 못함` means that every committed place that names this table was read and decided and none of them empties the value. That is no proof: SQL whose names are put together, or an ORM model that does not name its table, may stay unseen. To be sure, run the query that comes with the answer on your database. When one place is left that no tool could decide, such as a shell script, a migration or SQL from a variable, it says `모름` and names the file and the line. Test code and documents are not looked at. `생길 수 있음` holds under the condition that is printed right below it.
- One thing that could not be checked makes it `모름`. Only SQL that stands in the code as text is judged. A place where no statement can be seen, as with JPA, gives `모름`.
- The verdict holds for the code of the commits in the answer. Older rows, values changed by hand and repositories that are not registered are not covered.
- You also get a query that counts such rows, and the order in which to repair them. A person runs both. Gungye Wiki connects to no database.

## Ask several wikis at once

When you do not know which wiki has the answer, say "ask all my wikis". As a command:

```bash
gye answer --kb examples/shop/kb --kb examples/town-library/kb "How long can I ask for a refund?"
```

With `--every-kb` in place of `--kb` it asks every wiki on your list (`peers.py list`). Each wiki answers in a section of its own, and each piece of evidence has the name of its wiki. A wiki that could not be read is named with the reason; that does not mean that it has no answer. When content of a wiki that is not public is in the answer, the answer says so at its beginning. Nothing of one wiki is stored in another.

## See from screen to table at once

If you know a function name, you can see which tables that function reaches. This is the result of running it on the bookshop example after finishing [Fill the gaps](fill-gaps.md).

```bash
gye ddl --kb ../team-wiki/kb --touched-by "placeOrder"
```

```text
creates table.api/bookshop/orders
  fn.web/src/api.ts::placeOrder -requests-> route.api/POST /api/orders  [tool-checked] web:src/api.ts:10
  route.api/POST /api/orders -routes-> fn.api/src/main/java/bookshop/OrderController.java::OrderController.create  [tool-checked] api:src/main/java/bookshop/OrderController.java:18
  fn.api/src/main/java/bookshop/OrderController.java::OrderController.create -calls-> fn.api/src/main/java/bookshop/OrderStore.java::OrderStore.save  [tool-checked] api:src/main/java/bookshop/OrderController.java:20
  fn.api/src/main/java/bookshop/OrderStore.java::OrderStore.save -creates-> table.api/bookshop/orders  [tool-checked] api:src/main/java/bookshop/OrderStore.java:14
```

The screen's `placeOrder` adds rows to the `orders` table (`creates`). Each line ends with the location of its evidence. `fn.` is a function, `route.` is an API the server receives, and `table.` is a table. If several functions have the same name, give the value from the second column (ID) of the answer's evidence table (`fn.web/src/api.ts::placeOrder`) instead of the name.

The title of a design screen works in place of a function name (`--touched-by "Order detail"`). The path then starts at the code that draws that screen and shows design, screen code, API and table in one line. When no code is linked to the screen, it says so.

## Check that there is none

Search one name or value to the end through all registered originals. The command is `gye search_originals --kb <wiki> "<name or value>"`.

The places found are split into those the wiki already points at and those it does not know yet, with the number of files read in each source and the files that could not be read. In each source the search first has to find words that a row of the wiki points at. If it does not, the way of searching is wrong and the command ends with `FAIL`. It does not say "there is none" while something was not read or a source has no row to check with.

## Short answers, fast search and wide topics

By default, an answer shows the top 5 excerpts first and lists up to 20 rows. Add `--all-rows` to see every row. To cap the size sent to an AI agent and save tokens, pass `--max-bytes 4000`. The minimum is `3000` bytes, and it cannot be combined with `--format json` because JSON output is never truncated.

```bash
gye query --kb ../team-wiki/kb --quick "환불"
```

- `--quick`: uses the words in the question and the wiki's word tables to return matching places quickly.
- `--global`: on a wiki where `grouper` is configured in `kb.toml` and groups are calculated, `gye query --kb <dir> --global "환불"` also searches calculated clusters for wide topics. Details are in [Detailed settings and specifications][reference-넓은-주제로-찾기] (Korean).
- **Category & exclusion filters (0.9.1):** narrow searches with `--category` / `--only` (`code`, `doc`, `db`, `design`, `ticket`, `decision`, `log`) and drop noisy scopes with `--exclude-category` or `--exclude-source`. Works with `--quick`, `--global`, and multi-KB queries (KBs lacking a category are skipped cleanly with 0 matches instead of failing).

```sh
gye query --kb ../team-wiki/kb --category code,decision --exclude-category log "환불"
```

- **Reading candidate files (`gye pick`):** when you ask where every part of a job lives and want the candidate list checked, the `ask` skill gathers up to 35 candidate files from two read-only `SELECT` queries, runs `gye pick` to hand shortened code to readers, and lists the files that perform part of the job. The list is marked `[heuristic]` as an unreviewed AI reading and writes nothing to the wiki.

## Read several places and work with partial access

Repeat `--place` to read multiple excerpts in one call, for example `gye answer --place source:path:10-20 --place source:path:35-42`. With `--sync manual --offline`, read branches that have already been fetched. Answers cite reachable evidence and identify unreachable originals, refuted quotations and stale commit SHAs. Search accepts words registered for groups, distinguishes superseded decisions and prioritizes matching guides.

## Things to know

- **A question with no answer still returns content close to it.** If you ask the shop example about a "coupon expiry policy" (`"쿠폰 유효기간 정책"`), which it does not have, you get several pieces of evidence about coupons and refunds. Check whether the answer is really in the original excerpts, and if they are hard to read, ask a developer.
- **No evidence does not mean that the feature does not exist.** It may not be registered yet, or may not have been readable.
- **Asking with short words sometimes finds more.** If what you want does not come up, ask again with words likely to be in the documents or code.
- **All registered repositories must be on your computer.** This is because it checks whether the originals have changed before answering ([joining](start-a-team-kb.md#join-an-existing-team-knowledge-base)). If it cannot reach a remote repository, it stops without answering (exit code 4).

Next: [Catch up after changes](update.md)

[reference-넓은-주제로-찾기]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#넓은-주제로-찾기
