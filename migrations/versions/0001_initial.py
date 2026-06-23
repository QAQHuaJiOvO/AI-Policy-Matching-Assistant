"""initial schema (6 tables)

Revision ID: 0001
Revises:
Create Date: 2026-06-18

对应 app/models/*.py 的 Base.metadata。
PG / SQLite 双兼容（render_as_batch=True 时 SQLite 自动 batch）。
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _json_type():
    """跨方言 JSON 类型"""
    from sqlalchemy import JSON
    try:
        from sqlalchemy.dialects.postgresql import JSONB
        return JSONB().with_variant(JSON(), "sqlite")
    except ImportError:
        return JSON()


def _string_array():
    """跨方言 VARCHAR[] / JSON 类型"""
    from sqlalchemy import JSON
    try:
        from sqlalchemy.dialects.postgresql import ARRAY
        return ARRAY(sa.String).with_variant(JSON(), "sqlite")
    except ImportError:
        return JSON()


def upgrade() -> None:
    # users
    op.create_table(
        "users",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(100), nullable=True),
        sa.Column("phone", sa.String(20), nullable=True),
        sa.Column("region_code", sa.String(10), nullable=True),
        sa.Column("user_type", sa.String(20), nullable=False),
        sa.Column("profile_completeness", sa.Integer, nullable=False, server_default="0"),
        sa.Column("profile_remind_at", sa.DateTime, nullable=True),
        sa.Column("last_login_at", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )

    # enterprises
    op.create_table(
        "enterprises",
        sa.Column("enterprise_id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("credit_code", sa.String(50), unique=True, nullable=True),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("legal_rep", sa.String(100), nullable=True),
        sa.Column("reg_capital", sa.BigInteger, nullable=True),
        sa.Column("establish_date", sa.Date, nullable=True),
        sa.Column("operating_years", sa.Integer, nullable=True),
        sa.Column("reg_address", sa.Text, nullable=True),
        sa.Column("industry_code", sa.String(20), nullable=True),
        sa.Column("industry_name", sa.String(200), nullable=True),
        sa.Column("industry_tags", _string_array(), nullable=True),
        sa.Column("enterprise_status", sa.String(30), nullable=True),
        sa.Column("revenue_estimate", sa.String(50), nullable=True),
        sa.Column("employee_count", sa.Integer, nullable=True),
        sa.Column("scale_level", sa.String(20), nullable=True),
        sa.Column("is_above_designated", sa.Boolean, nullable=True),
        sa.Column("qualifications", _string_array(), nullable=True),
        sa.Column("invention_patents", sa.Integer, nullable=True),
        sa.Column("rd_ratio", sa.String(20), nullable=True),
        sa.Column("business_scope_detail", sa.Text, nullable=True),
        sa.Column("vector_id", sa.String(64), nullable=True),
        sa.Column("summary_text", sa.Text, nullable=True),
        sa.Column("last_synced_at", sa.DateTime, nullable=True),
        sa.Column("data_source", sa.String(20), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_enterprises_user_id", "enterprises", ["user_id"])
    op.create_index("ix_enterprises_industry_code", "enterprises", ["industry_code"])

    # individuals
    op.create_table(
        "individuals",
        sa.Column("individual_id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=True),
        sa.Column("id_card_hash", sa.String(100), nullable=True),
        sa.Column("gender", sa.String(10), nullable=True),
        sa.Column("birth_date", sa.Date, nullable=True),
        sa.Column("age", sa.Integer, nullable=True),
        sa.Column("hukou_region_code", sa.String(10), nullable=True),
        sa.Column("hukou_region_name", sa.String(100), nullable=True),
        sa.Column("hukou_type", sa.String(20), nullable=True),
        sa.Column("current_region_code", sa.String(10), nullable=True),
        sa.Column("current_region_name", sa.String(100), nullable=True),
        sa.Column("education", sa.String(20), nullable=True),
        sa.Column("graduation_school", sa.String(200), nullable=True),
        sa.Column("graduation_year", sa.Integer, nullable=True),
        sa.Column("major", sa.String(100), nullable=True),
        sa.Column("professional_titles", _string_array(), nullable=True),
        sa.Column("skill_certificates", _string_array(), nullable=True),
        sa.Column("employment_status", sa.String(30), nullable=True),
        sa.Column("employer_name", sa.String(300), nullable=True),
        sa.Column("employer_type", sa.String(30), nullable=True),
        sa.Column("occupation", sa.String(100), nullable=True),
        sa.Column("monthly_income", sa.Integer, nullable=True),
        sa.Column("annual_income", sa.Integer, nullable=True),
        sa.Column("social_security_years", sa.Integer, nullable=True),
        sa.Column("marital_status", sa.String(20), nullable=True),
        sa.Column("dependents_count", sa.Integer, nullable=True),
        sa.Column("has_children", sa.Boolean, nullable=True),
        sa.Column("children_count", sa.Integer, nullable=True),
        sa.Column("housing_type", sa.String(20), nullable=True),
        sa.Column("has_house_in_city", sa.Boolean, nullable=True),
        sa.Column("special_identities", _string_array(), nullable=True),
        sa.Column("other_info", sa.Text, nullable=True),
        sa.Column("vector_id", sa.String(64), nullable=True),
        sa.Column("summary_text", sa.Text, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_individuals_user_id", "individuals", ["user_id"])
    op.create_index("ix_individuals_current_region_code", "individuals", ["current_region_code"])
    op.create_index("ix_individuals_education", "individuals", ["education"])
    op.create_index("ix_individuals_employment_status", "individuals", ["employment_status"])

    # policies
    op.create_table(
        "policies",
        sa.Column("policy_id", sa.String(64), primary_key=True),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("doc_number", sa.String(100), nullable=True),
        sa.Column("department", sa.String(200), nullable=True),
        sa.Column("publish_date", sa.Date, nullable=True),
        sa.Column("effective_date", sa.Date, nullable=True),
        sa.Column("expiry_date", sa.Date, nullable=True),
        sa.Column("level", sa.String(20), nullable=True),
        sa.Column("region_code", sa.String(10), nullable=True),
        sa.Column("region_name", sa.String(100), nullable=True),
        sa.Column("source_url", sa.String(500), nullable=True),
        sa.Column("content_text", sa.Text, nullable=True),
        sa.Column("parse_result", _json_type(), nullable=True),
        sa.Column("parse_status", sa.String(20), nullable=False, server_default="parsed"),
        sa.Column("parse_confidence", sa.Numeric(3, 2), nullable=True),
        sa.Column("parsed_at", sa.DateTime, nullable=True),
        sa.Column("parse_model", sa.String(50), nullable=True),
        sa.Column("target_audience", sa.String(20), nullable=True),
        sa.Column("policy_types", _string_array(), nullable=True),
        sa.Column("tags", _string_array(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_policies_region_code", "policies", ["region_code"])
    op.create_index("ix_policies_target_audience", "policies", ["target_audience"])

    # match_results
    op.create_table(
        "match_results",
        sa.Column("match_id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("user_type", sa.String(20), nullable=True),
        sa.Column("entity_id", sa.String(64), nullable=True),
        sa.Column("policy_id", sa.String(64), sa.ForeignKey("policies.policy_id"), nullable=False),
        sa.Column("match_score", sa.Integer, nullable=True),
        sa.Column("match_level", sa.String(20), nullable=True),
        sa.Column("recommendation", sa.String(20), nullable=True),
        sa.Column("condition_analysis", _json_type(), nullable=True),
        sa.Column("support_summary", sa.Text, nullable=True),
        sa.Column("risk_notes", _string_array(), nullable=True),
        sa.Column("application_deadline", sa.Date, nullable=True),
        sa.Column("days_remaining", sa.Integer, nullable=True),
        sa.Column("notified", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("notified_at", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_match_results_user_id", "match_results", ["user_id"])
    op.create_index("ix_match_results_entity_id", "match_results", ["entity_id"])

    # notifications
    op.create_table(
        "notifications",
        sa.Column("notification_id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("type", sa.String(30), nullable=True),
        sa.Column("title", sa.String(300), nullable=True),
        sa.Column("content", sa.Text, nullable=True),
        sa.Column("related_policy_id", sa.String(64), nullable=True),
        sa.Column("related_match_id", sa.String(64), nullable=True),
        sa.Column("priority", sa.String(10), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("channel", sa.String(20), nullable=True),
        sa.Column("sent_at", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])


def downgrade() -> None:
    op.drop_table("notifications")
    op.drop_table("match_results")
    op.drop_table("policies")
    op.drop_table("individuals")
    op.drop_table("enterprises")
    op.drop_table("users")
