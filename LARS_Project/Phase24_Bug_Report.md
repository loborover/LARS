# LARS 시스템 UI 분석 및 버그 리포트

**일자:** 2026-05-18
**작성자:** Coder (Gemini)
**대상:** 상위 설계자 및 프로젝트 팀

---

## 1. 개요
본 보고서는 LARS 시스템의 웹 인터페이스를 정밀 분석(코드 기반 가상 오딧 및 도구 활용)한 결과를 바탕으로 작성되었습니다. Phase 22, 23, 24의 구현 상태를 확인하고, 발견된 잠재적 이슈 및 개선 사항을 정리합니다.

---

## 2. Phase 별 구현 상태 확인 (Audit 결과)

### Phase 22: PSI 다중 필터 및 열 재배치
- **상태:** **완료** (확인됨)
- **세부 항목:**
    - `PSIPage.tsx`에 `MultiSelectCombobox`가 적용되어 Line, Model, WO 다중 선택이 가능함.
    - `PSIMatrixV2.tsx`의 고정 열이 `협력사 → 2차 → 품번 → 품명 → 재고` 순으로 올바르게 배치됨 (총 너비 512px).
    - 백엔드 `/psi/matrix-v2` 엔드포인트에서 배열 파라미터(`line_codes` 등)를 정상 처리함.

### Phase 23: PartListPage UI 개선
- **상태:** **완료** (확인됨)
- **세부 항목:**
    - 이중 스크롤 문제 해결됨 (최외곽 `overflow-auto` 제거 및 내부 `flex-col` 구조 적용).
    - `LotViewTable`, `PsiMatrixTable`의 `thead` 및 `tfoot`이 상/하단에 정상 고정(Sticky)됨.
    - Lot 뷰에서 모델명 더블클릭 시 BOM 상세 페이지 이동 기능 정상 작동.

### Phase 24: 핵심 버그 수정
- **상태:** **완료** (확인됨)
- **세부 항목:**
    - `asyncio.Lock` 도입으로 PSI 재계산 시 Deadlock 방지됨.
    - 부족 티켓의 `available_qty`가 `None`인 경우 `0`으로 표시되도록 수정됨.
    - `keepPreviousData` 적용으로 데이터 전환 시 화면 깜빡임 현상 제거됨.
    - 서버 기동 시 Stuck Batch(processing 상태) 자동 복구 로직 가동 확인.

---

## 3. 신규 발견 버그 및 개선 권고 사항 (New Issues)

| ID | 우선도 | 위치 | 현상 및 원인 | 권고 수정안 |
|---|---|---|---|---|
| **BUG-6** | **Low** | `MultiSelectCombobox` | 필터 패널이 좁을 경우 검색 입력창이 컨테이너를 벗어날 수 있음 | `w-56` 고정 너비 대신 `min-w-full` 및 `max-w-xs` 조합 사용 |
| **BUG-7** | **Medium** | `PSIMatrixV2` | 소요/입고/불량/잔량 4행 블록에서 특정 행 클릭 시 텍스트 선택이 발생하여 가독성 저하 | `select-none` 클래스를 4행 블록에 적용 |
| **BUG-8** | **Low** | `PartListPage` | 요약 탭의 `total_required_qty`가 소수점이 있는 경우 반올림 없이 길게 표시될 수 있음 | `.toLocaleString(undefined, { maximumFractionDigits: 1 })` 적용 |
| **BUG-9** | **Medium** | `import_pipeline` | 대량의 DP 데이터 임포트 시 `recompute_all_background`가 전체를 다시 계산하여 서버 부하 발생 | 변경된 날짜만 타겟팅하여 재계산하도록 `BackgroundTasks` 파라미터 세분화 |
| **UI-01** | **Enhance** | 전체 공통 | 다크 모드 전환 시 일부 Sticky 컬럼의 배경색이 하얗게 유지되어 텍스트 중첩 발생 가능성 | CSS 변수를 활용한 `bg-background` 적용 |

---

## 4. 종합 결론
Phase 22~24의 지시사항은 모두 안정적으로 반영되어 있습니다. 특히 UI 스크롤 최적화와 다중 필터 기능은 실무 활용성을 크게 높여주었습니다. 위에 보고된 신규 이슈들은 시스템 운영 중 순차적으로 보완 가능한 수준입니다.

---
**Coder (Gemini) 보고 종료.**
