# 어느 파일을 고치나 / Which files to change

여러 사람이 함께 작업해도 부딪치지 않도록, 일의 종류마다 고칠 폴더를 나눴습니다. 표에 없는 폴더를 고쳐야 하면 이슈에 먼저 적어 주세요. 작업마다 「고칠 곳」과 「겹치는 작업」이 적혀 있으니, 시작하기 전에 [현황판](https://github.com/users/ko-itbuddy/projects/7)에서 하는 중인 작업과 견줘 보세요.

Each kind of work has its own folders, so that several people can work at once. If you need a folder that is not in the row of your work, say so in the issue first. Each task names the places it changes and the tasks that change the same ones: compare it with what is in work on the [board](https://github.com/users/ko-itbuddy/projects/7) before you start.

## 일의 종류 / Kinds of work

| 하는 일 / Work | 고치는 곳 / Yours | 볼 문서 / Read |
|---|---|---|
| 묶음 알고리즘 / Grouping algorithm | `gungye_wiki/adapters/grouper/` | [grouper.md](../grouper.md) |
| 커넥터 / Connector | `gungye_wiki/adapters/connectors/` | `ConnectorPort` in [protocols.py](../../gungye_wiki/ports/protocols.py) |
| 읽기 모델 / Reader model | `gungye_wiki/adapters/reader/` | `ReaderPort` in [protocols.py](../../gungye_wiki/ports/protocols.py) |
| 언어나 프레임워크 분석 / Language or framework | `gungye_wiki/adapters/analyzer/`, `call_graph/`, `route_map/`, `table_access/`, `ddl/`, `lsp/` | [architecture.md](../architecture.md) |
| 저장소와 저장 형식 / Store and dump format | `gungye_wiki/adapters/store/`, `codec/` | [architecture.md](../architecture.md), [why-peewee.md](../why-peewee.md) |
| 검색 / Search | `gungye_wiki/application/seed_uc.py`, `words_first_uc.py`, `gungye_wiki/domain/alignment.py`, `gungye_wiki/adapters/store/by_words.py`, `by_name.py` | [아래 / Below](#검색을-고칠-때--when-you-change-search), `KnowledgeStore`, `GroupWords` in [protocols.py](../../gungye_wiki/ports/protocols.py) |
| 도메인 팩 / Domain pack | `packs/<이름 name>/` | [reference.md](../reference.md) |
| 번역 / Translation | `docs/i18n/` | [README.md](../../README.md) |
| AI용 안내 / Texts for AI programs | `agent-src/` | [conventions.md](../conventions.md) |

모든 일에는 새 테스트 `tests/test_<무엇에 관한 것>.py`가 함께 들어갑니다. 이미 있는 테스트 파일에 더하는 것보다 새 파일이 덜 부딪칩니다.

Every kind of work also brings a new test, `tests/test_<what it is about>.py`. A new file collides less than lines added to an old one.

## 검색을 고칠 때 / When you change search

넓은 검색(`--global`)의 `gungye_wiki/domain/themes.py`와 `gungye_wiki/application/wide_uc.py`는 따로 맡는 작업입니다. 현황판에서 먼저 확인하세요. / The wide search (`--global`), `gungye_wiki/domain/themes.py` and `gungye_wiki/application/wide_uc.py`, is a task of its own: look at the board first.

- 묶음과 반박된 행 / Groups and refuted rows: `tests/test_group_lookups.py`
- 표를 통째로 읽는지 / Whether a table is read whole: `tests/test_every_kind_of_question.py`, `tests/test_lookups_use_an_index.py`
- 문서 단락의 순서 / The order of passages: `tests/test_doc_search.py`, `tests/test_docs_beside_code.py`
- 질문마다 답이 몇째로 나오는지 / At which place each answer comes: `uv run scripts/eval.py --kb <dir>`
- `themes.parts`를 바꾸면 `gungye_wiki/domain/derived.py`의 `INDEX_VERSION`을 올립니다. 저장된 단어가 이 함수로 만들어지기 때문입니다. / Who changes `themes.parts` raises `INDEX_VERSION` in `gungye_wiki/domain/derived.py`: the stored words are made by it.

## 모두가 고치는 곳 / Places that everybody touches

| 파일 / File | 이렇게 / How |
|---|---|
| `scripts/_wiring.py` | 필요한 줄만 더합니다. 정렬하거나 다듬지 않습니다. 충돌하면 두 줄을 모두 남깁니다. / Add only the lines you need. Do not sort or tidy up. In a conflict both lines stay. |
| `CHANGELOG.md` | 고치지 않습니다. 사용자에게 달라지는 점을 PR에 한 문장으로 적으면 관리자가 옮깁니다. / Do not change it. Write one sentence for users in the pull request; a maintainer moves it. |
| `pyproject.toml`, `uv.lock` | 새 패키지는 이슈에서 먼저 정합니다. 선택 설치로 버전을 고정하고 `uv lock`을 실행합니다. 충돌하면 `pyproject.toml`만 손으로 합치고 `uv lock`을 다시 실행합니다. / Agree on a new package in the issue first. Add it as an extra with a fixed version and run `uv lock`. In a conflict merge `pyproject.toml` by hand and run `uv lock` again. |
| `.claude/`, `.agents/`, `.codex/`, `.gemini/`, `skills/`, `agents/`, `hooks/`, `rules/`, `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` | 프로그램이 만드는 파일입니다. `agent-src/`를 고치고 `uv run scripts/project.py`를 실행합니다(관리자 스킬까지 설치하려면 `--maintainer`, 로컬 스킬 사본은 Git이 추적하지 않습니다). 충돌하면 아무 쪽이나 고른 뒤 다시 실행합니다. / Generated. Change `agent-src/` and run `uv run scripts/project.py` (`--maintainer` installs maintainer skills locally; local skill copies are gitignored). In a conflict take either side and run it again. |
| `gungye_wiki/ports/`, `gungye_wiki/domain/`, `gungye_wiki/application/` | 모든 어댑터가 함께 씁니다. 바꾸기 전에 이슈에서 정합니다. / All adapters use them. Agree in the issue before you change them. |
| `gungye_wiki/__init__.py`의 버전 / the version | 버전을 낼 때 관리자가 바꿉니다. / A maintainer changes it with a release. |

## 관리자가 지키는 것 / What the maintainers keep to

- 누군가 맡겠다고 한 이슈나 열린 PR이 고치는 폴더는, 이슈에 먼저 적지 않고는 고치지 않습니다. / A folder that a claimed issue or an open pull request touches is not changed without a word in the issue first.
- `release/X.Y.Z`는 앞으로만 움직입니다. 강제로 푸시하지 않습니다. / `release/X.Y.Z` only moves forward and is never pushed by force.
- `release/X.Y.Z`에 합친 것이 열린 PR과 충돌하면 그 PR에 알립니다. / When a merge into `release/X.Y.Z` collides with an open pull request, that pull request gets a word.
- 버전을 내면 남은 PR을 다음 `release/X.Y.Z`로 옮기고 그 PR에 알립니다. / With a release, open pull requests move to the next `release/X.Y.Z` and get a word.
