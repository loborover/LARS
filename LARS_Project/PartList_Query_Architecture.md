# PartList 모듈 데이터 흐름 및 쿼리 구조

> 작성일: 2026-05-18  
> 대상 모듈: PartListPage (요약 / Lot 뷰 / PSI 매트릭스 탭)

---

## 1. 원본 데이터 (Source Data)

| 데이터 | 파일 형식 | 저장 테이블 |
|---|---|---|
| BOM (자재명세서) | Excel | `bom_models`, `bom_items` |
| Daily Plan (생산 계획) | Excel / CSV | `daily_plans`, `daily_plan_lots` |
| Item Master (자재 마스터) | BOM 파싱 후 자동 생성 | `item_master` |

---

## 2. 사전 계산 — PartList Snapshot 생성

### 트리거 시점
- DP 파일 임포트 완료 (`/import/batches/{id}/process` POST)
- Target Batch 변경 (`/dp/set-target` POST)

### 실행 위치
`backend/services/part_list_service.py` → `recompute_for_dates()`

### 쿼리 순서

```
① SELECT daily_plans WHERE plan_date IN (dates)
   → plan_id 목록 수집

② SELECT daily_plan_lots WHERE plan_id IN (plan_ids)
   → lot 목록 수집 (wo_number, model_id, planned_qty 포함)

③ DELETE part_list_snapshots WHERE lot_id IN (lot_ids)
   → 기존 스냅샷 초기화

④ SELECT bom_items WHERE model_id = lot.model_id
   → 각 Lot의 BOM 품목 조회 (캐시: model_id별 1회 조회)

⑤ 소요량 계산 (Python 연산, DB 쿼리 없음)
   - BOM의 path 계층 구조를 따라 누적 소요량 계산
   - accumulated = item.qty × (모든 상위 조상 qty의 곱)
   - required_qty = accumulated × lot.planned_qty

⑥ INSERT part_list_snapshots (lot_id, part_number, required_qty, ...)
   → 계산 결과 저장

⑦ psi_service.recompute_required_for_dates() 호출
   → PSI 레코드 업데이트 (연쇄 트리거)
```

### BOM 계층 소요량 계산 원리 (path 기반)

```
path = "0.1.2"  → 루트(0) > 상위조립(1) > 현재품목(2)

accumulated = item.qty
            × path_to_qty["0.1"]   (상위조립 qty)
            (루트 "0"은 제외)

required_qty = accumulated × planned_qty
```

---

## 3. PSI 사전 계산 연쇄 처리

PartList Snapshot 생성 후 자동 호출됨.

`backend/services/psi_service.py` → `recompute_required_for_dates()`

```
① SELECT part_list_snapshots GROUP BY (snapshot_date, part_number)
   → 날짜별 품번별 required_qty 합산

② SELECT item_master WHERE is_active = TRUE
   → part_number → item_id 매핑 테이블 구성

③ UPSERT psi_records (item_id, psi_date, required_qty)
   → SELECT → UPDATE or INSERT
```

---

## 4. API 엔드포인트 → 서비스 함수 매핑

### 4-A. 요약 탭

```
GET /pl?plan_date=YYYY-MM-DD
  [선택 필터] &line_code=XXX &supply_type=YYY &expeditor_user_id=N

  → part_list_service.get_pl_summary()

  SELECT
    pls.part_number,
    MAX(pls.description)       AS description,
    SUM(pls.required_qty)      AS total_required_qty,
    MAX(pls.uom)               AS uom,
    MAX(pls.vendor_raw)        AS vendor_raw
  FROM part_list_snapshots pls
  JOIN daily_plan_lots dpl ON dpl.id = pls.lot_id
  JOIN daily_plans dp ON dp.id = dpl.plan_id
  [JOIN production_lines IF line_code 필터]
  WHERE pls.snapshot_date = :plan_date
    AND dpl.import_batch_id = :target_batch_id
    [AND production_lines.code = :line_code]
    [AND pls.part_number IN (
        SELECT part_number FROM bom_items WHERE supply_type = :supply_type
    )]
    [AND pls.part_number IN (
        SELECT im.part_number FROM item_master im
        JOIN vendors v ON v.id = im.vendor_id
        JOIN user_assignments ua ON ua.resource_key = v.code
        WHERE ua.user_id = :expeditor_user_id
    )]
  GROUP BY pls.part_number
  ORDER BY SUM(pls.required_qty) DESC
```

