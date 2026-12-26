# Open an AI tool in the folder of AnchorWiki

`anc claude`, `anc codex` and `anc agy` open that tool in `~/anchorwiki`. There are two ways to use AnchorWiki.

| | How to open it | When to use it |
|---|---|---|
| Collaboration session | `anc claude` / `anc codex` / `anc agy` | You make, change or review a wiki |
| [Plugin](install.md) | Start your AI tool as usual, in the folder you work in | You work on your own code and want to ask a wiki or write something down |

```sh
anc claude                        # opens in ~/anchorwiki
anc codex backend                 # opens in the folder of the wiki backend
anc claude backend --model opus   # further options go to the tool as they are
anc claude -- "review this wiki"  # write -- before a first word that is not an option
anc clone https://example.com/team/wiki.git   # a team wiki into ~/anchorwiki/wiki, and onto your list
```

- A wiki name is looked up on your list (`anc peers list`) first, else `~/anchorwiki/<name>` is opened.
- At its start the session is told the names of up to ten wikis on this computer, once, and how many more there are. Only the names on your list go to it, not where the folders are or what is in them.
- To work with a folder of code as well, add the `--add-dir` of the tool, for example `anc claude backend --add-dir ~/code/shop`.
- `CLAUDE.md` and `AGENTS.md` in `~/anchorwiki` hold the rules. After an update of AnchorWiki they are brought up to date the next time you open a tool. A file that you changed is not overwritten, you are told. Delete it to have it written again.
- Claude Code gets the skills and guards of AnchorWiki for that session only. An installed AnchorWiki plugin is not switched on twice.
- Codex and Antigravity have the skills, the guards and the names of the wikis at the start only with the [plugin](install.md). Without it, you are told the command when the tool opens.
- `anc clone` accepts nothing for you. Whether to trust a repository is still asked of you by `anc trust`.
- The settings files of your tools are not changed.
