"""每日定时任务：全量匹配

遍历所有有画像的用户（企业 + 个人），调用 MatchPipeline 重新匹配。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


async def daily_full_match() -> dict:
    """执行全量匹配"""
    from app.core.database import async_session_factory
    from app.models.enterprise import Enterprise
    from app.models.individual import Individual
    from app.models.user import User
    from app.services.matcher.match_pipeline import MatchPipeline

    pipeline = MatchPipeline()
    total = 0
    errors = []

    async with async_session_factory() as db:
        # 查询所有有画像的用户
        stmt = User.__table__.select().where(
            User.profile_completeness > 0
        )
        result = await db.execute(stmt)
        users = result.scalars().all()

        if not users:
            logger.info("无活跃用户需要匹配")
            return {"task": "daily_match", "total": 0, "success": 0, "errors": []}

        logger.info("开始全量匹配: %d 个活跃用户", len(users))
        for user in users:
            try:
                # 加载画像数据
                if user.user_type == "enterprise":
                    ent_result = await db.execute(
                        Enterprise.__table__.select().where(
                            Enterprise.user_id == user.id
                        )
                    )
                    enterprise = ent_result.scalar_one_or_none()
                    if enterprise:
                        profile = {
                            "name": enterprise.name,
                            "industry_code": enterprise.industry_code,
                            "industry_name": enterprise.industry_name,
                            "region_code": enterprise.reg_address or "",
                            "industry_tags": enterprise.industry_tags or [],
                            "qualifications": enterprise.qualifications or [],
                            "is_above_designated": enterprise.is_above_designated,
                            "revenue_estimate": enterprise.revenue_estimate,
                            "employee_count": enterprise.employee_count,
                            "scale_level": enterprise.scale_level,
                            "invention_patents": enterprise.invention_patents,
                            "rd_ratio": enterprise.rd_ratio,
                        }
                        result = await pipeline.match_realtime(
                            user_type="enterprise", profile=profile, user_id=user.id,
                        )
                        total += result.get("total", 0)
                    else:
                        logger.debug("用户 %s 无企业画像", user.id)

                elif user.user_type == "individual":
                    ind_result = await db.execute(
                        Individual.__table__.select().where(
                            Individual.user_id == user.id
                        )
                    )
                    individual = ind_result.scalar_one_or_none()
                    if individual:
                        profile = {
                            "region_code": individual.current_region_code or "",
                            "education": individual.education,
                            "employment_status": individual.employment_status,
                            "monthly_income": individual.monthly_income,
                            "special_identities": individual.special_identities or [],
                            "housing_type": individual.housing_type,
                            "has_children": individual.has_children,
                        }
                        result = await pipeline.match_realtime(
                            user_type="individual", profile=profile, user_id=user.id,
                        )
                        total += result.get("total", 0)
                    else:
                        logger.debug("用户 %s 无个人画像", user.id)

            except Exception as e:
                errors.append(f"{user.id}: {e}")
                logger.error("用户匹配失败 %s: %s", user.id, e)

    logger.info("全量匹配完成: %d 个用户, 共 %d 条匹配", len(users), total)
    return {"task": "daily_match", "total": len(users), "matched": total, "errors": errors}
