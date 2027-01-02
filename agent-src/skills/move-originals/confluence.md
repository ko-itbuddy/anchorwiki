# Confluence

Our connector signs in for reading only: it cannot upload. git-annex is not used.

1. The user creates the page, or attaches the files to one, and gives its address.
2. Register it with the skill `confluence-read`, and read it in.
3. For each row of step 1 of the move: add the new place to the row through the skill `record` (`--evidence '<source>:<page>'`). Check that the page says what the row says; what it does not say is not cited there.
4. Open the uploaded files on the page with the user and let them say that they are complete.
5. Only after that and their yes, take the local file away: `git -C <repo> rm '<file>'` in a repository, otherwise the trash of the computer. Then `uv run scripts/update.py --kb <dir>`.
6. The old place of a row is now gone: drop it with `record.py ... --instead-of SEQ` (`record.py show --row '<key>'` prints the numbers). Then `check.py` and a question that has to cite the page.
