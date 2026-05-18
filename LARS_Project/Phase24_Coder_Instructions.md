# Phase 24 — 영상 분석 기반 버그 수정 지시문

> 작성일: 2026-05-18  
> 작성자: Chief (Claude)  
> 대상: Gemini Coder  
> 근거: 화면 녹화 영상(2026-05-18 23:01:22.mov) 72프레임 전수 분석 결과

---

## 분석 결과 요약 — 발견된 버그 목록

| 번호 | 심각도 | 위치 | 증상 |
|------|--------|------|------|
| BUG-1 | CRITICAL | `psi_service.py` + `import_pipeline.py` | PSI 재계산 DeadlockDetectedError |
| BUG-2 | HIGH | `psi_monitor.py` + `psi_service.py` | 자동 수급 부족 티켓 `보유: None` 표시 |
| BUG-3 | MEDIUM | `PSIPage.tsx` | PSI 테이블 순간 빈 화면(Empty Flash) |
| BUG-4 | MEDIUM | `PartListPage.tsx` | PartList 로딩 시 "0 Lots × 0 품번" 표시 |
| BUG-5 | LOW | `import_pipeline.py` | BOM import "processing" 상태 영구 잔류 |

---

## BUG-1 (CRITICAL): PSI Deadlock

### 증상
PSI 재계산 시 콘솔에 `asyncpg.exceptions.DeadlockDetectedError` 발생:
```
Process 65 waits for ShareLock on transaction 24591; blocked by process 160.
Process 160 waits for ShareLock on transaction 24589; blocked by process 65.
UPDATE psi_records SET required_qty=$1::FLOAT WHERE psi_records.id = $2::INTEGER
```

### 원인 분석
`backend/api/routes/import_pipeline.py` 라인 182-183에서 DP 임포트 완료 시 **두 개의 background task를 동시에** 실행:
```python
# 두 태스크가 동시에 psi_records UPDATE를 시도 → Deadlock
background_tasks.add_task(part_list_service.recompute_background, engine, dates, batch.id)
background_tasks.add_task(psi_service.recompute_all_background, engine)
```

- `recompute_background` → `recompute_for_dates()` → `recompute_required_for_dates(session_A)`
- `recompute_all_background` → `recompute_all()` → `recompute_required_for_dates(session_B)`
- 두 session이 서로 다른 `psi_records` 행을 먼저 잠근 뒤 상대방이 잠근 행을 기다리며 교착

### 수정 방법

**파일: `backend/services/psi_service.py`**

파일 최상단 import 영역에 Lock 추가:
```python
import asyncio
# 기존 import 아래에 추가
_recompute_lock = asyncio.Lock()
```

`recompute_required_for_dates()` 함수 전체를 Lock으로 감쌈 (현재 56~109라인):
```python
async def recompute_required_for_dates(session: AsyncSession, dates: List[date]) -> int:
    if not dates:
        return 0

    async with _recompute_lock:   # ← 이 줄 추가, 이하 기존 코드 들여쓰기
        # 해당 날짜들의 required_qty 합계 계산 (part_list_snapshots)
        stmt = (
            select(
                PartListSnapshot.snapshot_date,
                ...
        )
        # ... (기존 코드 전체 유지, 들여쓰기만 1단계 증가)
        await session.commit()
        return upserted
```

> **주의:** Lock은 **module-level** (함수 밖)에 선언해야 한다. 함수 내에 선언하면 호출마다 새 Lock이 생성되어 효과 없음.

---

## BUG-2 (HIGH): 자동 수급 부족 티켓 "보유: None"

### 증상
티켓 관리 화면에서 자동 생성된 shortage 티켓 전체에서:
```
필요: 25.0, 보유: None, 부족: -25.0
```

### 원인 분석
**2단계 버그:**

**1단계** — `backend/services/psi_service.py` `get_shortage_summary()` 함수(355라인):
```python
# 문제: available_qty가 None이면 None을 그대로 반환
"available_qty": float(rec.available_qty) if rec.available_qty is not None else None,
```

