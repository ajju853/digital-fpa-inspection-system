import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.database import Base
from app import models  # noqa: F401  (register all tables)
from app.intelligence import models as intelligence_models  # noqa: F401
from app import bulk_import_models  # noqa: F401  (bulk import + QR label tables)
from app import fpa_trigger_models  # noqa: F401  (change-trigger FPA tables)
from app import i18n_models  # noqa: F401  (checkpoint translations + voice remarks)
from app import golden_sample_models  # noqa: F401  (golden sample tables)
from app import gauge_models  # noqa: F401  (gauge calibration tracker tables)
from app import containment_models  # noqa: F401  (quarantine tables)
from app import ncr_models  # noqa: F401  (NCR/8D/CAPA tables)
from app import patrol_models  # noqa: F401  (patrol tables)
from app import changeover_models  # noqa: F401  (changeover tables)
from app import sqm_models  # noqa: F401  (SQM supplier/GRN/lot tables)
from app import mold_models  # noqa: F401  (Module 5 mold life/PM tables)
from app.ai import models as ai_models  # noqa: F401  (AI RAG/SOP/feedback tables)
from app import skill_models  # noqa: F401 (Module 2 skill matrix tables)

config = context.config
if config.config_file_name is not None:
    # disable_existing_loggers=False: run_alembic_upgrade also runs
    # in-process (demo/UAT seed, tests); the fileConfig default would
    # silently disable every app.* logger for the rest of the process.
    fileConfig(config.config_file_name, disable_existing_loggers=False)
# URL precedence: an explicitly passed programmatic URL
# (app.schema_guard.run_alembic_upgrade / demo seed, flagged via
# config.attributes) wins over everything; otherwise DATABASE_URL
# (CLI/deploy) wins over the alembic.ini default. Escape % for
# ConfigParser interpolation.
if config.attributes.get("explicit_database_url"):
    pass
elif os.getenv("DATABASE_URL"):
    config.set_main_option(
        "sqlalchemy.url", os.environ["DATABASE_URL"].replace("%", "%%"))
elif not config.get_main_option("sqlalchemy.url"):
    config.set_main_option("sqlalchemy.url", "sqlite:///./fpa.db")
target_metadata = Base.metadata

# DESC-ordered perf indexes (migration 34b8d2585b61): SQLite reflection
# drops the DESC ordering, so autogenerate/check would perpetually
# propose remove+re-add of these three indexes. They are managed by
# that migration + models.py; exclude them from comparison only.
_DESC_INDEXES = {"ix_insp_created_id", "ix_insp_machine_created",
                 "ix_insp_status_created", "ix_insp_register_search"}


def include_object(object, name, type_, reflected, compare_to):
    if type_ == "index" and name in _DESC_INDEXES:
        return False
    return True


def run_migrations_offline():
    context.configure(url=config.get_main_option("sqlalchemy.url"),
                      target_metadata=target_metadata, literal_binds=True,
                      include_object=include_object)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(config.get_section(config.config_ini_section),
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          include_object=include_object)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
