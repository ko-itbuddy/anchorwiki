---
name: newcomer-trial
description: Let somebody who knows only the README and the guide install, use and upgrade AnchorWiki on a copy. For its maintainers only.
disable-model-invocation: true
---

# newcomer-trial

For the AnchorWiki repository itself, before a release and when the README, the guide or the upgrade changes. Such a trial showed that every tool call was blocked as soon as the agent went into another folder; no test had.

1. **Copy.** Clone the commit into a new temporary folder. Give the trial its own settings with `KAG_CONFIG_DIR` in that folder, so that nothing accepted on this computer hides a question a newcomer would get. Never use a real knowledge base.
2. **Two or three people**, each a fresh agent with nothing but this:
   - *New user:* "Here is a README. Set up a knowledge base for the example shop, ask it two things, record one fact and share it with your team." The remote is an empty repository behind `git daemon --listen=127.0.0.1 --enable=receive-pack`: with a folder as the remote the next command asked to trust it, which no team with a server sees. The guide lets an agent record, so a third fresh agent gets that sentence and the skills of the clone.
   - *Upgrader:* a knowledge base made with the last release and with changes of a teammate in it, and the upgrade part of `CHANGELOG.md`. Give it hand-written rows in more than one language: plain samples got through the upgrade, a team with hand-written Java rows got stuck.
   - *Contributor*, when a page on contributing changes: "I want to try issue N" and `docs/contributing/first-contribution.md`. It has to find the branch from the milestone by itself. It ends at `READY` and pushes nothing.
3. **Rules for them.** They read only what the README and the guide link to, not the source and not `docs/design.md`: whoever looks into the source gets past a missing sentence without noticing. They do not repair anything. At each stop they note the page and the line, what they expected, what came, and what they tried.
4. **Questions only a person may answer** (trusting a folder, confirming as a person): the trial stops there and notes the message. An agent must not answer in the user's place.
5. **Afterwards** repeat each stop yourself. Then change the message or the command if you can, and the page only if you cannot: a better message also helps those who do not read the page. Give the corrected page to another fresh agent, since the first one now knows the way.

Done means: a fresh agent reached the end of each way without a stop that is not intended. Report the stops, what was changed for each, and what stays.

It stops when a step would push outside the temporary folder, change settings of the user or need a real account.
