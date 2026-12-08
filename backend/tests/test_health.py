import pytest
from fastapi.testclient import TestClient
from pydantic import AnyHttpUrl

from app.config import Settings
from app.main import app, create_app

pytestmark = pytest.mark.integration


def test_health_endpoint_reports_ready():
    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    "unavailable_dependency",
    [
        {"database_url": "postgresql+psycopg://unused:unused@127.0.0.1:1/unused"},
        {"minio_endpoint": AnyHttpUrl("http://127.0.0.1:1")},
    ],
)
def test_health_does_not_report_ready_when_dependency_is_unavailable(unavailable_dependency):
    settings = Settings().model_copy(update=unavailable_dependency)
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/health")

    assert response.status_code == 503
    assert response.json() == {"detail": "Service dependencies unavailable"}
