# Read the marks on an answer

Each piece of evidence in an answer carries a mark saying who checked it. Checked means that **what is written matches the original it cites as evidence**. It does not check whether the original itself is right, or whether it has reached the running service. Code is read from the branch set with `--branch` when the repository was registered.

| Mark | Meaning | How to use it |
|---|---|---|
| `[confirmed:person]` | A person checked it. The name is not stored; see who it was in the commits of the team repository. | You can trust that it matches the original. |
| `[confirmed:model]` | An AI other than the one that wrote the answer reviewed it and passed it. No person has looked. | If it matters, open the evidence. If reading code is hard, show a developer the file name and line number and ask them to check. |
| `[tool-checked]` | The analysis tool found it in the code. Running it again on the same commit gives the same result. | You can take it that this is what the code says. |
| `[heuristic:미확인]` | Nobody has reviewed it yet ("미확인" means unverified). | Use it only as a clue and check the original. |

A document and the code can say different things and both still be `confirmed`. Ask the person in charge which one is right.

## Marks on links

If an AI decided which server a request (for example `/api`) goes to, links made by the tool carry one more mark too.

| Mark | Meaning | How to use it |
|---|---|---|
| `[address reviewed by a model only: ...]` | Only an AI has checked which server it is. | If it matters, ask a developer to check. |
| `[address not reviewed: ...]` | Nobody has checked yet which server it is. | Use it only as a clue. |

When a person leaves a confirmation, this mark disappears. See [Fill the gaps](fill-gaps.md#3-have-a-person-confirm) for how.

## What is left out of the table

- **Evidence whose original changed:** appears only under "4b. 바뀐 원본" (changed originals).
- **Rows a review found to be wrong:** do not appear in answers. The record remains, so you can see them with the `[refuted]` mark by adding `--include-refuted` to `answer.py`.

## Version marks

The characters after `git:`, `sha:` and `blob:` are numbers that identify which content was read, not dates. `git:` is the commit that was read, `sha:` is the number of the document content, and `blob:` is the number of the file content.
