# 작업 기록 — 배송 현황 보고서 구조 분리 및 기능 확장

**저장소**: `jeseong77/ETRI-agentic-practice` (로컬: `D:\work\ETRI-agentic-practice`)
**작업일**: 2026-08-19
**과정**: Agentic R&D & AI 엔지니어링 마스터 과정 · 1일차 [01] Agentic IDE & Autonomous Coding

> `INSTRUCTOR.md`는 교육 중 해설 파일이므로 이 작업 전체에서 열지 않았습니다.
> 계획 수립과 설계 검증 과정에서도 참조하지 않았습니다.

---

## 1. 작업 개요

한 파일(`deliveryreport/cli.py`, 98줄)에 뭉쳐 있던 CSV 입력·합계 계산·표 작성·명령줄 처리를
`architecture.md`의 목표 구조대로 역할별 모듈로 분리했다. 이어서 두 가지 기능을 확장했다.

| 단계 | 내용 | 상태 |
|---|---|---|
| 0 | 현재 동작 확인 및 기준 출력 확보 | 완료 |
| 1 | 분리 계획 작성 (함수별 이동 매핑) | 완료 |
| 2 | 구조 검사 기준선(`BASELINE`) 0으로 조정 | 완료 |
| 3 | 역할별 파일 분리 | 완료 |
| 확장 A | 데이터셋별 일평균 리포트 추가 | 완료 |
| 확장 B | 리포트 헤더의 연·월을 데이터에서 유도 | 완료 |

---

## 2. 0단계 · 기준 출력 확보

```bash
python -m deliveryreport data/delivery_daily.csv
```

| 항목 | 값 |
|---|---|
| 배송 성공 | 1,441 |
| 배송 실패 | 62 |
| 배송 지연 | 141 |
| 출력 규모 | 37줄 / 1,384바이트 / CRLF |

이 출력을 UTF-8 파일로 저장해 이후 모든 변경의 회귀 검증 기준으로 사용했다.
Windows 콘솔에서 한글이 깨지는 문제는 `PYTHONIOENCODING=utf-8`로 해결했다.

---

## 3. 최종 구조

```text
deliveryreport/
├── __init__.py                            (무변경)
├── __main__.py                            (무변경, 절대 import라 수정 불필요)
├── cli.py                          21줄   명령줄 입력과 출력
├── repository/
│   ├── __init__.py                        (빈 파일)
│   └── delivery_repository.py      43줄   CSV 읽기와 숫자 변환
├── service/
│   ├── __init__.py                        (빈 파일)
│   └── delivery_summary.py         32줄   합계·평균·대상 연월 계산
└── view/
    ├── __init__.py                        (빈 파일)
    ├── delivery_table.py           59줄   일자별 표와 월간 합계
    └── delivery_average_table.py   29줄   데이터셋별 일평균 표
```

의존 그래프는 비순환이다.

```text
cli ──→ repository
  └───→ view ──→ service
```

`service`는 아무것도 import하지 않고, 어떤 모듈도 `cli`를 import하지 않는다.
파일 크기 한도는 80줄이며 최대 파일이 59줄로 여유가 있다.

### 함수 배치

| 함수 | 파일 | 비고 |
|---|---|---|
| `to_count` | `repository/delivery_repository.py` | 원본에서 그대로 이동 |
| `load_daily_records` | `repository/delivery_repository.py` | 원본에서 그대로 이동 |
| `load_datasets` | `repository/delivery_repository.py` | 확장 A에서 추가 |
| `calculate_totals` | `service/delivery_summary.py` | 원본에서 그대로 이동 |
| `calculate_averages` | `service/delivery_summary.py` | 확장 A에서 추가 |
| `determine_period` | `service/delivery_summary.py` | 확장 B에서 추가 |
| `format_record_row` | `view/delivery_table.py` | 원본에서 그대로 이동 |
| `build_report` | `view/delivery_table.py` | 제목 부분만 확장 B에서 수정 |
| `format_report_title` | `view/delivery_table.py` | 확장 B에서 추가 |
| `build_dataset_section` | `view/delivery_table.py` | 확장 A에서 추가 |
| `format_average_row` | `view/delivery_average_table.py` | 확장 A에서 추가 |
| `build_average_table` | `view/delivery_average_table.py` | 확장 A에서 추가 |
| `main` | `cli.py` | 잔류, 확장 A에서 다중 파일 지원 |

`DEFAULT_ENCODING` 상수는 유일한 소비자인 `load_daily_records`와 함께 repository로 옮겼다.

---

## 4. 확정한 설계 결정

분리 착수 전에 다음 사항을 결정하고 진행했다.

