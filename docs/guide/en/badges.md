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

## Marks that say whether it fits your question

The marks above say whether what is written matches the original. The marks below tell you to doubt whether it is **about your question** at all.

| Mark | Meaning | How to use it |
|---|---|---|
| `이 지식 베이스에 없는 낱말: ...` (not in this knowledge base, above the table) | A name in your question stands nowhere in the knowledge base. | The rows below are no answer about that name. Check its spelling too. |
| `질문의 낱말 가운데 위키 어디에도 없는 것: ...` (words that stand nowhere, above the table) | A word of your question that is no name stands nowhere in the knowledge base. | The rows below may still answer. Check in the originals what that word is about. |
| `[맞는 낱말: 환불, 기간]` (holds these words) | It holds these words of your question. Words that are not listed are missing. | See whether the name you asked about is missing. Without the name of the company, it may not be about that company. |
| `[weak: 질문의 일부만 맞음. 환불 있음]` (fits only in part) | It holds only a small part of the words of your question. Sometimes it does not say which. | It may be the answer or about something else. Read whether the original answers your question. |
| `답이 아닌 단서` (part 6, leads) | Rows found only through everyday words that nobody has reviewed yet. They are not part of the answer or its counts, except a row marked `위의 표에도 있음` (also in the table above). | First check in the original whether it is about your question. |
| `[undecided: 아직 정해지지 않음]` | It is recorded, but not decided yet. | Do not use it as a rule; ask the person in charge. |
| `[무슨 관계인지 정해지지 않음]` (what relation it is was never said) | Somebody linked the two as "related" and gave no reason. | Do not use it as confirmed evidence. When you learn what relation it is, record that one. |

A row without these marks may still not be the answer. Always read whether the cited original answers your question.

## Marks on decisions

| Mark | Meaning | How to use it |
|---|---|---|
| `[valid since ...]` | Decided on that date and in force now. | Look at the review mark above as well. |
| `[replaced by ...]` | An old decision that a newer one replaced. | Go to the newer decision named in the mark. |
| `[conflicts with ...]` | It contradicts another decision on the same subject. | Ask the person in charge which one is right. |
| `what holds now is not certain` | Something is wrong with the newer decision, so nobody can tell what holds now. | Ask the person in charge. |
| `[state not recorded]` | A record that does not say whether it was decided. | Do not take it as decided; check the original. |

## What is left out of the table

- **Evidence whose original changed:** appears only under "4b. 바뀐 원본" (changed originals).
- **Evidence whose original could not be checked:** appears only under "4d. 확인하지 못한 원본" (could not be checked).
- **Rows a review found to be wrong:** do not appear in answers. The record remains, so you can see them with the `[refuted]` mark by adding `--include-refuted` to `answer.py`.

## Version marks

The characters after `git:`, `sha:` and `blob:` are numbers that identify which content was read, not dates. `git:` is the commit that was read, `sha:` is the number of the document content, and `blob:` is the number of the file content.

There are two dates. The one beside the number is **when the cited original last changed**. `위키에 ... 기록` (written into the wiki) after the summary is **when the row was written into the knowledge base**. It ends in `커밋` (committed) when only the date of the commit is known. A recent row can cite an old original. `또는 그 이전` (or earlier) means that it may really be older.
