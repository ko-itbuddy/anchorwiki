---
name: lesson-harvest
description: Recurring lesson candidates. "harvest lessons".
---

# lesson-harvest

1. Export `anc log lessons --kb @work --project <repo> --audit-skills --json` from the intended repository. Keep the JSON in the scope of that log.
2. Summarize recurring candidates by count and skill, with lesson IDs. Inspect reported contradictions and redundancy before asking a human to approve one sentence and its destination.
3. Rerun the read-only report after an approved rewrite and record the context byte delta. Keep project-scoped lessons in their own project.
