# Overview 자동 갱신

`docs/plan-overview.html`의 **오늘 업무 · OES 분석**, **GitHub PR 상태**, **시스템 구성의 구현 근거**는 Git에 포함된 요약에서 갱신한다. 로드맵에서 다음 작업을 추가하거나 기능의 완료를 판정할 때는 실제 코드·테스트와 담당자 기준을 확인해 문서 본문에 반영한다. PR 병합이나 코드 변경만으로 완료를 추정하지 않는다.

## 분석 결과를 갱신할 때

로컬 B02 분석의 전체 정렬, 기록 공백 재평가, 발광비 지속 조건 비교가 끝난 뒤 저장소 루트에서 실행한다. 깊이 예측 수치는 `analysis/output/b06`의 결과에서 읽는다.

```powershell
python -X utf8 scripts/update_overview.py --import-analysis analysis/output/b02 --date 2026-12-16
python -X utf8 scripts/update_overview.py --check
```

`--date`에는 분석일을 넣는다. 생략하면 서울 날짜를 기록한다. 함께 검토할 파일은 `docs/overview-data/oes.json`과 `docs/plan-overview.html`이다. 원본 NetCDF와 전체 로컬 결과는 이 워크플로에 필요하지 않다. 다른 영역의 정적 설명은 문서에서 편집한다.

## GitHub Actions에서 하는 일

- Overview 관련 PR에서 생성된 HTML과 저장한 JSON이 일치하는지 검사한다.
- 기본 브랜치가 갱신되거나 6시간 주기가 되면 최근 PR과 계획 관련 PR #39~#41의 상태를 조회한다. 시스템 구성의 근거 코드 5곳은 해당 경로의 마지막 Git 커밋을 붙인다.
- 내용이 바뀌었을 때에만 봇이 Overview와 Git 요약을 커밋한다. 브랜치 보호가 쓰기를 막으면 워크플로 실행의 `overview-refresh` 아티팩트에서 결과를 받아 일반 PR로 반영한다.
- 로컬에서 같은 Git 갱신을 재현하려면 GitHub CLI에 로그인한 환경에서 `python -X utf8 scripts/update_overview.py --refresh-git`을 실행한다. 워크플로는 저장소의 `GITHUB_TOKEN`을 사용한다.
