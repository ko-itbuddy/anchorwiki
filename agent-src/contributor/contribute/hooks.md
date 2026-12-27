# Hooks, guards, and steps that ask a person

- Ask a person only for publishing, deleting and trust: before you add any other step that calls one, or ask a user to run a command in a terminal, try in a throwaway folder a way in which the AI finishes it without faking the person's yes. <!-- lesson:844cf7 --><!-- lesson:11f651 -->
- When you change the code that writes hook command lines, put no condition on an environment variable into a helper that also writes guard lines, and compare the new `hooks/hooks.json` with the old one: only the intended events differ. <!-- lesson:849dab --><!-- lesson:31a7ca -->
- Put a new settings file that only a person turns on into `_LISTS` of both `guard.py` and `plugin_guard.py`, and run `tests/test_guards_agree.py`. <!-- lesson:a76084 -->

## Maintainers

- Merge a change to `hooks/`, `agent-src/hooks/` or `kagkit/adapters/projection/` only after another maintainer has read it, also when every check is green. <!-- lesson:31a7ca --><!-- lesson:849dab -->