**2단계** — `backend/workers/psi_monitor.py` 31라인:
```python
# 문제: dict.get(key, default)는 key가 존재하면 default를 사용하지 않음
# 키 'available_qty'는 존재하지만 값이 None → None이 그대로 출력됨
f"필요: {item['required_qty']}, 보유: {item.get('available_qty', 0)}, "
```

`dict.get(key, default)`는 key가 **없을 때만** default를 사용한다. key가 있고 value가 `None`이면 `None`을 반환한다.

### 수정 방법

**수정 A — `backend/services/psi_service.py` (근본 수정)**

`get_shortage_summary()` 함수 355라인:
```python
# Before:
"available_qty": float(rec.available_qty) if rec.available_qty is not None else None,

# After:
"available_qty": float(rec.available_qty) if rec.available_qty is not None else 0.0,
```

**수정 B — `backend/workers/psi_monitor.py` (방어 코드 추가)**

31라인:
```python
# Before:
f"필요: {item['required_qty']}, 보유: {item.get('available_qty', 0)}, "

# After:
f"필요: {item['required_qty']}, 보유: {item.get('available_qty') or 0}, "
```

두 수정을 모두 적용할 것 (A는 근본 수정, B는 방어적 처리).

---

## BUG-3 (MEDIUM): PSI 테이블 빈 화면 플래시

### 증상
PSI 페이지에서 필터 변경 또는 탭 재방문 시 데이터가 있던 테이블이 순간적으로 완전히 비워졌다가 다시 데이터가 나타남 (약 0~2초간 빈 화면).

### 원인 분석
`frontend/src/pages/PSIPage.tsx` 28~39라인 `useQuery`:
```tsx
const { data: matrix, isLoading, ... } = useQuery({
    queryKey: ['psi-matrix-v2', dateFrom, days, expeditorId, supplyType],
    ...
    staleTime: 10_000,
});
```

TanStack Query 기본 동작: `queryKey` 변경 시 이전 data를 `undefined`로 초기화한 뒤 새 데이터 fetch. 이 순간 빈 화면이 렌더링됨.

### 수정 방법

**파일: `frontend/src/pages/PSIPage.tsx`**

TanStack Query v4에서는 `keepPreviousData: true` 옵션 추가:
```tsx
const { data: matrix, isLoading, isPlaceholderData, refetch: refetchMatrix } = useQuery({
    queryKey: ['psi-matrix-v2', dateFrom, days, expeditorId, supplyType],
    queryFn: async () => { ... },
    enabled: viewMode === 'matrix',
    staleTime: 10_000,
    keepPreviousData: true,   // ← 이 옵션 추가
});
```

TanStack Query v5라면:
```tsx
import { keepPreviousData } from '@tanstack/react-query';
// ...
placeholderData: keepPreviousData,   // keepPreviousData: true 대신
```

> TanStack Query 버전 확인: `cat .WebUI/package.json | grep tanstack`  
> v4이면 `keepPreviousData: true`, v5이면 `placeholderData: keepPreviousData`

---

## BUG-4 (MEDIUM): PartList 로딩 시 "0 Lots × 0 품번"

### 증상
PartList 페이지의 Lot 뷰 탭을 열 때 데이터 로딩 중에 탭 타이틀 영역에 "0 Lots × 0 품번"이 잠깐 표시됨 (로딩 완료 후에는 실제 값 "463 Lots × 300 품번" 표시).

### 원인 분석
데이터 로딩 중 `rows?.length ?? 0`과 `part_columns?.length ?? 0`이 `0`을 반환하며, 이 값이 그대로 화면에 렌더링됨.

### 수정 방법

**파일: `frontend/src/pages/PartListPage.tsx`**

Lot 뷰 탭의 카운트 표시 영역을 찾아 로딩 중에는 skeleton 또는 `-`을 표시:

현재 코드 패턴 (정확한 라인은 코드 검색 필요):
```tsx
// 현재 (예상):
<span>{rows?.length ?? 0} Lots × {part_columns?.length ?? 0} 품번</span>
```

