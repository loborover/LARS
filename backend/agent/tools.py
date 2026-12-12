"""
LARS 에이전트 도구 레지스트리.
각 도구는 기존 서비스 계층을 그대로 호출하며, 결과는 LLM 이 읽을 JSON 문자열로 반환한다.
write=True 도구는 AGENT_ALLOW_WRITE=False 이면 LLM 에게 노출되지 않는다.
"""
import json
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from llm.base import ToolSpec
from services import bom_service, daily_plan_service, logistics_service, psi_service, ticket_service, wip_service

MAX_ROWS = 50  # LLM 컨텍스트 보호용 결과 행 제한

Handler = Callable[[AsyncSession, dict], Awaitable[object]]


@dataclass
class AgentTool:
    spec: ToolSpec
    handler: Handler
    write: bool = False


def _d(value: str | None, default: date | None = None) -> date:
    return date.fromisoformat(value) if value else (default or date.today())


def _trim(rows: list, limit: int = MAX_ROWS) -> dict:
    return {"total": len(rows), "returned": min(len(rows), limit), "rows": rows[:limit]}


# ── 핸들러 ────────────────────────────────────────────────────────────────


async def _query_psi(session, args):
    as_of = _d(args.get("as_of_date"))
    rows = await psi_service.get_shortage_summary(session, as_of)
    rows = sorted(rows, key=lambda r: r["shortage_qty"])  # 부족량 큰 순
    return _trim([
        {
            "part_number": r["part_number"],
            "description": r["description"],
            "date": str(r["psi_date"]),
            "required_qty": r["required_qty"],
            "available_qty": r["available_qty"],
            "shortage_qty": r["shortage_qty"],
        }
        for r in rows
    ]) if rows else {"message": f"{as_of} 기준 부족 항목이 없습니다."}


async def _shortage_outlook(session, args):
    start = _d(args.get("start_date"))
    days = max(1, min(int(args.get("days", 7)), 31))
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        rows = await psi_service.get_shortage_summary(session, d)
        out.append({
            "date": str(d),
            "shortage_item_count": len(rows),
            "worst": sorted(
                [{"part_number": r["part_number"], "shortage_qty": r["shortage_qty"]} for r in rows],
                key=lambda r: r["shortage_qty"],
            )[:5],
        })
    return {"start_date": str(start), "days": days, "outlook": out}


async def _get_bom_tree(session, args):
    tree = await bom_service.get_bom_tree(session, args["model_code"])
    if not tree:
        return {"error": f"모델 {args['model_code']}을 찾을 수 없습니다."}
    data = tree.model_dump() if hasattr(tree, "model_dump") else json.loads(tree.json())
    items = data.get("items", [])
    data["items"] = items[:MAX_ROWS]
    data["item_count"] = len(items)
    return data


async def _bom_where_used(session, args):
    res = await bom_service.bom_reverse_lookup(session, args["part_number"])
    return res.model_dump() if hasattr(res, "model_dump") else json.loads(res.json())


async def _get_dp_summary(session, args):
    d_from = _d(args.get("date_from") or args.get("plan_date"))
    d_to = _d(args.get("date_to"), d_from)
    plans = await daily_plan_service.list_plans(session, date_from=d_from, date_to=d_to, line_code=args.get("line_code"))
    return _trim(plans) if plans else {"message": f"{d_from}~{d_to} 기간의 생산계획이 없습니다."}


async def _list_wip(session, args):
    return _trim(await wip_service.list_wip(session, location_code=args.get("location_code")))


async def _list_supplier_locations(session, args):
    rows = await logistics_service.get_supplier_locations(session)
    name = (args.get("vendor_name") or "").strip()
    if name:
        rows = [r for r in rows if name.lower() in (r.get("vendor_name") or "").lower()]
    return _trim(rows)


async def _list_plant_routes(session, args):
    zones = {z.id: z.name for z in await logistics_service.get_plant_zones(session)}
    routes = await logistics_service.get_plant_routes(session)
    return _trim([
        {
            "id": r.id,
            "from_zone": zones.get(r.from_zone_id, r.from_zone_id),
            "to_zone": zones.get(r.to_zone_id, r.to_zone_id),
            "route_type": r.route_type,
            "label": r.label,
            "distance_m": r.distance_m,
            "duration_sec": r.duration_sec,
            "is_bidirectional": r.is_bidirectional,
        }
        for r in routes
    ])


async def _list_tickets(session, args):
    status = args.get("status", "open")
    tickets = await ticket_service.list_tickets(
        session,
        status=None if status == "all" else status,
        priority=args.get("priority"),
        category=args.get("category"),
        limit=20,
    )
    return [
        {"id": t.id, "title": t.title, "status": t.status, "priority": t.priority,
         "category": t.category, "created_at": str(t.created_at)}
        for t in tickets
    ]


async def _create_ticket(session, args):
    ticket = await ticket_service.create_ticket(
        session,
        title=args["title"],
        description=args.get("description", ""),
        priority=args.get("priority", "normal"),
        category=args.get("category"),
        created_by_agent="LARS-Agent",
    )
    return {"created_ticket_id": ticket.id, "title": ticket.title}


# ── 레지스트리 ────────────────────────────────────────────────────────────

