import subprocess
from io import BytesIO
from uuid import uuid4

import httpx
import pytest

from app.config import Settings
from app.storage import create_storage_client

pytestmark = pytest.mark.integration


@pytest.fixture
def stored_objects():
    settings = Settings()
    storage = create_storage_client(settings)
    assert storage.bucket_exists(settings.minio_bucket), "Startup must initialize the bucket"
    identifier = uuid4().hex
    public_key = f"games/_infra-tests/{identifier}/manifest.json"
    private_key = f"uploads/_infra-tests/{identifier}/private.txt"
    content = b'{"protocol_version":"1","entry":"index.html"}'
    try:
        for key in (public_key, private_key):
            storage.put_object(
                settings.minio_bucket,
                key,
                BytesIO(content),
                len(content),
                content_type="application/json",
            )
        base = f"{str(settings.minio_endpoint).rstrip('/')}/{settings.minio_bucket}"
        yield settings, base, public_key, private_key
    finally:
        storage.remove_object(settings.minio_bucket, public_key)
        storage.remove_object(settings.minio_bucket, private_key)


def test_startup_keeps_objects_and_allows_browser_game_reads(stored_objects):
    settings, base, public_key, _ = stored_objects
    # A second complete bootstrap must preserve objects and the bucket policy.
    subprocess.run(["python", "-m", "app.bootstrap"], check=True)
    with httpx.Client(timeout=10) as client:
        response = client.get(f"{base}/{public_key}", headers={"Origin": settings.web_origin})
        assert response.status_code == 200
        assert response.json() == {"protocol_version": "1", "entry": "index.html"}
        assert response.headers["access-control-allow-origin"] == settings.web_origin

        preflight = client.options(
            f"{base}/{public_key}",
            headers={
                "Origin": settings.web_origin,
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.is_success
        assert preflight.headers["access-control-allow-origin"] == settings.web_origin
        assert "GET" in preflight.headers["access-control-allow-methods"]


def test_other_web_origins_are_not_cors_authorized(stored_objects):
    _, base, public_key, _ = stored_objects
    response = httpx.get(f"{base}/{public_key}", headers={"Origin": "https://untrusted.example"})
    assert "access-control-allow-origin" not in response.headers


def test_anonymous_visitors_cannot_read_uploads_list_bucket_or_write_objects(stored_objects):
    _, base, public_key, private_key = stored_objects
    with httpx.Client(timeout=10) as client:
        assert client.get(f"{base}/{private_key}").status_code == 403
        assert client.get(f"{base}?list-type=2").status_code == 403
        assert client.put(f"{base}/{public_key}", content=b"overwrite").status_code == 403