수정 후:
```tsx
// 로딩 중이면 "-" 표시, 완료 후 실제 값 표시
{isLoading ? (
    <span className="text-gray-400">- Lots × - 품번</span>
) : (
    <span>{rows?.length ?? 0} Lots × {part_columns?.length ?? 0} 품번</span>
)}
```

PSI 매트릭스 탭의 동일한 패턴도 함께 수정 (로딩 중 "0 품번 × 0 날짜" 표시 동일한 문제 가능성).

---

## BUG-5 (LOW): BOM Import "processing" 영구 잔류

### 증상
Dashboard Import 내역에서 BOM 파일이 status="processing", completed_at="-" 상태로 영구 잔류. 서버 재시작 후에도 해소되지 않음.

### 원인 분석
`backend/api/routes/import_pipeline.py` `process_batch()` 엔드포인트에서:
1. `batch.status = "processing"` 설정 후 commit (155~157라인)
2. BOM 파싱 → DB 저장 중 **서버 프로세스 강제 종료** 또는 **OS 시그널** 발생 시
3. `batch.status = "success"/"failed"` 설정 코드(188~193라인)가 실행되지 않음
4. DB에 "processing" 상태가 영구 잔류

### 수정 방법

**파일: `backend/main.py` (서버 시작 시 복구 로직 추가)**

FastAPI `startup` 이벤트 핸들러에 stuck batch 복구 코드 추가:

```python
@app.on_event("startup")
async def recover_stuck_batches():
    """서버 시작 시 'processing' 상태로 남은 배치를 'failed'로 복구"""
    from core.database import get_session_context
    from models.import_batch import ImportBatch
    from sqlmodel import select
    from datetime import datetime, timedelta

    async with get_session_context() as session:
        # 1시간 이상 processing 상태인 배치만 복구 (진행 중인 것 보호)
        cutoff = datetime.utcnow() - timedelta(hours=1)
        stmt = select(ImportBatch).where(
            ImportBatch.status == "processing",
            ImportBatch.created_at < cutoff
        )
        res = await session.execute(stmt)
        stuck = res.scalars().all()

        for batch in stuck:
            batch.status = "failed"
            batch.error_log = {"error": "서버 재시작으로 인해 중단된 작업"}
            batch.finished_at = datetime.utcnow()
            session.add(batch)

        if stuck:
            await session.commit()
            print(f"[Startup] {len(stuck)}개 stuck batch 복구 완료")
```

> ImportBatch 모델 파일 경로를 확인 후 import 경로 조정할 것.  
> `get_session_context` 사용 불가 시 engine에서 직접 session 생성.

---

## 작업 순서 권고

```
1. BUG-1 (Deadlock) — 먼저 수정. PSI 로딩 지연(약 18초)도 deadlock 해소 후 자연히 개선됨.
2. BUG-2 (None 표시) — 단순 수정, 빠르게 처리.
3. BUG-3 (Empty Flash) — useQuery 옵션 1줄 추가.
4. BUG-4 (0 Lots 표시) — 조건부 렌더링 수정.
5. BUG-5 (Stuck Import) — 스타트업 핸들러 추가.
```

---

## 검증 방법

| BUG | 검증 방법 |
|-----|----------|
| BUG-1 | DP 파일 임포트 → 서버 콘솔에 DeadlockDetectedError 없음 확인 |
| BUG-2 | 티켓 관리 > 자동 생성 티켓 확인 → "보유: 0" 또는 정수값 표시 확인 |
| BUG-3 | PSI 페이지에서 일수 버튼(7일↔14일) 전환 시 빈 화면 없이 이전 데이터 유지 확인 |
| BUG-4 | PartList > Lot 뷰 탭 클릭 → 로딩 중 "- Lots × - 품번" 표시 확인 |
| BUG-5 | 서버 재시작 후 Dashboard > Import 내역 → "processing" 잔류 없음 확인 |