_DATE = {"type": "string", "description": "날짜 (YYYY-MM-DD). 생략 시 오늘."}

TOOLS: list[AgentTool] = [
    AgentTool(ToolSpec("query_psi", "특정 날짜의 PSI(수급 현황) 부족 품목을 부족량이 큰 순으로 조회합니다.",
                       {"type": "object", "properties": {"as_of_date": _DATE}}), _query_psi),
    AgentTool(ToolSpec("shortage_outlook", "시작일부터 N일간 날짜별 부족 품목 수와 부족량 상위 5개 품목을 조회합니다. 향후 수급 위험 판단에 사용합니다.",
                       {"type": "object", "properties": {
                           "start_date": _DATE,
                           "days": {"type": "integer", "description": "조회 일수 (1~31, 기본 7)"}}}), _shortage_outlook),
    AgentTool(ToolSpec("get_bom_tree", "특정 모델의 BOM(자재명세서) 구성 부품을 조회합니다.",
                       {"type": "object", "properties": {"model_code": {"type": "string", "description": "모델 코드"}},
                        "required": ["model_code"]}), _get_bom_tree),
    AgentTool(ToolSpec("bom_where_used", "특정 부품이 사용되는 모델 목록(역전개)을 조회합니다. 부족 부품의 영향 범위 파악에 사용합니다.",
                       {"type": "object", "properties": {"part_number": {"type": "string", "description": "부품 번호"}},
                        "required": ["part_number"]}), _bom_where_used),
    AgentTool(ToolSpec("get_dp_summary", "기간·라인별 일일 생산계획(DP) 요약을 조회합니다.",
                       {"type": "object", "properties": {
                           "date_from": _DATE, "date_to": {"type": "string", "description": "종료일 (YYYY-MM-DD). 생략 시 시작일과 동일."},
                           "line_code": {"type": "string", "description": "생산 라인 코드 (선택)"}}}), _get_dp_summary),
    AgentTool(ToolSpec("list_wip", "공정 위치별 표준 재공(WIP) 목표 수량과 안전재고를 조회합니다.",
                       {"type": "object", "properties": {"location_code": {"type": "string", "description": "위치 코드 (선택)"}}}), _list_wip),
    AgentTool(ToolSpec("list_supplier_locations", "협력사 위치, 주소, 납품 리드타임(일)을 조회합니다.",
                       {"type": "object", "properties": {"vendor_name": {"type": "string", "description": "협력사명 일부 (선택)"}}}), _list_supplier_locations),
    AgentTool(ToolSpec("list_plant_routes", "공장 내 구역 간 물류 경로(이동수단, 거리 m, 소요시간 초)를 조회합니다.",
                       {"type": "object", "properties": {}}), _list_plant_routes),
    AgentTool(ToolSpec("list_tickets", "업무 티켓 목록을 조회합니다.",
                       {"type": "object", "properties": {
                           "status": {"type": "string", "enum": ["open", "in_progress", "resolved", "all"]},
                           "priority": {"type": "string", "enum": ["low", "normal", "high", "urgent"]},
                           "category": {"type": "string"}}}), _list_tickets),
    AgentTool(ToolSpec("create_ticket", "업무 티켓을 생성합니다. 수급 부족, 긴급 자재 요청 등 현안 등록에 사용합니다. 사용자가 등록을 요청했거나 명백히 필요한 경우에만 사용하세요.",
                       {"type": "object", "properties": {
                           "title": {"type": "string", "description": "티켓 제목"},
                           "description": {"type": "string", "description": "상세 내용"},
                           "priority": {"type": "string", "enum": ["low", "normal", "high", "urgent"]},
                           "category": {"type": "string", "description": "예: shortage, quality, logistics"}},
                        "required": ["title", "description"]}), _create_ticket, write=True),
]

_BY_NAME = {t.spec.name: t for t in TOOLS}


def available_tools(allow_write: bool) -> list[AgentTool]:
    return [t for t in TOOLS if allow_write or not t.write]


# 하위 호환: 기존 코드가 참조하던 스키마 목록
TOOL_SCHEMAS = [{"name": t.spec.name, "description": t.spec.description, "parameters": t.spec.parameters} for t in TOOLS]


async def execute_tool(tool_name: str, tool_args: dict, session: AsyncSession, allow_write: bool = True) -> str:
    """Tool 이름과 인자를 받아 실행하고 JSON 문자열로 결과 반환 (예외는 오류 JSON 으로 변환)"""
    tool = _BY_NAME.get(tool_name)
    if tool is None:
        return json.dumps({"error": f"알 수 없는 Tool: {tool_name}"}, ensure_ascii=False)
    if tool.write and not allow_write:
        return json.dumps({"error": f"'{tool_name}' 은(는) 데이터 변경 도구로, 현재 설정에서 허용되지 않습니다."}, ensure_ascii=False)
    try:
        result = await tool.handler(session, tool_args or {})
        return json.dumps(result, ensure_ascii=False, default=str)
    except Exception as e:  # 도구 오류는 LLM 에게 전달하여 스스로 복구하도록 한다
        try:
            await session.rollback()
        except Exception:
            pass
        return json.dumps({"error": f"{type(e).__name__}: {e}"}, ensure_ascii=False)
