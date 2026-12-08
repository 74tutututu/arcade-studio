import json
from urllib.parse import urlsplit

import urllib3
from minio import Minio

from app.config import Settings


def create_storage_client(settings: Settings) -> Minio:
    endpoint = urlsplit(str(settings.minio_endpoint))
    return Minio(
        endpoint.netloc,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key.get_secret_value(),
        secure=endpoint.scheme == "https",
        region="us-east-1",
        http_client=urllib3.PoolManager(timeout=urllib3.Timeout(connect=2, read=3), retries=False),
    )


def public_url(settings: Settings, storage_key: str | None) -> str:
    """Public browser-facing URL for an object in the games bucket."""
    base = str(settings.minio_public_endpoint).rstrip("/")
    if storage_key is None:
        storage_key = ""
    return f"{base}/{settings.minio_bucket}/{storage_key.lstrip('/')}"


def initialize_bucket(client: Minio, bucket: str) -> None:
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
    # Game bundles are fetched directly by Play. Uploads and bucket listing stay private.
    client.set_bucket_policy(
        bucket,
        json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": {"AWS": ["*"]},
                        "Action": ["s3:GetObject"],
                        "Resource": [f"arn:aws:s3:::{bucket}/games/*"],
                    }
                ],
            }
        ),
    )
