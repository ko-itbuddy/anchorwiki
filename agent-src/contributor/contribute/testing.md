# Choosing and running tests

- Run a test set only on a tree that nobody edits meanwhile, or on a `git archive` copy of the commit. <!-- lesson:af1c82 -->
- Name each result folder after the commit that was tested, and before you repair a failure check that it comes from the current commit. <!-- lesson:73cc16 -->
- When a change writes into the home folder, run the related tests with `HOME` set to an empty folder and look at what appeared there. <!-- lesson:042273 -->
- In a test of something that can happen more than once, collect all that the command made and check all of it, not the last one. <!-- lesson:beaf5f -->
- When a test or a log names a caller by the innermost stack frame, skip the shared query helpers, and run that test after you move code behind a helper. <!-- lesson:9eada6 -->
- Take a language server as ready only when it answers about a file that was never opened, and run a test that fails now and then many times, alone and side by side, until the answer is always the same. <!-- lesson:23ccee -->
- While tests cannot be run, try by hand in a throwaway wiki: a new command from start to end, and `init.py` with one `record.py` on every joined base before anybody branches from it. <!-- lesson:0a492a --><!-- lesson:5151de -->

## Maintainers

- Run tests on the project's own Linux and Windows computers or on GitHub, not on the Mac that the work is written on, apart from the macOS check before a release; use GitHub's Windows runners for the whole tests only while our own computers are off. <!-- lesson:10e874 --><!-- lesson:12b556 -->
- Before reading red tests on a Linux clone as faults, give it a local `main` branch, a non-bundle `origin`, and `~/.local/bin` on `PATH`, and run the same files on the join without your change. <!-- lesson:6118d9 -->
