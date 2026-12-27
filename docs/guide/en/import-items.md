# Take over a knowledge base of another tool

Items and relations that you keep in another tool come over in one JSON file. No AI takes part. Every tool stores them in its own way, so turning them into the format below is up to you.

The knowledge base and the code repository have to be registered first; see [Connect repositories and draw the map](connect-repositories.md). The example is a made-up shop whose repository `../shop` is registered under the name `shop`.

## 1. Write the file

The repository holds `pay.py`.

```python
def total(prices):
    return sum(prices)


def charge(order):
    amount = total(order.prices)
    return amount
```

`old-wiki.json` looks like this.

```json
{
  "format": 1,
  "tool": "old-wiki",
  "names": {
    "kinds": {"method": "function", "db_table": "table"},
    "relations": {"invokes": "calls"},
    "repositories": {"shop-api": "shop"},
    "values": {"db": "database"}
  },
  "items": [
    {"ref": "m1", "kind": "method", "name": "total", "signature": ["prices"], "summary": "adds the prices up",
     "repository": "shop-api", "file": "pay.py", "line": 1, "passage": "def total(prices):\n    return sum(prices)",
     "review": {"by": "backend lead", "on": "2026-11-02", "verdict": "pass", "reason": "read the function",
                "saw": "def total(prices):\n    return sum(prices)"}},
    {"ref": "m2", "kind": "method", "name": "charge",
     "repository": "shop-api", "file": "pay.py", "line": 5, "passage": "def charge(order):\n    amount = total(order.prices)",
     "review": {"verdict": "pass"}},
    {"ref": "t1", "kind": "db_table", "name": "orders", "values": {"db": "shop", "schema": "shop"}}
  ],
  "relations": [
    {"from": "m2", "kind": "invokes", "to": "m1",
     "repository": "shop-api", "file": "pay.py", "line": 6, "passage": "    amount = total(order.prices)"},
    {"from": "m2", "kind": "reads", "to": "t1"}
  ]
}
```

| Field | Meaning |
|---|---|
| `tool` | The name of the other tool. Answers show it beside a relation that came over, as `[옮겨 옴: old-wiki]` (imported). |
| `names` | Their name = the name here. `kinds` are types, `relations` relations, `repositories` registered sources, `values` the fields inside `values`. Leave out what is the same. |
| `ref` | What this file calls the item. `from` and `to` of a relation point at it. |
| `repository`, `file`, `line`, `passage` | The place of the code it rests on, and these lines letter by letter. For a function, give the whole of it. Leave out all four when no line of code shows the item. |
| `signature` | The types of the parameters. They tell functions of one name apart. |
| `values` | What the type asks for. A table needs `database` and `schema`. |
| `review` | Who checked it (`by`), the day (`on`), the verdict (`pass`, `refuted`, `unresolved`), the `reason`, and the lines that were looked at (`saw`). Write a role in `by`, not a person's name. |

`names` can also be a TOML file of its own with `[kinds]`, `[relations]`, `[repositories]` and `[values]`, given with `--names <file>`.

An item or a relation without a line of code cites its own place in this file. So commit the file in a registered repository, and push it when that has a remote.

## 2. Try it

```bash
uv run scripts/import_items.py ../shop/old-wiki.json --kb ../team-wiki/kb
```

Nothing is stored. You see the counts and the reasons.

```text
a trial: nothing was written
new: 3 item(s), 2 relation(s); of these 2 only in the imported list
there already: 0 item(s), 0 relation(s)
not taken over: 0
reviews in the file: 2 = 1 that hold and are not taken + 1 that do not hold + 0 not used
reviews that do not hold: 1
  line 15: method charge: its review lacks by, on, reason, saw
whole reviews in the file: 1 by backend lead; not taken, so nothing is confirmed. A person can take them in a terminal: uv run scripts/import_items.py ../shop/old-wiki.json --apply --with-reviews --kb ../team-wiki/kb
```

The line numbers are those of `old-wiki.json`. Of many reasons only the first 20 are shown; `--all` shows each.

## 3. Store it

```bash
uv run scripts/import_items.py ../shop/old-wiki.json --apply --kb ../team-wiki/kb
uv run scripts/build.py --kb ../team-wiki/kb
```

Exactly what the trial counted is stored, all at once. The same file a second time adds nothing, and an item that is there already is not changed. All of it is `미확인` (unconfirmed).

Tables, routes, schemas, databases, and columns with the same identity fields (`database`/`schema`/name or `method`/`path`) reuse the exact ID drawn by `map.py`—relations attach to the existing tool node without overwriting it. If an earlier import already created a duplicate, record the relation on the map node with `record.py` and remove the old duplicate with `delete.py --apply`.

## 4. Take the reviews of the file

To take what was checked over there as confirmed here, run this yourself in a terminal.

```bash
uv run scripts/import_items.py ../shop/old-wiki.json --apply --with-reviews --kb ../team-wiki/kb
```

It shows how many reviews there are, who gave them, and the rows that become confirmed with the file and lines they cite, and asks once. Of many rows it shows the first 20 and how many are left; `--all` shows each. Only `y` stores them. An AI cannot run this command. It also works after step 3, for items that have not changed since.

## What becomes confirmed

- Only what step 4 took. The `review` needs all five fields, and its `saw` has to be the same as the code of today. Everything else stays unconfirmed.
- Every review of the file is counted: `reviews in the file` = those taken (without step 4: those that hold) + those that do not hold + those not used. The last two are listed with why; `--all` names each line.
- A row that reading the code stored takes no review: it is `already certain from the code`. A row that has a review or is confirmed here keeps what it has.
- An unconfirmed row that is there already, from an earlier import or written by hand, takes the review in step 4 when it says what the file says and cites the very lines of `saw`. The row itself is not changed.
- No AI can confirm a function call that came over by reviewing it. When `map.py` finds the same call in the code, it becomes one that the tool found. Otherwise a person confirms it.
- An item without a line of code says `only in the imported list` in its summary and always stays unconfirmed.
- A function call is confirmed only when the line it cites shows that call.
- A function or class in a language that this tool has no parser for stays unconfirmed: nobody can say whether the lines are its own.

## What is not taken over

- An item whose code is gone from the file. When its lines only moved, it gets the new line numbers.
- An item whose lines are not those of that function or class, and a call that cites a line outside of its caller
- An item whose lines stand in several places, so that nobody knows which one is meant
- Functions of one name that `signature` does not tell apart
- A type or relation that this wiki does not have, and a relation with an item that was not taken over
- An item that was deleted in this wiki