### 4-B. Lot 뷰 탭

```
GET /pl/lot-view
  [선택] &batch_id=N &line_code=XXX &supply_type=YYY &expeditor_user_id=N

  → part_list_service.get_lot_view()

  ① 캐시 확인 (필터 없는 기본 요청만)
     L1 (Python dict) → L2 (Redis) 순서 조회
     캐시 HIT: 즉시 반환

  ② 캐시 MISS → 원시 쿼리 실행
  SELECT
    pls.lot_id,
    dpl.wo_number, dpl.model_code, dpl.suffix, dpl.planned_qty,
    dp.plan_date::date,
    pls.part_number, pls.required_qty,
    pls.description, pls.uom
  FROM part_list_snapshots pls
  JOIN daily_plan_lots dpl ON dpl.id = pls.lot_id
  JOIN daily_plans dp ON dp.id = dpl.plan_id
  [JOIN production_lines IF line_code]
  WHERE dpl.import_batch_id = :batch_id
  ORDER BY dp.plan_date, dpl.sort_order, pls.part_number

  ③ Polars 가공 (Python 메모리, DB 쿼리 없음)
     - 전체 required_qty 합산 기준 상위 300 품번 선별
     - 피벗: 행=Lot, 열=품번
     - part_meta 생성: {part_number: {description, uom}}
```

**Lot 뷰 반환 구조**
```json
{
  "batch_id": 832,
  "part_columns": ["P001", "P002", ...],   // 상위 300 품번 (qty 내림차순)
  "part_meta": {
    "P001": {"description": "커넥터A", "uom": "EA"}
  },
  "rows": [
    {
      "lot_id": 1,
      "wo_number": "WO-001",
      "model_number": "MA100.A",
      "plan_date": "2026-05-18",
      "planned_qty": 100,
      "parts": {"P001": 300.0, "P002": 0.0}
    }
  ]
}
```

### 4-C. PSI 매트릭스 탭

```
GET /pl/psi-matrix
  [선택] &batch_id=N &line_code=XXX &supply_type=YYY &expeditor_user_id=N

  → part_list_service.get_psi_matrix()

  ① 캐시 확인 (Lot 뷰와 동일 패턴)

  ② 캐시 MISS → 원시 쿼리 실행
  SELECT
    pls.part_number,
    MAX(pls.description)       AS description,
    MAX(pls.vendor_raw)        AS vendor_raw,
    MAX(im.lower_vendor_raw)   AS lower_vendor_raw,
    MAX(pls.uom)               AS uom,
    dp.plan_date::date         AS plan_date,
    SUM(pls.required_qty)      AS day_qty
  FROM part_list_snapshots pls
  JOIN daily_plan_lots dpl ON dpl.id = pls.lot_id
  JOIN daily_plans dp ON dp.id = dpl.plan_id
  LEFT JOIN item_master im ON im.part_number = pls.part_number
  WHERE dpl.import_batch_id = :batch_id
  GROUP BY pls.part_number, dp.plan_date
  ORDER BY pls.part_number, dp.plan_date

  ③ Polars 가공
     - 전체 qty 기준 상위 200 품번 선별
     - 피벗: 행=품번, 열=날짜
     - total_qty 컬럼 추가 (날짜별 합산)
     - total_qty 내림차순 정렬
```

**PSI 매트릭스 반환 구조**
```json
{
  "batch_id": 832,
  "date_columns": ["2026-05-18", "2026-05-19", ...],
  "rows": [
    {
      "part_number": "P001",
      "description": "커넥터A",
      "vendor_raw": "협력사X",
      "lower_vendor_raw": "2차협력사Y",
      "uom": "EA",
      "total_qty": 1500.0,
      "by_date": {"2026-05-18": 300.0, "2026-05-19": 1200.0}
    }
  ]
}
```

---

## 5. 캐시 아키텍처 (Warm Cache)

```
┌─────────────────────────────────────────────────────────────┐
│  warm_cache_service.py                                      │
│                                                             │
│  L1: Python dict  { key: (data, expire_at) }               │
│      TTL 600초 / 응답 속도: 서브 밀리초                       │
│                                                             │
│  L2: Redis        SETEX key 600 <json>                      │
│      TTL 600초 / 응답 속도: 수 밀리초 / 재시작 후 복구용        │
└─────────────────────────────────────────────────────────────┘

캐시 키 목록
  warm:psi:v2:{date_from}:{days}     PSI 매트릭스 V2 (7/14/30일)
  warm:pl:lot:{batch_id}             PartList Lot 뷰
  warm:pl:psi:{batch_id}             PartList PSI 매트릭스

갱신 주기
  - 5분마다 스케줄러 자동 실행 (APScheduler)
  - DP 임포트 완료 시 즉시 무효화 + 재계산
  - Target Batch 변경 시 즉시 무효화 + 재계산

적용 범위
  필터 없는 기본 요청만 캐시 적용.
  line_code / supply_type / expeditor_user_id 중 하나라도 있으면 DB 직접 쿼리.
```

