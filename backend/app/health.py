import logging

from minio import Minio
from minio.error import S3Error
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from urllib3.exceptions import HTTPError

logger = logging.getLogger(__name__)


def dependencies_ready(engine: Engine, storage: Minio, bucket: str) -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.warning("Database readiness check failed")
        return False
    try:
        if storage.bucket_exists(bucket):
            return True
    except (S3Error, HTTPError, OSError):
        pass
    logger.warning("Object storage readiness check failed")
    return False
