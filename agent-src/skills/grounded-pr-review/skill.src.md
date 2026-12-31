---
name: grounded-pr-review
description: Evidence for PRs. "review with citations".
---

# grounded-pr-review

Put command arguments such as names and IDs in single quotes. An argument with a straight or curly single quote or a line break never goes into a command: show it to the user for review.

1. Pin the PR head and base. Compare the change with the acceptance criteria and preserve a citation for each finding.
2. Read `uv run scripts/answer.py --kb <dir> --max-bytes 3800 '<question>'`. Save the same query with `--format json` in place of `--max-bytes 3800` to an AnswerPacket file.
3. Write the findings with file, line, commit and confidence. Validate the draft with `uv run scripts/answer.py --validate-file <draft.md> --against <packet.json>`. Record the exit code and fix errors before posting.
4. Keep unsupported claims unconfirmed. State the exact tested head and the checks you ran.
