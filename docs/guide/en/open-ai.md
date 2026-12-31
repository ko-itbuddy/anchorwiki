# Open an AI tool in the folder of Gungye Wiki

`gye claude`, `gye codex` and `gye agy` open that tool in `~/gungye-wiki`. There are two ways to use Gungye Wiki.

| | How to open it | When to use it |
|---|---|---|
| Collaboration session | `gye claude` / `gye codex` / `gye agy` | You make, change or review a wiki |
| [Plugin](install.md) | Start your AI tool as usual, in the folder you work in | You work on your own code and want to ask a wiki or write something down |

```sh
gye claude                        # opens in ~/gungye-wiki
gye codex backend                 # opens in ~/gungye-wiki and names the wiki backend
gye claude backend --model opus   # further options go to the tool as they are
gye claude -- "review this wiki"  # write -- before a first word that is not an option
gye clone https://example.com/team/wiki.git   # a team wiki into ~/gungye-wiki/wiki, and onto your list
```

- A wiki name is looked up on your list (`gye peers list`) first, else in `~/gungye-wiki/<name>`. The tool always opens in `~/gungye-wiki`, and the session is told which wiki you mean and its `--kb`. A `CLAUDE.md`, `AGENTS.md` or tool setting that lies in the wiki folder is not read as instructions of the session. For a wiki outside `~/gungye-wiki`, the tool may ask for permission before it reads or changes a file there; give it the tool's `--add-dir` then.
- At its start the session is told the names of up to ten wikis on this computer, once, and how many more there are. Only the names on your list go to it, not where the folders are or what is in them.
- To work with a folder of code as well, add the `--add-dir` of the tool, for example `gye claude backend --add-dir ~/code/shop`.
- `CLAUDE.md` and `AGENTS.md` in `~/gungye-wiki` hold the rules. After an update of Gungye Wiki they are brought up to date the next time you open a tool. A file that you changed is not overwritten, you are told. Delete it to have it written again.
- Claude Code gets the skills and guards of Gungye Wiki for that session only. An installed Gungye Wiki plugin is not switched on twice.
- Codex and Antigravity have the skills, the guards and the names of the wikis at the start only with the [plugin](install.md). Without it, you are told the command when the tool opens.
- `gye clone` accepts nothing for you. Whether to trust a repository is still asked of you by `gye trust`.
- The settings files of your tools are not changed.
