#!/usr/bin/env python3
"""Puts every issue of AnchorWiki on the board and sets its column from the facts on GitHub.

The issue is the truth (assignee, pull request, closed), the board is only calculated: a card moved by hand goes back.
`.github/workflows/board.yml` starts it. Two logins, so that neither can do everything: GH_TOKEN reads the repository and
assigns, BOARD_TOKEN may only change boards. Without BOARD_TOKEN the login of GH_TOKEN or of `gh` does both.
Prints only what it changed. Exit 0 = done, 1 = GitHub did not answer as expected.

  python3 -I .github/board/sync_board.py [--dry-run]
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

OWNER, REPO, BOARD = "ko-itbuddy", "anchorwiki", 7
AGENDA = "release"  # label of the pinned issue of a version: a list, not a piece of work
TODO, DOING, CHECK, MERGED, DONE = "할 일", "하는 중", "확인 중", "합침", "끝"
TEAM = {"OWNER", "MEMBER", "COLLABORATOR"}
TAKE = re.compile(r"^\s*(제가\s*(할게요|하겠습니다|맡을게요|맡겠습니다)|I(?:'ll| will) take (?:this|it))", re.I)
DROP = re.compile(r"^\s*(그만할게요|내려놓을게요|I(?:'m| am) (?:dropping|giving up) this)", re.I)
CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d+)", re.I)
# A bare number counts only where the template asks for it: behind "- " in the part "이슈 / Issue", or as "Refs #1".
REFERS = re.compile(r"(?:\b(?:refs?|part of|for)\s*:?\s+|^\s*-\s*)#(\d+)", re.I | re.M)

ISSUES = """query($o:String!,$r:String!,$after:String){repository(owner:$o,name:$r){
 issues(first:50,after:$after,orderBy:{field:UPDATED_AT,direction:DESC},states:[OPEN]){pageInfo{hasNextPage endCursor}
  nodes{id number labels(first:20){nodes{name}} assignees(first:5){nodes{login}}
   comments(last:30){nodes{body authorAssociation author{login}}}}}}}"""
PULLS = """query($o:String!,$r:String!){repository(owner:$o,name:$r){
 open:pullRequests(first:50,states:[OPEN],orderBy:{field:UPDATED_AT,direction:DESC}){nodes{number isDraft body}}
 merged:pullRequests(first:50,states:[MERGED],orderBy:{field:UPDATED_AT,direction:DESC}){nodes{number body}}}}"""
CARDS = """query($o:String!,$n:Int!,$after:String){user(login:$o){projectV2(number:$n){id
 field(name:"Status"){... on ProjectV2SingleSelectField{id options{id name}}}
 items(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{id
  fieldValueByName(name:"Status"){... on ProjectV2ItemFieldSingleSelectValue{name}}
  content{... on Issue{number state repository{name}}}}}}}}"""
ADD = "mutation($p:ID!,$c:ID!){addProjectV2ItemById(input:{projectId:$p,contentId:$c}){item{id}}}"
MOVE = """mutation($p:ID!,$i:ID!,$f:ID!,$v:String!){updateProjectV2ItemFieldValue(
 input:{projectId:$p,itemId:$i,fieldId:$f,value:{singleSelectOptionId:$v}}){projectV2Item{id}}}"""


def gh(*args: str, board: bool = False) -> str:
    login = {"GH_TOKEN": os.environ["BOARD_TOKEN"]} if board and os.environ.get("BOARD_TOKEN") else {}
    done = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", timeout=60, env=os.environ | login, check=False)
    if done.returncode:
        raise SystemExit(f"FAIL gh {args[0]} {args[1]}: {done.stderr.strip()[:300]}")
    return done.stdout


def ask(query: str, **given: object) -> dict:
    args = ["api", "graphql", "-f", f"query={query}"]
    for name, value in given.items():
        if value is not None:
            args += ["-F" if isinstance(value, int) else "-f", f"{name}={value}"]
    return json.loads(gh(*args, board=query in (CARDS, ADD, MOVE)))["data"]


def column(number: int, taken: bool, opened: dict[int, bool], merged: set[int]) -> str:
    """`opened`: issue -> whether one of its open pull requests is ready for a look."""
    if number in opened:
        return CHECK if opened[number] else DOING
    if number in merged:
        return MERGED
    return DOING if taken else TODO


def pulls() -> tuple[dict[int, bool], set[int]]:
    found = ask(PULLS, o=OWNER, r=REPO)["repository"]
    opened: dict[int, bool] = {}
    for pull in found["open"]["nodes"]:
        body = pull["body"] or ""
        for number in {int(n) for n in CLOSES.findall(body) + REFERS.findall(body)}:
            opened[number] = opened.get(number, False) or not pull["isDraft"]
    # Only "Closes #1" ends the work; a part of it that was merged leaves the issue with the one who does it.
    merged = {int(n) for pull in found["merged"]["nodes"] for n in CLOSES.findall(pull["body"] or "")}
    return opened, merged


def claim(issue: dict) -> tuple[str, str]:
    """The last word of the team about who does it: ("take" | "drop" | "", login)."""
    for comment in reversed(issue["comments"]["nodes"]):
        if comment["author"] and comment["authorAssociation"] in TEAM:
            for word, pattern in (("take", TAKE), ("drop", DROP)):
                if pattern.match(comment["body"]):
                    return word, comment["author"]["login"]
    return "", ""


def main() -> int:
    dry = "--dry-run" in sys.argv[1:]
    issues, after = [], None
    while True:
        page = ask(ISSUES, o=OWNER, r=REPO, after=after)["repository"]["issues"]
        issues += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    opened, merged = pulls()
    cards, after = {}, None
    while True:
        board = ask(CARDS, o=OWNER, n=BOARD, after=after)["user"]["projectV2"]
        for item in board["items"]["nodes"]:
            content = item["content"] or {}
            if content.get("repository", {}).get("name") == REPO:
                cards[content["number"]] = (item["id"], (item["fieldValueByName"] or {}).get("name"), content["state"])
        if not board["items"]["pageInfo"]["hasNextPage"]:
            break
        after = board["items"]["pageInfo"]["endCursor"]
    options = {o["name"]: o["id"] for o in board["field"]["options"]}

    wanted = {n: DONE for n, (_, _, state) in cards.items() if state == "CLOSED"}
    for issue in issues:
        number, people = issue["number"], [a["login"] for a in issue["assignees"]["nodes"]]
        if AGENDA in {label["name"] for label in issue["labels"]["nodes"]}:
            continue
        word, who = claim(issue)
        if word == "take" and not people:
            print(f"#{number}: assigned to {who}")
            people = [who]
            if not dry:
                gh("issue", "edit", str(number), "-R", f"{OWNER}/{REPO}", "--add-assignee", who)
        elif word == "drop" and who in people:
            print(f"#{number}: {who} gave it back")
            people.remove(who)
            if not dry:
                gh("issue", "edit", str(number), "-R", f"{OWNER}/{REPO}", "--remove-assignee", who)
        wanted[number] = column(number, bool(people), opened, merged)
        if number not in cards:
            print(f"#{number}: put on the board")
            new = "" if dry else ask(ADD, p=board["id"], c=issue["id"])["addProjectV2ItemById"]["item"]["id"]
            cards[number] = (new, None, "OPEN")

    for number, to in sorted(wanted.items()):
        item, now, _ = cards[number]
        if now != to:
            print(f"#{number}: {now or '-'} -> {to}")
            if not dry:
                ask(MOVE, p=board["id"], i=item, f=board["field"]["id"], v=options[to])
    return 0


if __name__ == "__main__":
    sys.exit(main())
