import logging
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.config import Settings
from app.storage import create_storage_client, initialize_bucket

logger = logging.getLogger(__name__)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = Settings()
    command.upgrade(Config(str(Path(__file__).resolve().parents[1] / "alembic.ini")), "head")
    logger.info("Database migrations complete")
    initialize_bucket(create_storage_client(settings), settings.minio_bucket)
    logger.info("Object storage bucket ready")
    from app.seed import run as seed_run

    seed_run(settings)
    logger.info("Seed complete")


if __name__ == "__main__":
    main()
