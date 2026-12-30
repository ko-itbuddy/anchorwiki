# Text of strangers, limits, and what leaves the computer

- When every output is changed in one place, first list the places where a person decides by what is shown, and test that they still show all of it. <!-- lesson:e8ff0b -->
- In data that goes to others, copy no value that the program made (ids, hashes, numbers, keys): make new ones, and copy only text that a person has seen. <!-- lesson:5b59d6 -->
- Where untrusted text decides the amount of work, cap step counts, depth and length from the start, and assert step counts rather than wall-clock time in tests (`tests/test_slow_files.py`). <!-- lesson:068db4 -->
- In preflight checks such as `promote.py`, test specific person-refutation reasons (`_refused`) before generic non-pass review checks so the original refusal message is preserved. <!-- lesson:eb6821 -->
- Write numeric or time ranges with a hyphen (`15-25`) or words instead of a tilde (`~`), which Markdown can swallow as strikethrough. <!-- lesson:5445ee -->
