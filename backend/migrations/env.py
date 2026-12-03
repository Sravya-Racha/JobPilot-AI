from logging.config import fileConfig
from sqlalchemy import engine_from_config, pool
from alembic import context
from app.core.config import settings
from app.db.base import Base
from app.models import CandidateProfile, RefreshSession, Resume, ResumeParseResult, User, Job, JobSource, GovernmentRecruitment, JobHistory, DiscoveryRun, CandidateJobMatch, EligibilityEvaluation, MatchScoreBreakdown, AgentWorkflow, AgentWorkflowEvent, AgentApproval, JobApplication, ApplicationDraft, ApplicationEvent, ApplicationApproval, ApplicationReminder, Notification, NotificationPreference, NotificationDelivery

config = context.config
sync_database_url = settings.DATABASE_URL.replace("+asyncpg", "+psycopg")
# Alembic's ConfigParser treats percent signs as interpolation markers.
config.set_main_option("sqlalchemy.url", sync_database_url.replace("%", "%%"))
if config.config_file_name:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def include_name(name, type_, parent_names):
    # LangGraph's PostgresSaver owns and upgrades its internal checkpoint tables.
    # Keep them out of the application's Alembic autogeneration comparison.
    if type_ == "table" and name and name.startswith("checkpoint"):
        return False
    return True


def run_migrations_offline():
    context.configure(url=config.get_main_option("sqlalchemy.url"), target_metadata=target_metadata,
                      literal_binds=True, dialect_opts={"paramstyle": "named"}, include_name=include_name)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(config.get_section(config.config_ini_section),
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