| 항목 | 결정 | 근거 |
|---|---|---|
| view↔service 의존 | `build_report`가 `calculate_totals`를 내부 호출하는 기존 구조 유지 | 5개 함수 전부가 바이트 단위 순수 이동이 되어 출력 드리프트 위험 제거. `architecture.md`가 `cli`의 책임을 "경로 수신 + 출력"으로만 한정하므로 `main`에서 합계를 계산하면 오히려 책임이 넓어짐 |
| `__init__.py` | 새 3개 디렉터리에 빈 파일 생성 | 검사 제외 파일에 코드를 넣어 검사를 우회하는 오해 방지 |
| import 스타일 | 절대 import | 기존 `__main__.py`의 `from deliveryreport.cli import main`과 관례 일치 |
| `cli.py` docstring | 갱신 | 기존 문구("한 파일에 모여 있다", "의도적으로 역할별 모듈을 만들지 않았다")가 분리 후 사실과 달라짐 |
| 평균 계산 위치 | 기존 `service/delivery_summary.py`에 추가 | 합계와 평균은 같은 집계 책임 |

---

## 5. 확장 A · 데이터셋별 일평균

CLI가 CSV 경로를 여러 개 받아 파일(=데이터셋) 단위로 일평균을 산출한다.

- `main`의 positional 인자를 `nargs="+"`로 변경 → 단일 파일 호출은 기존과 동일하게 동작
- `load_datasets(paths)`가 각 경로를 `{"name": 파일명, "records": [...]}`로 읽음
- `calculate_averages(records)`는 `calculate_totals`를 재사용해 일수로 나눔
- 각 데이터셋 구획을 `[파일명]` 라벨과 함께 출력하고, 마지막에 일평균 표를 붙임

출력 예시:

```text
데이터셋별 일평균

데이터셋              성공      실패      지연
------------------------------------
delivery_daily    46.5     2.0     4.5
```

`1441/31 = 46.48 → 46.5`, `62/31 = 2.0`, `141/31 = 4.55 → 4.5`로 손계산과 일치한다.

**엣지 케이스**: `days == 0`일 때 `calculate_averages`가 0.0을 반환해 헤더만 있는 CSV에서
`ZeroDivisionError`가 발생하지 않는다.

---

## 6. 확장 B · 헤더의 연·월 유도

`build_report`에 하드코딩되어 있던 `"2026년 7월 배송 현황"`을 데이터 기반으로 바꿨다.
다중 파일을 지원하면서 8월 데이터 위에도 "7월"이 찍히는 문제가 드러났기 때문이다.

- `determine_period(records)` — 첫 기록의 날짜에서 `{year, month}` 도출, 기록이 없으면 `None`
- `format_report_title(records)` — 위 결과를 제목 문자열로 조립, `None`이면 `"배송 현황"`

검증 결과 헤더가 데이터별로 달라진다.

```text
[delivery_daily]
2026년 7월 배송 현황
...
[delivery_weekly_sample]
2026년 8월 배송 현황
```

`delivery_daily.csv`의 첫 날짜가 `2026-07-01`이므로 유도된 제목이 원래 하드코딩 값과
동일하다. 즉 기존 출력에 회귀가 없다.

이 작업에서 `view/delivery_table.py`가 77줄로 80줄 한도에 근접했으므로,
평균 표 함수 2개를 `view/delivery_average_table.py`로 분리했다 (59줄 / 29줄).

---

## 7. 발견한 문제 2건

### 7.1 `scripts/pre_check.py`의 Windows 경로 구분자 버그 (수정 완료)

구조가 정확한데도 배치 검사가 5건 FAIL로 나왔다. 검사 메시지 자체가 모순을 드러냈다.

```text
to_count 함수가 repository\delivery_repository.py에 있음
역할에 맞는 위치: repository/delivery_repository.py
```

`relative_name()`이 `str(path.relative_to(PACKAGE_DIR))`를 쓰는데 Windows에서 `pathlib`은
백슬래시를 반환하고, `EXPECTED_MODULES`의 키는 슬래시다. 문자열 비교가 항상 실패하므로
**파일을 올바른 위치에 두어도 Windows에서는 이 검사를 통과할 수 없다.** Linux/macOS에서는
정상 통과한다. 파일 크기 검사는 경로 비교를 하지 않아 영향이 없었다.

한 줄 수정으로 해결했다.

```diff
 def relative_name(path):
-    return str(path.relative_to(PACKAGE_DIR))
+    return path.relative_to(PACKAGE_DIR).as_posix()
```

`as_posix()`는 경로 문자열만 정규화한다. 검사 규칙(`EXPECTED_MODULES`, `FILE_LINES_LIMIT`,
`CHECKS`)과 판정 로직은 손대지 않았고, POSIX 환경에서의 동작도 이전과 완전히 동일하다
(그쪽에서는 `str()`도 이미 슬래시를 반환했다).

**강사님께 전달할 가치가 있는 항목이다.** Windows 수강생은 구조를 정확히 맞춰도 검사를
통과할 수 없다.

### 7.2 리포트 헤더 하드코딩 (수정 완료)

