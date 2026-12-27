# Merging and pushing

- Put tasks that do not overlap on one PR branch as separate commits, pass the chosen tests first and push once; while its checks run, push nothing and gather the repairs. Send only an urgent repair of a guard or a hook by itself. <!-- lesson:17d7be --><!-- lesson:c03919 -->
- After a merge or a move, and before the wide tests, find the names that tests give as text, such as in `mock.patch("...")`, and that are gone. <!-- lesson:3cd86c -->

## Maintainers

- Before you merge somebody else's pull request, run every check of the push on its commits (author, private words in messages and in diffs, audit), so that all exceptions are asked for at once. <!-- lesson:66fcc2 -->
- Merge a PR when GitHub's checks are green, run the Windows tests after the merge and repair forward, and go on with other work while checks run. <!-- lesson:10e874 -->
