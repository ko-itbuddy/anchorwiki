# Hooks, guards, and steps that ask a person

- Ask a person only for publishing, deleting and trust: before you add any other step that calls one, or ask a user to run a command in a terminal, try in a throwaway folder a way in which the AI finishes it without faking the person's yes. <!-- lesson:844cf7 --><!-- lesson:11f651 -->
- When you change the code that writes hook command lines, put no condition on an environment variable into a helper that also writes guard lines, and compare the new `hooks/hooks.json` with the old one: only the intended events differ. <!-- lesson:849dab --><!-- lesson:31a7ca -->
- Put a new settings file that only a person turns on into `_LISTS` of both `guard.py` and `plugin_guard.py`, and run `tests/test_guards_agree.py`. <!-- lesson:a76084 -->
- Import every module chain lazy-loaded by a hook under `python3 -S` (without `site-packages`) to verify zero third-party dependencies when Windows re-executes hooks under `sys._base_executable`. <!-- lesson:5ac8e6 -->
- Edit files that mention trust commands with the editor tool rather than shell heredocs (which the guard scans as commands); if you run a helper script, check `git diff` before committing and use `.venv/bin/python` rather than macOS system `python3` when `tomllib` is needed. <!-- lesson:d4545b --><!-- lesson:840b66 -->
- Read terminal answers from a person through `answered()` in `scripts/_terminal.py`, never raw `sys.stdin`, and test broken bytes and Hangul jamo from an input method. <!-- lesson:81c402 -->
- In a hook that guards your own session, add the new function to the imported module first and its callers after it, so that the running hook never calls a name that is missing. <!-- lesson:156dcd -->
- In notes and here-documents sent through the shell, describe the approval step for a wiki in plain words and leave out the name of its script: the guard reads the text as a command. <!-- lesson:9292d8 -->
- Before you repair a finding about a guard, see in a run which function handles the refused line, and change that one. <!-- lesson:5b2f6e -->
- A guard that normalises its input judges the text as written and the normalised text, so that a change can only refuse more. Compare the old and the new verdicts over the same commands. <!-- lesson:014486 -->
- A guard leaves text out of its judgement only for one exact shape of the whole command. Test shapes that the shell reads differently from the guard, and confirm them in a real shell with a harmless marker. <!-- lesson:7c9a95 -->

## Maintainers

- Merge a change to `hooks/`, `agent-src/hooks/` or `gungye_wiki/adapters/projection/` only after another maintainer has read it, also when every check is green. <!-- lesson:31a7ca --><!-- lesson:849dab -->
