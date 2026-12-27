# Link a row when you write it

A row that is only written may not come up when someone asks in their own words. So a person or an AI who writes a new item gives three things with it. If one is missing, nothing is stored and what to add is printed (exit `2`). A line that fills a gap (`--gap`) and items that a program reads in are not asked.

In the wiki made in [Start a team wiki](start-a-team-kb.md) a row is written like this.

```bash
uv run scripts/record.py node --kb ../team-wiki/kb --json '{"id": "rule.cancel-before-shipping", "type": "policy_rule", "label": "Cancel before shipping", "summary": "An order can be cancelled only until it is shipped.", "attrs_json": {"doc_id": "orders.md"}, "origin": "agent", "confidence": "heuristic"}' --evidence 'rules:orders.md:취소' --alone 'the first item, nothing to link to yet' --say 'call off; withdraw a purchase' --ask 'can an order that is already shipped still be cancelled?'
```

- **Neighbour**: `--to` or `--from`. Nothing to link to: `--alone 'because ...'`.
- **Everyday words**: `--say`. They count in the order of an answer after a review passed them; before that the row is only shown as a lead. Another than the writer reviews them: `words.py --review`, `--judge`.
- **Question**: `--ask`. It is asked as soon as the row is stored, by the search of `query.py`. A question that only repeats the name is refused.

## Three results of the question

| Exit code | Meaning | What to do |
|---|---|---|
| `0` | The new row comes first. | Nothing. |
| `7` | It comes first once a review has passed its everyday words. | Run the printed `words.py --review`, give that to the reviewer (`kb-reviewer`), store the verdicts with `words.py --judge`. That asks the question again. |
| `6` | Another row comes first even then. A new row is not stored. | It is named, with the words of the question that stand nowhere in the new row. Write them into the name or summary and run the same call again. |

At `0` and `7` what was written stays. An AI that wrote the row finishes the review too, and never judges its own words.

## Types that only keep records

Where another program writes one row for each request or event and reads it back by id or with `--where`, the three are not needed: nobody asks for such a row in everyday words. Say so in `types.toml` of your own pack.

```toml
[types.request_record]
label_ko = "request record"
looked_up_by_fields = true
fields = { requester = "text?" }
```

Rows of this type are stored without the three, and `check` does not count them as not linked. They need evidence like any row. The default is `false`; do not use it for facts that a person has to find by asking.

## When an older row uses the same words

Both are shown and nothing is stored. Choose one.

| Choice | Option | What happens |
|---|---|---|
| The same thing | `--merge-into <old id>` | The new row is not stored. The old one gets the words, evidence and question. |
| The new one replaces the old | `--replaces <old id>` | For decisions (`decision`) only. |
| Both are needed | `--reason 'one sentence on how they differ'` | Both stay. |

## What is kept and counted

- Questions are kept in `questions.jsonl` in the KB folder, one on a line. Commit it with the rows. A `.gitattributes` line is made with it the first time, so a clone that pulls by itself leaves that one commit for you to pull. `eval.py` asks them as they are.
- A new write asks the kept questions that share a word with it again (20 at most) and says which lost their place.
- `check.py` counts the items that wait only for a review apart.
- `check.py` always says how many items are not linked. Items taken over by `import_items.py` are counted too.
- A line of `record.py many` takes `"say"`, `"ask"`, `"alone"` and `"reason"`. A relation given as an `edge` line counts as a neighbour. If one line lacks something, no line is stored.
- This is for new items. An item that is stored already is written again as before, with a note of what it lacks.

Rows that a program drew from code, and passages of documents that were read in bulk, are never asked.

## Exit codes of record.py

`0` stored. `1` nothing stored (refused, or the choice above is missing). `2` nothing stored: the call is wrong, or a new item lacks a neighbour, everyday words or a question. `6` another row came first: a new item is not stored, a stored one stays. `7` stored, and first once the words are reviewed.
