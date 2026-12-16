import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_hello():
    response = client.get("/hello")
    assert response.status_code == 200
    assert response.json() == {"message": "Hello World"}


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "I amOK"}


@pytest.mark.parametrize(
    "a, b, expected",
    [
        (10, 20, 30),          # 正数
        (1, 2, 3),             # 正数
        (-10, 20, 10),         # 负数 + 正数
        (-10, -20, -30),       # 负数 + 负数
        (0, 0, 0),             # 零
        (0, 5, 5),             # 零 + 正数
        (5, -5, 0),            # 正数 + 负数，抵消
    ],
)
def test_add_valid(a, b, expected):
    response = client.get("/add", params={"a": a, "b": b})
    assert response.status_code == 200
    assert response.json() == {"result": expected}


@pytest.mark.parametrize(
    "a, b",
    [
        ("abc", "20"),   # a 非法
        ("10", "xyz"),   # b 非法
        ("10", ""),      # b 为空
        ("", "20"),      # a 为空
    ],
)
def test_add_invalid_params(a, b):
    response = client.get("/add", params={"a": a, "b": b})
    assert response.status_code == 422


def test_add_missing_params():
    response = client.get("/add")
    assert response.status_code == 422


def test_history_without_cookie():
    assert TestClient(app).get("/calculations/last").json() is None


def test_history_database(monkeypatch):
    import os
    import psycopg
    from uuid import UUID

    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    monkeypatch.setenv("DATABASE_URL", url)
    first, other = TestClient(app), TestClient(app)
    try:
        for browser, a, b in [(first, 10, 20), (other, 1, 2), (first, 7, -7)]:
            response = browser.post("/add", json={"a": a, "b": b})
            assert response.status_code == 200
            assert response.json()["result"] == a + b
        for invalid in ["x", 1.1, True, 2**53 - 1]:
            assert first.post("/add", json={"a": invalid, "b": 1}).status_code == 422
        reopened = TestClient(app, cookies=first.cookies)
        response = reopened.get("/calculations/last")
        assert "no-store" in response.headers["cache-control"]
        assert response.json() == {"a": 7, "b": -7, "result": 0, "formula": "7 + (-7)"}
        assert other.get("/calculations/last").json()["result"] == 3
    finally:
        with psycopg.connect(url) as conn:
            for browser in (first, other):
                if key := browser.cookies.get("calculator_id"):
                    conn.execute("DELETE FROM last_calculation WHERE browser_id = %s", (UUID(key),))
