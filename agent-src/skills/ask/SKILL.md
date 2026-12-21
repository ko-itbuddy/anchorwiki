---
name: ask
description: Answer any question about the KB sources with real evidence citations (max 3 reflection rounds).
---

# ask

Standard KB paths: `kb/` (user KB), `examples/shop/kb` (shop code + docs), `examples/town-library/kb` (policy regulations).

1. If the fetch stamp is older than 30 minutes (or a command exits `4`), run `uv run scripts/fetch.py --kb <dir>`.
2. If dumps changed, run `uv run scripts/build.py --kb <dir>`.
3. Run `uv run scripts/query.py --kb <dir> "<question>"` (default plan: `Seed -> Expand(2) -> Chunks -> Source(5) -> Output`).
4. If evidence is incomplete, write a logical-form JSON plan and run `uv run scripts/query.py --kb <dir> --plan <plan.json>` (at most 3 total rounds).
5. Answer the user in plain Korean, citing every formatted evidence locator (`path:line@sha`, `effective_from`, etc.). Clearly distinguish `confirmed` from `heuristic` (`미확인`), and mark unsupported parts as `미확인`.

## Logical-form operators (`--plan`)

Budget defaults: max 12 steps, 200 rows. Operators: `Seed{text,types?,limit}`, `Expand{var,rel?,dir,depth<=2}`, `Path{a,b,max<=4}` (`a`/`b`: var or literal node ID), `Chunks{var}`, `Filter{var,field,op,value}`, `Sort{var,field,desc?}`, `Count{var,by?}`, `Source{var,context}`, `Drift{var}`, `Output{vars:[...]}`.

```json
{
  "question": "환불 가능 기간 검사 위치",
  "steps": [
    {"op": "Seed", "args": {"text": "환불 가능 기간", "limit": 5}, "out": "s1"},
    {"op": "Path", "args": {"a": "fn.refunds.check_refund_window", "b": "rule.refund_window", "max": 4}, "out": "p"},
    {"op": "Source", "args": {"var": "s1", "context": 5}, "out": "src"},
    {"op": "Drift", "args": {"var": "s1"}, "out": "dr"},
    {"op": "Output", "args": {"vars": ["s1", "p", "src", "dr"]}, "out": "out"}
  ]
}
```
