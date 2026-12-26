import os
import tempfile
from pathlib import Path

# Must be set before the app is imported, so tests never touch a real database.
# TEST_DATABASE_URL lets the same tests run against Postgres.
_dir = tempfile.mkdtemp(prefix="twiggy-test-")
os.environ["DATABASE_URL"] = (
    os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{Path(_dir, 'test.db').as_posix()}"
)
os.environ["COOKIE_SECURE"] = "false"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import create_app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture(scope="session")
def client():
    seed()
    with TestClient(create_app()) as test_client:
        yield test_client


class ToolFailed(Exception):
    pass


class McpUser:
    """Calls MCP tools over HTTP, the way the contest's tests will."""

    def __init__(self, client: TestClient, token: str):
        self.client = client
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}

    def rpc(self, method: str, params: dict | None = None) -> dict:
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
        response = self.client.post("/mcp", json=body, headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()["result"]

    def call(self, tool: str, **arguments) -> dict:
        result = self.rpc("tools/call", {"name": tool, "arguments": arguments})
        if result.get("isError"):
            raise ToolFailed(result["content"][0]["text"])
        return result["structuredContent"]


@pytest.fixture
def new_user(client):
    """new_user(diet="veg", allergens=["peanut"], city="Pune") -> a fresh MCP user."""

    def make(**profile) -> McpUser:
        profile = {"diet": "nonveg", "allergens": [], "city": "Bengaluru"} | profile
        response = client.post("/api/eval/token", json=profile)
        assert response.status_code == 200, response.text
        return McpUser(client, response.json()["token"])

    return make
