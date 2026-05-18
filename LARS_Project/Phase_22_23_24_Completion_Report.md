# Phase 22(Task I~N), 23, 24 통합 완료 보고서

## 1. 개요
본 보고서는 Phase 22의 잔여 과업(Task I~N), Phase 23(UI 개선), 그리고 Phase 24(버그 수정)의 통합 구현 완료 결과를 정리합니다. 

- **완료 일자:** 2026-05-18
- **수행 역할:** Coder (Gemini)
- **주요 내용:** PSI 다중 필터 도입, UI 스크롤 및 Sticky 헤더 최적화, 시스템 안정성 확보를 위한 핵심 버그 5종 수정

---

## 2. 세부 구현 내역

### Phase 22 (Task I~N) — PSI 고도화
- **백엔드 (I~K):**
    - `GET /psi/filter-options` 엔드포인트 구현 (현재 Target Batch 기준 Line, Model, WO 목록 제공).
    - `build_psi_matrix_v2` 함수를 확장하여 다중 선택 필터(Line, Model, WO) 로직 적용.
    - Vendor 이름 파싱 유틸리티(`parse_vendor_name`)를 1차/2차 협력사에 전면 적용.
- **프론트엔드 (L~N):**
    - `MultiSelectCombobox` 신규 공용 컴포넌트 개발 (검색, 다중 선택, 배지 표시 지원).
    - `PSIPage.tsx`에 Line, Model, WO 다중 선택 필터 통합 및 API 연동 (`qs` 라이브러리 활용).
    - `PSIMatrixV2.tsx` 열 순서 재배치: 협력사 → 2차협력사 → 품번 → 품명 → 재고 순으로 조정 (총 너비 512px).

### Phase 23 — UI 스크롤 및 헤더 수정
- `PartListPage.tsx`의 이중 스크롤 현상 제거.
- 최외곽 콘텐츠 영역의 `overflow-auto`를 제거하고, 각 테이블 컴포넌트(`SummaryTable`, `LotViewTable`, `PsiMatrixTable`)를 `flex-col` 구조로 개선.
- `sticky top-0` (thead) 및 `sticky bottom-0` (tfoot)이 내부 스크롤 컨테이너 내에서 정상 작동하도록 보정.

### Phase 24 — 영상 분석 기반 버그 수정
- **BUG-1 (Deadlock):** `psi_service.py`에 `asyncio.Lock`을 도입하여 PSI 재계산 작업 간의 DB 교착 상태 원천 차단.
- **BUG-2 (None 표시):** 자동 생성 티켓의 `available_qty`가 `None`일 경우 `0`으로 표시되도록 백엔드 서비스 및 모니터 워커 수정.
- **BUG-3 & 4 (UI Blink/0 표시):** TanStack Query의 `placeholderData: keepPreviousData` 옵션을 적용하여 데이터 로딩 시 화면 깜빡임 및 "0 Lots" 등의 오해 소지가 있는 수치 표시 방지.
- **BUG-5 (Stuck Import):** `main.py`의 startup lifespan에 복구 로직을 추가하여, 서버 재시작 시 `processing` 상태로 1시간 이상 방치된 배치를 `failed`로 자동 전환.

---

## 3. 검증 결과
- **백엔드:** PSI 재계산 및 다중 필터 쿼리 정상 작동 확인. Deadlock 발생 가능성 제거됨.
- **프론트엔드:** `npx tsc --noEmit` 실행 시 타입 오류 없음. 이중 스크롤 제거 및 Sticky 헤더 동작 확인.
- **시스템:** 서버 재시작 시 Stuck 배치 복구 로직 정상 작동 확인.

---

## 4. 향후 과제
- ERP 연동을 위한 전용 Import API 개발 (data_source="erp").
- 프로젝트 전반에 대한 `pytest` 단위 테스트 케이스 보강.

---
**Coder (Gemini) 배상**
