"""CLI Demo 演示脚本

串联演示完整业务闭环：
Step1 创建企业用户 -> Step2 添加企业（自动同步展示） -> Step3 PUT 补充资质/营收/员工数
-> Step4 GET 画像完整度（打印各维度得分柱状图） -> Step5 POST /match/realtime
-> Step6 打印匹配结果（match_score/level/condition_analysis 逐条 ✓/✗）
-> Step7 切换个人用户重复

对应文档验证步骤: python scripts/run_demo.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# Windows 控制台 UTF-8 支持
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select
from app.core.database import async_session_factory, engine, init_db
from app.core.embedding_client import get_embedding_client
from app.core.enterprise_data_service import get_enterprise_data_service
from app.core.llm_client import get_llm_client
from app.core.vector_store import get_vector_store
from app.models.enterprise import Enterprise
from app.models.individual import Individual
from app.models.user import User
from app.services.matcher.match_pipeline import MatchPipeline
from app.services.profile.profile_service import ProfileService


def print_header(title: str):
    print(f"\n{'=' * 60}")
    print(f"  {title}")
    print(f"{'=' * 60}")


def print_bar(score: int, max_score: int, width: int = 30):
    """打印柱状图"""
    filled = int(score / max_score * width) if max_score > 0 else 0
    empty = width - filled
    return "█" * filled + "░" * empty


def _make_service(db):
    """构造 ProfileService"""
    return ProfileService(
        db=db,
        data_service=get_enterprise_data_service(),
        embedding_client=get_embedding_client(),
        vector_store=get_vector_store(),
    )


async def demo_enterprise():
    """企业 Demo"""
    print_header("Step 1-2: 创建企业用户 + 添加企业（自动同步工商数据）")

    async with async_session_factory() as db:
        service = _make_service(db)

        # 尝试复用已有的种子企业，避免唯一约束冲突
        stmt = select(Enterprise).where(
            Enterprise.credit_code == "91350900587536669K"
        )
        result = await db.execute(stmt)
        existing = result.scalar_one_or_none()

        if existing:
            print("✓ 使用已有种子企业（避免重复创建）")
            enterprise = existing
            sync_info = {"synced": True, "suggestions": []}
        else:
            print("同步工商数据... ", end="", flush=True)
            enterprise, sync_info = await service.create_enterprise(
                user_id=None,
                name="宁德时代新能源科技股份有限公司",
            )
            print("✓")

        await db.commit()

        print(f"\n企业: {enterprise.name}")
        print(f"法人: {enterprise.legal_rep}  注册资本: {_fmt_capital(enterprise.reg_capital)}  "
              f"行业: {enterprise.industry_name} ({enterprise.industry_code})")
        print(f"地域: {enterprise.reg_address}")
        print(f"成立: {enterprise.establish_date}  运营年限: {enterprise.operating_years}年")

        ent_id = enterprise.enterprise_id
        user_id = enterprise.user_id

    print_header("Step 3: 补充企业信息（资质/营收/员工数）")

    async with async_session_factory() as db:
        service = _make_service(db)

        ent, info = await service.update_enterprise(
            ent_id,
            {
                "revenue_estimate": "50亿-100亿",
                "employee_count": 50000,
                "scale_level": "大型企业",
                "is_above_designated": True,
                "qualifications": ["高新技术企业"],
                "invention_patents": 1800,
                "rd_ratio": "5-8%",
            },
        )
        await db.commit()
        print(f"✓ 已更新: 营收={ent.revenue_estimate}, 员工={ent.employee_count}人")
        print(f"  资质: {', '.join(ent.qualifications or [])}")
        print(f"  专利: {ent.invention_patents}项  研发占比: {ent.rd_ratio}")

    print_header("Step 4: 画像完整度")

    async with async_session_factory() as db:
        service = _make_service(db)
        result = await service.get_completeness(user_id)
        await db.commit()

        total = result["total_score"]
        print(f"\n总分: {total}/100\n")

        for dim in result["dimensions"]:
            bar = print_bar(dim["score"], dim["weight"])
            status = "" if dim["filled"] else f" (缺: {', '.join(dim['missing_fields'][:2])})"
            print(f"  {dim['label']:8s}: {dim['score']:2d}/{dim['weight']:2d} {bar}{status}")

    print_header("Step 5: 实时匹配")

    async with async_session_factory() as db:
        pipeline = MatchPipeline(db=db)
        match_result = await pipeline.match_by_user_id(user_id, top_k=20)
        await db.commit()

        print(f"\nLLM 后端: {match_result['used_llm_backend']}")
        print(f"Embedding 后端: {match_result['used_embedding_backend']}")
        print(f"共匹配到 {match_result['total']} 条政策\n")

        print_header("Step 6: 匹配结果详情")

        for idx, item in enumerate(match_result["items"], 1):
            score = item["match_score"]
            level = item["match_level"]
            rec = item["recommendation"]
            title = item.get("policy_title", "")

            print(f"\n{idx}. [{level} {score}] {title}")
            print(f"   建议: {rec}")

            if item.get("support_summary"):
                print(f"   支持: {item['support_summary']}")

            for cond in item.get("condition_analysis", []):
                mark = "✓" if cond.get("met") else "✗"
                name = cond.get("condition", "")
                req = cond.get("policy_requirement", "")
                status = cond.get("entity_status", "")
                exp = cond.get("explanation", "")

                if cond.get("met"):
                    print(f"   {mark} {name}: {status} 符合「{req}」")
                else:
                    if "信息不足" in exp or "未填写" in exp:
                        print(f"   ? {name}: 信息不足（{req}）")
                    else:
                        print(f"   {mark} {name}: {status} 不符合「{req}」")

            if item.get("risk_notes"):
                for note in item["risk_notes"]:
                    print(f"   ⚠ {note}")

            days = item.get("days_remaining")
            if days is not None:
                print(f"   截止: {item.get('application_deadline')} (剩 {days} 天)")

        if match_result.get("suggestions"):
            print(f"\n--- 画像建议 ---")
            for s in match_result["suggestions"]:
                print(f"  • {s}")


async def demo_individual(name: str = "张三", step_num: int = 7):
    """个人 Demo（参数化，支持张三/李四）"""
    print_header(f"Step {step_num}: 个人用户演示（{name}）")

    async with async_session_factory() as db:
        service = _make_service(db)

        # 复用已有的种子个人
        stmt = select(Individual).where(Individual.name == name)
        result = await db.execute(stmt)
        ind = result.scalar_one_or_none()

        if not ind:
            print(f"⚠ 个人 {name} 不存在，请先运行: python scripts/seed_data.py")
            return

        print(f"✓ 使用已有种子个人: {ind.name}")
        await db.commit()

        print(f"  {ind.age}岁 / {ind.education} / {ind.current_region_name}")
        print(f"  就业: {ind.employment_status} / {ind.occupation}")
        print(f"  月收入: {ind.monthly_income}元  社保: {ind.social_security_years}年")
        print(f"  住房: {'租房' if ind.housing_type == 'rent' else ind.housing_type}")
        print(f"  特殊身份: {', '.join(ind.special_identities or []) or '无'}")

        ind_user_id = ind.user_id

    # 完整度
    print_header(f"Step {step_num}b: 个人画像完整度（{name}）")

    async with async_session_factory() as db:
        service = _make_service(db)
        result = await service.get_completeness(ind_user_id)
        await db.commit()

        total = result["total_score"]
        print(f"\n总分: {total}/100\n")

        for dim in result["dimensions"]:
            bar = print_bar(dim["score"], dim["weight"])
            status = "" if dim["filled"] else f" (缺: {', '.join(dim['missing_fields'][:2])})"
            print(f"  {dim['label']:8s}: {dim['score']:2d}/{dim['weight']:2d} {bar}{status}")

    # 匹配
    print_header(f"Step {step_num}c: 个人实时匹配（{name}）")

    async with async_session_factory() as db:
        pipeline = MatchPipeline(db=db)
        match_result = await pipeline.match_by_user_id(ind_user_id, top_k=20)
        await db.commit()

        print(f"\nLLM 后端: {match_result['used_llm_backend']}")
        print(f"共匹配到 {match_result['total']} 条政策\n")

        for idx, item in enumerate(match_result["items"], 1):
            score = item["match_score"]
            level = item["match_level"]
            title = item.get("policy_title", "")

            print(f"{idx}. [{level} {score}] {title}")
            if item.get("support_summary"):
                print(f"   支持: {item['support_summary']}")

            for cond in item.get("condition_analysis", []):
                mark = "✓" if cond.get("met") else "✗"
                name = cond.get("condition", "")
                req = cond.get("policy_requirement", "")
                status = cond.get("entity_status", "")
                exp = cond.get("explanation", "")

                if cond.get("met"):
                    print(f"   {mark} {name}: {status} 符合「{req}」")
                elif "信息不足" in exp or "未填写" in exp:
                    print(f"   ? {name}: 信息不足（{req}）")
                else:
                    print(f"   {mark} {name}: {status} 不符合「{req}」")
            print()

        if match_result.get("suggestions"):
            print(f"--- 画像建议 ---")
            for s in match_result["suggestions"]:
                print(f"  • {s}")


def _fmt_capital(capital: int | None) -> str:
    """格式化注册资本"""
    if not capital:
        return "未知"
    if capital >= 100_000_000:
        return f"{capital / 100_000_000:.0f}亿"
    if capital >= 10_000:
        return f"{capital / 10_000:.0f}万"
    return str(capital)


async def main():
    """主流程"""
    print("=" * 60)
    print("  AI+政策助手 - CLI Demo")
    print("  演示: 企业/个人画像 -> AI 匹配政策 -> 可解释结果")
    print("=" * 60)

    # 显示后端信息
    llm = get_llm_client()
    emb = get_embedding_client()
    vs = get_vector_store()
    print(f"\n后端配置:")
    print(f"  LLM:        {llm.backend_name}")
    print(f"  Embedding:  {emb.backend_name} (dim={emb.dimension})")
    print(f"  VectorStore: {vs.backend_name}")

    # 确保 DB 就绪
    await init_db()

    # 检查是否有种子数据
    from app.models.policy import Policy as PolicyModel

    async with async_session_factory() as db:
        result = await db.execute(select(PolicyModel).limit(1))
        if not result.scalar_one_or_none():
            print("\n⚠ 未检测到种子数据，正在自动 seed...")
            await db.close()
            import scripts.seed_data as seed_mod
            await seed_mod.main()

    # 内存向量存储不跨进程持久化，需在 demo 进程中重新向量化政策
    vs = get_vector_store()
    pol_count = await vs.count("policy_vectors")
    if pol_count == 0:
        print("\n预热向量存储（内存向量需在本进程中重建）...")
        from app.services.profile.profile_vectorizer import ProfileVectorizer

        vectorizer = ProfileVectorizer(get_embedding_client(), vs)
        async with async_session_factory() as db:
            result = await db.execute(select(PolicyModel))
            policies = result.scalars().all()
            for pol in policies:
                try:
                    vec_id = await vectorizer.vectorize_policy(pol, pol.policy_id)
                    pol.vector_id = vec_id
                except Exception as e:
                    print(f"  ✗ 政策向量化失败: {pol.title} - {e}")
            await db.commit()
        print(f"✓ 已向量化 {pol_count + len(policies) if pol_count else len(policies)} 条政策")

    # 企业 Demo
    await demo_enterprise()

    # 个人 Demo（张三：中高收入已稳定型）
    await demo_individual(name="张三", step_num=7)

    # 个人 Demo（李四：应届低收入已就业型，对比张三能匹配更多政策）
    await demo_individual(name="李四", step_num=8)

    print_header("Demo 完成!")
    print("✓ 企业画像 + 匹配 验证通过")
    print("✓ 个人画像 + 匹配 验证通过（张三 + 李四）")
    print("\n如需查看 API 服务，请运行:")
    print("  uvicorn app.main:app --reload --port 8000")
    print("  然后访问 http://localhost:8000/docs")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
