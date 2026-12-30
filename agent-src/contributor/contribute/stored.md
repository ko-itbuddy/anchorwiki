# Changing what is stored or indexed

- When you change how rows are stored, keep one test that takes every kind of row that can have evidence, a review or times through the store; the example wikis do not hold every kind. <!-- lesson:091a5d -->
- When you change what is stored or indexed, run `uv run scripts/eval.py --kb <folder>` before and after, and do not push when fewer answers are right. <!-- lesson:b46eaf -->
- When something you added made answers worse, take it out or repair it there; do not hide it by changing another part, such as the ranking. <!-- lesson:719085 -->
- Before a large replacement, measure on real records how much it gains, and leave it when that is little. <!-- lesson:44d41b -->
- Before a shared wiki is pushed, register its sources by a place relative to the wiki, and check in a fresh clone that the search finds them. <!-- lesson:557f62 -->
- In domain helpers that read row attributes (such as `attrs_of`), handle both missing `attrs_json` keys on normalized `sqldump-6` rows (`row.get("attrs_json")`) and in-memory `Mapping` values. <!-- lesson:15111f -->
- When writing a reader for a new storage format, list everything the old reader refused, plant each case in the real shape of the new format, and verify that the refusal message and file stay the same. <!-- lesson:6c9323 -->
- Never set `git merge=union` on files whose lines can be deleted or renamed; test a merge where one side deletes or renames a line while the other adds beside it. <!-- lesson:54b0a1 -->
