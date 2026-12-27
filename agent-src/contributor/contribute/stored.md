# Changing what is stored or indexed

- When you change how rows are stored, keep one test that takes every kind of row that can have evidence, a review or times through the store; the example wikis do not hold every kind. <!-- lesson:091a5d -->
- When you change what is stored or indexed, run `uv run scripts/eval.py --kb <folder>` before and after, and do not push when fewer answers are right. <!-- lesson:b46eaf -->
- When something you added made answers worse, take it out or repair it there; do not hide it by changing another part, such as the ranking. <!-- lesson:719085 -->
- Before a large replacement, measure on real records how much it gains, and leave it when that is little. <!-- lesson:44d41b -->
- Before a shared wiki is pushed, register its sources by a place relative to the wiki, and check in a fresh clone that the search finds them. <!-- lesson:557f62 -->
