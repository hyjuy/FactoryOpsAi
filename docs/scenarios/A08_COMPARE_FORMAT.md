# 공동 인계 5 · 시나리오 비교 교환 형식 (초안 v0)

담당 Claude A · **B 검토 전, 합의 아님** · 합성 데이터 · 선행: A01 (`analysis/a01-baseline`, 병합 전)

## 1. 예시 파일

[`analysis/output/a08_example/`](../../analysis/output/a08_example/) · 포토 4대 → 5대, 투입 22로트/일, `quality` 조건, 시드 1~10, 예열 30일 + 180일

| 파일 | 내용 | 행 |
|---|---|---:|
| `baseline_config.json` | 기준 실행 ID, 모델 버전, 시드, 기간, 설정 전체 | |
| `change_request.json` | 기준 실행 ID, 변경 실행 ID, 변경 키·이전값·새값 | |
| `daily_results.csv` | 실행 × 시드 × 일 | 3,600 |
| `period_results.csv` | 실행 × 시드 | 20 |

재생성: `python analysis/experiments/a08_compare_example.py`

## 2. 식별자

| 필드 | 규칙 |
|---|---|
| `schema` | `compare/v0-draft` |
| `model_version` | `sim.py`, `params.py`, `fab_params.yaml` 내용의 SHA-256 앞 12자 |
| `run_id` | `base-` 또는 `cand-` + (모델 버전, 설정, 조건, 시드)의 해시 10자. 같은 입력이면 같은 ID |
| `changes[]` | `key`는 점으로 이은 설정 경로, `old`는 현재 값과 같아야 함 |

`quality`, `warmup_h`, `run_h`는 `conditions`에 둔다. 비교하는 두 실행은 조건과 시드가 같다.

## 3. `daily_results.csv`

키: `(run_id, seed, day)`. `day`는 예열 뒤 1~180이며 달력 날짜가 아니다. 구간은 [시작, 끝).

| 열 | 단위 | 뜻 |
|---|---|---|
| `wip_start`, `wip_end` | 로트 | 하루 시작·끝의 재공 |
| `released`, `completed`, `scrapped` | 로트 | 그날 투입, 정상 완료(출하 아님), 폐기 |
| `diff` | 로트 | 수지 차이. 0이 아니면 오류 |
| `wip_<공정>` | 로트 | 하루 끝에 그 공정에서 대기하거나 가공 중인 로트. 합 = `wip_end` |
| `wait_h_<공정>` | 시간 | 그날 가공을 시작한 방문의 평균 대기. 방문이 없으면 빈 값(0 아님) |

공정: `Clean`, `Deposition`, `Photo`, `Etch`, `Metrology`. 아직 시작하지 못한 로트의 대기는 `wait_h`에 없으므로 `wip`와 함께 본다.

## 4. `period_results.csv`

`completed`, `scrapped` (로트), `on_time_rate` (0~1, 분모 = 정상 완료 로트), `qtime_checks`, `qtime_violations` (방문 수), `cycle_time_h` (정상 완료 로트 평균). 위반율은 `violations / checks`. 화면에서 납기 차이는 %p, 완료량 차이는 로트/일로 표시한다.

## 5. 예시 결과 (변경 − 기준, 시드별 쌍 차이의 평균 ± 95% 신뢰구간)

| 지표 | 포토 4대 | 포토 5대 | 차이 |
|---|---:|---:|---:|
| 정상 완료 (로트/일) | 21.68 | 21.63 | −0.05 ± 0.04 |
| 폐기 (로트/일) | 0.351 | 0.351 | +0.001 ± 0.004 |
| 일말 재공 (로트) | 19.73 | 18.39 | −1.34 ± 0.55 |
| 포토 재공 (로트) | 4.55 | 3.32 | −1.23 ± 0.38 |
| 포토 대기 (h) | 0.57 | 0.10 | −0.46 ± 0.11 |
| 납기 준수율 | 89.0% | 94.5% | +5.6 ± 3.1%p |
| Q-time 위반율 | 1.68% | 1.56% | −0.12 ± 0.73%p |
| 사이클 타임 (h) | 21.81 | 20.36 | −1.45 ± 0.58 |

- 투입이 22로트로 같아서 완료량은 늘지 않는다. 완료량의 작은 감소는 측정 시작 재공이 두 실행에서 다른 영향이 섞여 있으며 설비 추가의 손해로 해석하지 않는다.
- Q-time 차이는 신뢰구간이 0을 포함한다.
- 같은 시드를 써도 대수가 바뀌면 난수를 쓰는 순서가 달라져 완전한 쌍 비교는 아니다.
- 증설 비용과 27로트 목표는 이 예시에 없다.

## 6. 오류 형식 (제안)

API가 이미 쓰는 `ProblemDetails`를 따른다. API 명세는 B가 정한다.

```json
{"title": "Invalid change", "status": 400, "detail": "old=3 but current value is 4",
 "key": "groups.Photo.tools", "code": "old_value_mismatch"}
```

`code` 후보: `unknown_key`, `wrong_type`, `out_of_range`(0대, 배치 상한 초과), `old_value_mismatch`, `run_failed`. 실패해도 기준 실행 결과는 바뀌지 않는다. 입력 검증은 아직 구현하지 않았고 예시 코드는 `old` 불일치만 거부한다.

## 7. B가 확인할 것

1. 단위와 열 이름이 화면에 그대로 쓸 수 있는가.
2. `day`만으로 충분한가, 가상 날짜(`2026-01-01` + 예열)가 필요한가.
3. 시드별 행을 받아 화면에서 평균·구간을 낼 것인가, A가 요약을 함께 줄 것인가.
4. CSV로 받을 것인가, 같은 열의 JSON이 필요한가.
5. 오류 `code` 목록과 진행 상태(대기·실행·실패·완료) 표현.

## 8. 검증

`python -m pytest analysis/tests/test_a08_compare_example.py analysis/tests/test_a01_baseline.py`: 원본 설정 불변, 무변경이면 같은 결과, 공정별 재공 합 = 전체 재공, 일별 수지 0. 예시 3,600행의 `diff`는 모두 0이다.
