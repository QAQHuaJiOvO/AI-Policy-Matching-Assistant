"""匹配 API

实时匹配采用「异步任务 + SSE 流式」模式：
- POST /match/realtime 立即返回 task_id，匹配在后台独立执行（独立 DB 会话，
  不绑定 HTTP 请求生命周期），结果写入 Redis——客户端断开不会丢失。
- GET /match/stream/{task_id} 以 SSE 流逐批推送 LLM 结果（边算边看）。
- GET /match/task/{task_id} 查询状态/结果（轮询兜底、断线重连）。

Redis 不可用时（如内存模式测试）退化为同步匹配，保证基础可用。
对应设计文档 §10.2 实时匹配 API（异步化 + 流式改造）。
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.api.v1._sse import format_sse as _sse
from app.core.database import async_session_factory
from app.core.redis_client import (
    cache_json_get,
    cache_json_set,
    is_redis_available,
)
from app.schemas.match import (
    MatchResponse,
    MatchResultResponse,
    MatchTaskResponse,
    MatchTaskStatusResponse,
    RealtimeMatchRequest,
)
from app.models.match_result import MatchResult
from app.models.policy import Policy
from app.models.user import User
from app.services.matcher.match_pipeline import MatchPipeline
from app.utils.id_gen import gen_task_id

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/match", tags=["匹配"])

# 任务结果在 Redis 的保留时长（秒）：匹配完成后给客户端轮询/重连留足窗口
MATCH_TASK_TTL = 3600
# Redis key 模板：match:task:{task_id}
_TASK_KEY = "match:task:{}"

# 进程内任务表：task_id -> {"task": asyncio.Task, "queue": asyncio.Queue}。
# queue 缓存逐批 LLM 结果供 SSE 流读取。仅单 worker 有效；多 worker 横向扩展
# 时需改为共享存储 + 分布式任务队列（如 Celery/RQ）。
_running_tasks: dict[str, dict[str, Any]] = {}

# 匹配结果落 Redis 时保留的字段（与 MatchResponse 对齐）
_RESULT_FIELDS = (
    "total",
    "items",
    "suggestions",
    "used_llm_backend",
    "used_embedding_backend",
)


@router.post("/realtime", response_model=MatchTaskResponse)
async def realtime_match(req: RealtimeMatchRequest) -> MatchTaskResponse:
    """实时匹配（异步任务化）

    立即返回 task_id，匹配在后台独立 DB 会话中执行，不绑定本请求周期——
    客户端断开不会丢失结果。用 GET /match/stream/{task_id} 看逐批进度，
    或 GET /match/task/{task_id} 轮询终态。

    Redis 不可用时退化为同步匹配（原行为），result 字段直接携带完整结果。
    """
    # Redis 不可用：退化为同步，保证基础可用（兼容内存模式测试）
    if not is_redis_available():
        async with async_session_factory() as db:
            pipeline = MatchPipeline(db=db)
            result = await pipeline.match_realtime(
                user_type=req.user_type,
                profile=req.profile,
                top_k=req.top_k,
                user_id=req.user_id,
            )
            # 实名匹配结果落库（匿名 req.user_id 为空则跳过）；落库失败不影响返回
            if req.user_id:
                try:
                    await pipeline.persist_results(
                        db=db,
                        user_id=req.user_id,
                        user_type=req.user_type,
                        entity_id=None,
                        items=result.get("items", []),
                    )
                    await db.commit()
                except Exception as persist_err:
                    logger.warning("匹配结果落库失败（不影响本次返回）: %s", persist_err)
                    await db.rollback()
        return MatchTaskResponse(task_id="", status="done", result=MatchResponse(**result))

    task_id = gen_task_id()
    queue: asyncio.Queue = asyncio.Queue()
    await cache_json_set(
        _TASK_KEY.format(task_id),
        {"status": "pending", "created_at": datetime.now(timezone.utc).isoformat()},
        ttl_seconds=MATCH_TASK_TTL,
    )

    # 启动后台任务：create_task 创建的协程独立于请求，请求取消不影响它（防断开的关键）
    task = asyncio.create_task(
        _run_match(task_id, queue, req.user_type, req.profile, req.top_k, req.user_id),
        name=f"match:{task_id}",
    )
    _running_tasks[task_id] = {"task": task, "queue": queue}
    task.add_done_callback(lambda t, tid=task_id: _running_tasks.pop(tid, None))

    logger.info("匹配任务已提交: task_id=%s, user_type=%s", task_id, req.user_type)
    return MatchTaskResponse(task_id=task_id, status="pending")


async def _run_match(
    task_id: str,
    queue: asyncio.Queue,
    user_type: str,
    profile: dict,
    top_k: int,
    user_id: Optional[str],
) -> None:
    """后台执行匹配，逐批结果与终态写入 Redis + queue。

    on_batch 回调把每批 LLM 结果（未排序）推入 queue 供 SSE 流读取；
    全部完成后把排序后的完整结果同时落 Redis 和 queue。
    所有异常都被捕获记为 failed，绝不向外抛出——避免后台任务静默丢失。
    """
    key = _TASK_KEY.format(task_id)

    async def on_batch(batch_items: list[dict], meta: Optional[dict] = None) -> None:
        evt: dict[str, Any] = {"type": "progress", "items": batch_items}
        if meta:
            # 精细匹配逐批进度：候选总数 / 累计已匹配 / 总批数 / 已完成批数
            evt.update(meta)
        await queue.put(evt)

    async def on_progress(payload: dict) -> None:
        # 阶段进度事件（loading/filtering/recalling/matching/ranking）
        await queue.put({"type": "stage", **payload})

    try:
        await cache_json_set(key, {"status": "running"}, ttl_seconds=MATCH_TASK_TTL)
        async with async_session_factory() as db:
            pipeline = MatchPipeline(db=db)
            result = await pipeline.match_realtime(
                user_type=user_type,
                profile=profile,
                top_k=top_k,
                user_id=user_id,
                on_batch=on_batch,
                on_progress=on_progress,
            )
            # 实名匹配结果落库（匿名 user_id 为空则跳过）；落库失败不影响返回
            if user_id:
                try:
                    await pipeline.persist_results(
                        db=db,
                        user_id=user_id,
                        user_type=user_type,
                        entity_id=None,
                        items=result.get("items", []),
                    )
                    await db.commit()
                except Exception as persist_err:
                    logger.warning("匹配结果落库失败（不影响本次返回）: %s", persist_err)
                    await db.rollback()
        final = {f: result.get(f) for f in _RESULT_FIELDS}
        await cache_json_set(key, {"status": "done", **final}, ttl_seconds=MATCH_TASK_TTL)
        await queue.put({"type": "done", "result": final})
        logger.info("匹配任务完成: task_id=%s, total=%s", task_id, result.get("total"))
    except Exception as e:
        # 兜底：任何错误都记为 failed，保证客户端能拿到明确终态
        logger.exception("匹配任务失败: task_id=%s", task_id)
        msg = f"{type(e).__name__}: {e}"
        await cache_json_set(key, {"status": "failed", "error": msg}, ttl_seconds=MATCH_TASK_TTL)
        await queue.put({"type": "error", "error": msg})
    finally:
        # sentinel：通知 SSE 流读取方结束
        await queue.put(None)


@router.get("/stream/{task_id}")
async def stream_match(task_id: str) -> StreamingResponse:
    """SSE 流：逐阶段推送匹配进度（边算边看）

    事件类型：stage（阶段进度：加载/筛选/召回/精细匹配/排序）/ progress（一批 LLM
    结果，未排序，含已匹配 N / 候选 M 计数）/ done（排序后全部 + 建议）/
    error / close。迟到的连接（任务已从内存表移除）从 Redis 补发终态后结束。
    """
    info = _running_tasks.get(task_id)
    if info is None:
        # 任务已从内存表移除（结束）或不存在：从 Redis 补发终态
        data = await cache_json_get(_TASK_KEY.format(task_id))
        if not data:
            raise HTTPException(status_code=404, detail=f"任务不存在或已过期: {task_id}")

        async def late() -> Any:
            status = data.get("status")
            if status == "done":
                yield _sse({"type": "done", "result": {f: data.get(f) for f in _RESULT_FIELDS}})
            elif status == "failed":
                yield _sse({"type": "error", "error": data.get("error", "")})
            yield _sse({"type": "close"})

        return StreamingResponse(late(), media_type="text/event-stream")

    queue: asyncio.Queue = info["queue"]

    async def gen() -> Any:
        while True:
            msg = await queue.get()
            if msg is None:
                yield _sse({"type": "close"})
                break
            yield _sse(msg)
            if msg.get("type") in ("done", "error"):
                yield _sse({"type": "close"})
                break

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("/task/{task_id}", response_model=MatchTaskStatusResponse)
async def get_match_task(task_id: str) -> MatchTaskStatusResponse:
    """查询匹配任务状态与结果（轮询 / 断线重连兜底）

    status：pending（排队）/ running（计算中）/ done（完成，带 result）/ failed（失败，带 error）。
    """
    if not is_redis_available():
        raise HTTPException(status_code=503, detail="任务结果存储不可用（Redis 未连接）")
    data = await cache_json_get(_TASK_KEY.format(task_id))
    if not data:
        raise HTTPException(status_code=404, detail=f"任务不存在或已过期: {task_id}")

    status = data.get("status", "pending")
    resp = MatchTaskStatusResponse(task_id=task_id, status=status, error=data.get("error", ""))
    if status == "done":
        resp.result = MatchResponse(**{f: data.get(f) for f in _RESULT_FIELDS})
    return resp


# 新鲜度判断的容忍窗口（秒）：避免「画像刚保存、紧接着 daily 跑完」的临界抖动
_FRESHNESS_TOLERANCE_SECONDS = 1


async def _load_profile_for_suggestions(db: AsyncSession, user: User) -> dict[str, Any]:
    """轻量加载 ``_generate_suggestions`` 所需的画像字段（不触发 LLM / 向量）。

    ``_generate_suggestions`` 只检查这些 key 是否为空：
    企业 → qualifications / revenue_estimate / rd_ratio；
    个人 → education / employment_status / social_security_years / special_identities。
    """
    if user.user_type == "enterprise":
        from app.models.enterprise import Enterprise

        ent = (
            await db.execute(
                select(Enterprise).where(Enterprise.user_id == user.id)
            )
        ).scalar_one_or_none()
        if not ent:
            return {}
        return {
            "qualifications": ent.qualifications,
            "revenue_estimate": ent.revenue_estimate,
            "rd_ratio": ent.rd_ratio,
        }

    from app.models.individual import Individual

    ind = (
        await db.execute(select(Individual).where(Individual.user_id == user.id))
    ).scalar_one_or_none()
    if not ind:
        return {}
    return {
        "education": ind.education,
        "employment_status": ind.employment_status,
        "social_security_years": ind.social_security_years,
        "special_identities": ind.special_identities,
    }


@router.get("/user/{user_id}", response_model=MatchResponse)
async def get_match_by_user(
    user_id: str,
    db: AsyncSession = Depends(get_db),
):
    """查库优先：返回该用户最新一批预计算匹配结果（秒回）。

    命中且新鲜 → 直接拼 ``MatchResponse`` 返回（``suggestions`` 现场用画像 +
    items 重新生成）。缺失或过期 → 404，detail.code 引导调用
    ``POST /match/realtime`` 触发实时重算并落库。本端点不做阻塞式实时重算
    （避免 ~70s hang）。

    新鲜度判据：结果 ``created_at`` 必须晚于「画像最新更新时间」和「本批涉及
    政策的最新更新时间」（减容忍窗口）——画像 / 政策变动后老结果失效。
    """
    # 1. 查最新一批结果 + JOIN policies 取展示字段（一次查询，避免 N+1）
    rows = (
        await db.execute(
            select(MatchResult, Policy)
            .join(Policy, MatchResult.policy_id == Policy.policy_id, isouter=True)
            .where(MatchResult.user_id == user_id)
            .order_by(MatchResult.match_score.desc().nullslast())
        )
    ).all()

    if not rows:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "no_cached_result",
                "message": "暂无预计算结果，请调用 POST /match/realtime 触发匹配",
            },
        )

    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail=f"用户不存在: {user_id}")

    # 2. 新鲜度判断
    results = [mr for mr, _ in rows]
    result_created_at = max(r.created_at for r in results)

    profile_updated_at = user.updated_at or result_created_at

    policy_ids = {r.policy_id for r in results}
    policies_max_updated = (
        await db.execute(
            select(func.max(Policy.updated_at)).where(Policy.policy_id.in_(policy_ids))
        )
    ).scalar_one_or_none() or result_created_at

    threshold = max(profile_updated_at, policies_max_updated)
    fresh = result_created_at >= threshold - timedelta(
        seconds=_FRESHNESS_TOLERANCE_SECONDS
    )
    if not fresh:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "stale_result",
                "message": "预计算结果已过期（画像或政策有更新），请调用 POST /match/realtime 刷新",
            },
        )

    # 3. 新鲜 → 拼 MatchResponse
    items: list[dict[str, Any]] = []
    for mr, pol in rows:
        items.append(
            {
                "policy_id": mr.policy_id,
                "policy_title": pol.title if pol else "",
                "match_score": mr.match_score or 0,
                "match_level": mr.match_level or "",
                "recommendation": mr.recommendation or "",
                "condition_analysis": mr.condition_analysis or [],
                "support_summary": mr.support_summary or "",
                "risk_notes": mr.risk_notes or [],
                "application_deadline": mr.application_deadline,
                "days_remaining": mr.days_remaining,
                "department": (pol.department or "") if pol else "",
                "region_name": (pol.region_name or "") if pol else "",
                "publish_year": pol.publish_date.year if pol and pol.publish_date else None,
                "level": (pol.level or "") if pol else "",
            }
        )

    # 4. suggestions 现场生成（复用 static 方法，无需构造完整 pipeline）
    profile = await _load_profile_for_suggestions(db, user)
    suggestions = MatchPipeline._generate_suggestions(profile, user.user_type, items)

    return MatchResponse(
        total=len(items),
        items=items,
        suggestions=suggestions,
        used_llm_backend="",  # 离线结果不标注后端
        used_embedding_backend="",
    )


@router.get("/{match_id}", response_model=MatchResultResponse)
async def get_match(
    match_id: str,
    db: AsyncSession = Depends(get_db),
):
    """获取匹配详情（已落库的历史匹配记录）"""
    from app.models.match_result import MatchResult

    match = await db.get(MatchResult, match_id)
    if not match:
        raise HTTPException(status_code=404, detail=f"匹配记录不存在: {match_id}")

    from app.models.policy import Policy

    policy = await db.get(Policy, match.policy_id)
    policy_title = policy.title if policy else ""

    return MatchResultResponse(
        match_id=match.match_id,
        user_id=match.user_id,
        entity_id=match.entity_id,
        policy_id=match.policy_id,
        policy_title=policy_title,
        match_score=match.match_score or 0,
        match_level=match.match_level or "",
        recommendation=match.recommendation or "",
        condition_analysis=match.condition_analysis or [],
        support_summary=match.support_summary or "",
        risk_notes=match.risk_notes or [],
        application_deadline=match.application_deadline,
        days_remaining=match.days_remaining,
    )
