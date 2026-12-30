# Roblox 프로젝트 예제

`roblox-project` 팩을 사용하는 지식베이스에 예제를 등록한다.

```sh
uv run scripts/add_source.py example packs/roblox-project/examples --kind roblox --kb <지식베이스>
uv run scripts/map.py --kb <지식베이스>
```

`default.project.json`은 모듈과 모델을 `ReplicatedStorage`에 배치한다. 모델의 `PrimaryPart`는 같은 파일의 `Panel`을 가리킨다.