6절 참조. 단일 파일만 쓸 때는 드러나지 않던 문제로, 다중 데이터셋 지원이 노출시켰다.

---

## 8. 검증

### 실행한 검사

| 검사 | 명령 | 결과 |
|---|---|---|
| 구조 검사 | `python scripts/pre_check.py` | 배치 0건 + 크기 0건, exit 0 |
| 출력 회귀 | 기준 출력과 `diff` | 31일 표와 월간 합계 구간 **IDENTICAL** |
| 단일 파일 호환 | `python -m deliveryreport data/delivery_daily.csv` | 정상 |
| 다중 파일 | CSV 2개 전달 | 데이터셋별 표 + 일평균 표 정상 |
| 빈 CSV | 헤더만 있는 파일 | 예외 없이 제목 축약, 합계·평균 0 |
| CLI 표면 | `python -m deliveryreport --help` | `usage: deliveryreport [-h] path [path ...]` |

검증용 보조 CSV는 저장소를 오염시키지 않도록 임시 디렉터리에만 만들었다.
`data/delivery_daily.csv`는 무변경이다.

### 검증 시 주의할 함정

**`sed`를 파이프에 끼우면 CR이 제거되어 diff가 전 행 불일치로 보인다.** git-bash의 `sed`가
CRLF를 읽어 LF로 출력하기 때문이다. 실제로 이 현상 때문에 회귀로 오인할 상황이 있었고,
`od -c`로 바이트를 직접 확인해 원인을 특정했다. 줄바꿈을 정규화해 재비교하면 해결된다.

```bash
python -m deliveryreport data/delivery_daily.csv | sed -n '2,38p' | diff - <(tr -d '\r' < baseline_output.txt)
```

한글 출력이 깨지면 `PYTHONIOENCODING=utf-8`을 앞에 붙인다.

---

## 9. 알려진 한계

1. **데이터셋 이름이 12자를 넘으면 열 정렬이 밀린다.** `format_average_row`가 기존 표와
   같은 `:<12` 패딩을 쓰기 때문이다. `delivery_daily`(14자)처럼 짧은 이름은 문제없지만
   긴 파일명은 어긋난다. 실제 사용할 이름 길이에 맞춰 폭 조정이 필요하다.
2. **연·월은 첫 기록 기준이다.** 한 CSV가 여러 달에 걸치면 첫 행의 달만 제목에 나온다.
   월 경계를 넘는 데이터를 다루려면 기간 범위(`2026년 7월~8월`) 표기로 확장해야 한다.
3. **원본 기준 출력과의 완전 일치는 확장 A·B에서 의도적으로 깨졌다.** 데이터셋 라벨 행,
   일평균 표, `--help`의 `path [path ...]`가 추가되었다. 실습 3단계 채점 기준으로
   되돌리려면 확장 A·B 변경만 revert하면 된다.
4. **월간 합계 라벨은 여전히 "월간 합계"다.** 4일치 샘플처럼 한 달이 아닌 데이터에도
   같은 라벨이 붙는다.

---

## 10. 변경 파일 목록

| 상태 | 경로 |
|---|---|
| 수정 | `deliveryreport/cli.py` |
| 수정 | `deliveryreport/view/delivery_table.py` |
| 수정 | `deliveryreport/service/delivery_summary.py` |
| 수정 | `deliveryreport/repository/delivery_repository.py` |
| 수정 | `scripts/pre_check.py` (2곳: `BASELINE` 값, `relative_name` 한 줄) |
| 신규 | `deliveryreport/repository/`, `deliveryreport/service/`, `deliveryreport/view/` 및 각 `__init__.py` |
| 신규 | `deliveryreport/view/delivery_average_table.py` |
| 무변경 | `data/delivery_daily.csv`, `deliveryreport/__main__.py`, `deliveryreport/__init__.py` |

---

## 11. 미완료 사항

**커밋과 푸시를 하지 않았다.** 모든 변경은 작업 트리에만 있다. 최신 커밋은 clone 시점의
`cc65179`이고 `origin/main`과 차이가 없다.

푸시 시도 중 확인한 사항:

- `Jiho-Chang/ETRI-agentic-practice`는 HTTP 404 — 실제 대상은
  **`Jiho-Chang/etri-capstone`의 `Jiho-Chang` 브랜치**였다. 저장소 이름이 달라서 접근에
  실패한 것이다.
- 이 환경에는 `gh` CLI가 없고, `credential.helper=manager`이지만 github.com 토큰 캐시가
  없다. 인증되지 않은 접근이라 비공개 저장소는 403이 아니라 404로 응답한다.
- 이 저장소에 `user.name` / `user.email`이 설정되어 있지 않아 커밋 자체가 불가능한 상태다.
  커밋하려면 먼저 작성자 정보를 지정해야 한다.

푸시를 진행하려면 위 세 가지(정확한 저장소 URL, 인증, 작성자 정보)를 갖추면 된다.
