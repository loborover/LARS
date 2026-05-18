# Phase 23 Coder Instructions — PartListPage 이중 스크롤 및 Sticky 헤더 수정

## 문제 설명

`PartListPage.tsx`의 Lot 뷰, PSI 매트릭스, 요약 탭 모두 세로 스크롤바가 이중으로 겹쳐 표시되고, 아래로 스크롤 시 thead 머리말 행이 따라오지 않고 깨진다.

---

## 원인

`PartListPage` 컴포넌트 콘텐츠 영역(반환 JSX 하단)에 `overflow-auto`가 지정된 외부 div가 있다.
그 내부의 `SummaryTable`, `LotViewTable`, `PsiMatrixTable` 컴포넌트들도 각자 `overflow-auto`를 가진 내부 div를 보유한다.
두 개의 스크롤 컨테이너가 중첩되어 스크롤바가 이중으로 렌더링되고, `thead`의 `sticky top-0`이 의도한 내부 스크롤 컨테이너 기준이 아닌 외부 컨테이너 기준으로 동작하여 헤더가 뷰포트를 벗어난다.

---

## 수정 대상 파일

`WebUI/src/pages/PartListPage.tsx` 단일 파일만 수정한다.

---

## Task 23-A — 외부 콘텐츠 div `overflow-auto` 제거

### 위치

`PartListPage` 컴포넌트 반환 JSX 내부, 로딩 스피너·SummaryTable·LotViewTable·PsiMatrixTable을 감싸는 최외곽 콘텐츠 div.

현재 코드:
```tsx
<div className="flex-1 min-h-0 mt-2 overflow-auto">
```

수정 후:
```tsx
<div className="flex-1 min-h-0 mt-2 overflow-hidden">
```

`overflow-auto`를 `overflow-hidden`으로 교체한다. 이 div는 스크롤을 담당하지 않는다.

---

## Task 23-B — `SummaryTable` 내부 div 구조 수정

### 위치

`SummaryTable` 함수형 컴포넌트 내부 반환 JSX.

현재 코드:
```tsx
<div className="bg-white rounded-xl shadow-sm border overflow-hidden">
  <div className="max-h-[calc(100vh-280px)] overflow-auto">
```

수정 후:
```tsx
<div className="bg-white rounded-xl shadow-sm border overflow-hidden h-full flex flex-col">
  <div className="flex-1 min-h-0 overflow-auto">
```

변경 사항:
- 외부 wrapper에 `h-full flex flex-col` 추가
- 내부 scroll div에서 `max-h-[calc(100vh-280px)]` 제거, `flex-1 min-h-0` 추가

---

## Task 23-C — `LotViewTable` 내부 div 구조 수정

### 위치

`LotViewTable` 함수형 컴포넌트 내부 반환 JSX (빈 데이터 early return 이후의 정상 반환).

현재 코드:
```tsx
<div className="bg-white rounded-xl shadow-sm border overflow-hidden">
  <div className="overflow-auto max-h-[calc(100vh-280px)]">
```

수정 후:
```tsx
<div className="bg-white rounded-xl shadow-sm border overflow-hidden h-full flex flex-col">
  <div className="flex-1 min-h-0 overflow-auto">
```

변경 사항:
- 외부 wrapper에 `h-full flex flex-col` 추가
- 내부 scroll div에서 `max-h-[calc(100vh-280px)]` 제거, `flex-1 min-h-0` 추가

---

## Task 23-D — `PsiMatrixTable` 내부 div 구조 수정

### 위치

`PsiMatrixTable` 함수형 컴포넌트 내부 반환 JSX (빈 데이터 early return 이후의 정상 반환).

현재 코드:
```tsx
<div className="bg-white rounded-xl shadow-sm border overflow-hidden">
  <div className="overflow-auto max-h-[calc(100vh-280px)]">
```

수정 후:
```tsx
<div className="bg-white rounded-xl shadow-sm border overflow-hidden h-full flex flex-col">
  <div className="flex-1 min-h-0 overflow-auto">
```

변경 사항:
- 외부 wrapper에 `h-full flex flex-col` 추가
- 내부 scroll div에서 `max-h-[calc(100vh-280px)]` 제거, `flex-1 min-h-0` 추가

---

## 수정 결과 (완료 후 기대 동작)

| 항목 | 수정 전 | 수정 후 |
|---|---|---|
| 세로 스크롤바 | 페이지 레벨 + 테이블 레벨 이중 표시 | 테이블 내부 단일 스크롤바만 표시 |
| thead 고정 | 스크롤 시 머리말 행 이탈 | 스크롤 시 thead 상단 고정 유지 |
| tfoot 고정 (PSI) | 스크롤 시 합계 행 이탈 | 스크롤 시 tfoot 하단 고정 유지 |

---

## 검증 체크리스트

```
[ ] Lot 뷰 탭 진입 시 세로 스크롤바가 1개만 표시됨
[ ] Lot 뷰 세로 스크롤 시 날짜/W.O/모델/계획수량 머리말 행이 상단에 고정됨
[ ] PSI 매트릭스 탭 세로 스크롤 시 헤더 2행이 상단에 고정됨
[ ] PSI 매트릭스 탭 세로 스크롤 시 일별 합계 tfoot 행이 하단에 고정됨
[ ] 요약 탭 스크롤 정상 동작
[ ] 가로 스크롤은 기존과 동일하게 동작
[ ] npx tsc --noEmit 오류 0건
```

---

## 참고 — 수정 위치 요약

| 수정 위치 | 현재 클래스 | 수정 후 클래스 |
|---|---|---|
| 콘텐츠 외부 div (PartListPage JSX) | `flex-1 min-h-0 mt-2 overflow-auto` | `flex-1 min-h-0 mt-2 overflow-hidden` |
| SummaryTable 외부 wrapper | `bg-white rounded-xl shadow-sm border overflow-hidden` | `... h-full flex flex-col` 추가 |
| SummaryTable 내부 scroll div | `max-h-[calc(100vh-280px)] overflow-auto` | `flex-1 min-h-0 overflow-auto` |
| LotViewTable 외부 wrapper | `bg-white rounded-xl shadow-sm border overflow-hidden` | `... h-full flex flex-col` 추가 |
| LotViewTable 내부 scroll div | `overflow-auto max-h-[calc(100vh-280px)]` | `flex-1 min-h-0 overflow-auto` |
| PsiMatrixTable 외부 wrapper | `bg-white rounded-xl shadow-sm border overflow-hidden` | `... h-full flex flex-col` 추가 |
| PsiMatrixTable 내부 scroll div | `overflow-auto max-h-[calc(100vh-280px)]` | `flex-1 min-h-0 overflow-auto` |