---

## 6. 프론트엔드 렌더링 구조

```
PartListPage.tsx
│
├── 요약 탭 (viewMode = 'summary')
│   ├── Query: GET /pl?plan_date=...&[filters]
│   └── SummaryTable
│       ├── 외부 div: overflow-hidden h-full flex flex-col
│       ├── 내부 div: flex-1 min-h-0 overflow-auto  ← 단일 스크롤
│       └── <thead sticky top-0>  ← 내부 스크롤 컨테이너 기준 고정
│           품번 / 품명 / 소요량 / 단위 / 협력사
│
├── Lot 뷰 탭 (viewMode = 'lot')
│   ├── Query: GET /pl/lot-view?[filters]
│   └── LotViewTable
│       ├── 외부 div: overflow-hidden h-full flex flex-col
│       ├── 내부 div: flex-1 min-h-0 overflow-auto  ← 단일 스크롤 (가로+세로)
│       └── <thead sticky top-0>  2행 헤더
│           Row 1: 날짜/W.O/모델/계획수량 (rowSpan=2) + 품명 (1행)
│           Row 2: 품번 (2행)
│           고정 열: 날짜/W.O/모델/계획수량 (sticky left 순차 오프셋)
│
└── PSI 매트릭스 탭 (viewMode = 'psi')
    ├── Query: GET /pl/psi-matrix?[filters]
    └── PsiMatrixTable
        ├── 외부 div: overflow-hidden h-full flex flex-col
        ├── 내부 div: flex-1 min-h-0 overflow-auto  ← 단일 스크롤 (가로+세로)
        └── <thead sticky top-0>  2행 헤더
            Row 1: Description/1차협력사/2차협력사/품번/UOM (고정) + Week 그룹 헤더
            Row 2: MM-DD + 요일 + 합계
            고정 열: Description/협력사/품번/UOM (sticky left 순차 오프셋)
            <tfoot sticky bottom-0>  일별 합계 행
```

---

## 7. 필터 옵션 조회

```
GET /pl/filter-options
  → part_list_service.get_filter_options()

  ① SELECT production_lines.code ORDER BY code
     → lines 목록

  ② SELECT DISTINCT bom_items.supply_type ORDER BY supply_type
     → supply_types 목록

  ③ SELECT users.id, users.display_name
     JOIN user_assignments ON user_assignments.user_id = users.id
     WHERE user_assignments.resource_type = 'vendor'
     → expeditors 목록 (vendor 배정이 있는 사용자)
```

---

## 8. 전체 데이터 흐름 요약

```
[Excel DP 파일]
      ↓ POST /import/batches/{id}/process
[daily_plans + daily_plan_lots]
      ↓ recompute_for_dates() (Background Task)
      ↓ BOM 계층 소요량 계산 (path 누적곱 × planned_qty)
[part_list_snapshots]  ← 핵심 중간 테이블
      ↓ recompute_required_for_dates() (연쇄 자동 호출)
[psi_records]
      ↓ warm_all() (Background Task, 즉시 + 5분 주기)
[L1 Python dict + L2 Redis]
      ↓ GET /pl/lot-view  또는  GET /pl/psi-matrix
[JSON 응답 (Polars 피벗)]
      ↓ React Query (staleTime 30초)
[PartListPage.tsx 렌더링]
```

---

## 9. 성능 특성

| 항목 | 수치 |
|---|---|
| warm-up 전체 소요 시간 | ~26초 |
| L1 캐시 응답 속도 | < 1ms |
| L2 Redis 응답 속도 | ~3ms |
| DB 직접 쿼리 응답 속도 | 200ms~2s (데이터량에 따라) |
| Lot 뷰 최대 컬럼 수 | 300품번 |
| PSI 매트릭스 최대 행 수 | 200품번 |
| 캐시 유효 시간 | 600초 (10분) |
| 스케줄러 갱신 주기 | 5분 |
