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


def test_shared_chat(monkeypatch):
    import os
    import main
    from io import BytesIO
    import json

    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test")
    requests = []

    def mock_api(request, timeout):
        requests.append(json.loads(request.data)["messages"])
        return BytesIO(b'{"choices":[{"message":{"content":"Hello"},"finish_reason":"stop"}]}')

    monkeypatch.setattr(main, "urlopen", mock_api)
    a, b = TestClient(app), TestClient(app)
    path = "/api/chat"
    assert a.post(path, json={"message": " "}).status_code == 422
    result = a.post(path, json={"message": "Hi"})
    assert result.status_code == 200, result.text
    cid = result.json()["conversation_id"]
    try:
        assert cid in [item["conversation_id"] for item in b.get(path).json()]
        assert b.get(f"{path}/{cid}").json() == [result.json()]
        follow = {"conversation_id": cid, "message": "Again"}
        assert b.post(path, json=follow).status_code == 200
        assert requests[-1] == [{"role": "user", "content": "Hi"},
                                {"role": "assistant", "content": "Hello"},
                                {"role": "user", "content": "Again"}]
        assert a.get(f"{path}/{cid}?after=1").json()[0]["question"] == "Again"
        monkeypatch.delenv("DEEPSEEK_API_KEY")
        assert a.post(path, json=follow).status_code == 503
        assert len(b.get(f"{path}/{cid}").json()) == 2
        def clear_during_reply(messages):
            assert b.delete(f"{path}/{cid}").json() == {"deleted": 2}
            return "late reply"

        monkeypatch.setattr(main, "deepseek", clear_during_reply)
        assert a.post(path, json=follow).status_code == 409
        assert a.get(f"{path}/{cid}").json() == []
        assert cid not in [item["conversation_id"] for item in a.get(path).json()]
        assert b.delete(f"{path}/{cid}").json() == {"deleted": 0}
    finally:
        with main.psycopg.connect(url) as conn:
            conn.execute("DELETE FROM chat_turns WHERE conversation_id = %s", (cid,))


def test_avatar_validation():
    assert client.put("/api/avatars/other", json={"image": None}).status_code == 422
    for image in ["not-base64", "aGVsbG8=", "a" * 120001]:
        assert client.put("/api/avatars/user", json={"image": image}).status_code == 422


def test_bookmark_validation_and_storage_error(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    browser = TestClient(app)
    assert browser.get("/api/bookmarks").status_code == 503
    for name, url in [("   ", "https://example.org"), ("test", "javascript:alert(1)")]:
        assert browser.post("/api/bookmarks", json={"name": name, "url": url}).status_code == 422
    data = {"name": "Example", "url": "https://example.org"}
    assert browser.post("/api/bookmarks", json=data).status_code == 503
    assert "bookmarks_id" not in browser.cookies


def test_bookmarks_ignore_browser_cookie(monkeypatch):
    import main
    from unittest.mock import Mock

    item = {"name": "Example", "url": "https://example.org/"}
    storage = Mock(side_effect=[item, [item]])
    monkeypatch.setattr(main, "query", storage)
    first, other = TestClient(app), TestClient(app)
    first.cookies.set("bookmarks_id", "12345678-1234-1234-1234-123456789012")
    saved = first.post("/api/bookmarks", json=item)
    assert saved.json() == item
    assert "set-cookie" not in saved.headers
    assert other.get("/api/bookmarks").json() == [item]
    assert storage.call_args_list[0].args[1] == (item["name"], item["url"])
    assert storage.call_args_list[1].args[1] == ()


def test_bookmark_persistence(monkeypatch):
    import os
    import psycopg
    from uuid import uuid4

    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    monkeypatch.setenv("DATABASE_URL", url)
    first, other = TestClient(app), TestClient(app)
    site = f"https://{uuid4().hex}.example.org/"
    data = {"name": "Original", "url": site}
    assert first.post("/api/bookmarks", json=data).json() == data
    try:
        assert data in other.get("/api/bookmarks").json()
        data["name"] = "Updated"
        assert other.post("/api/bookmarks", json=data).json() == data
        for browser in (first, other):
            rows = browser.get("/api/bookmarks").json()
            assert [row for row in rows if row["url"] == site] == [data]
    finally:
        with psycopg.connect(url) as conn:
            conn.execute("DELETE FROM shared_bookmarks WHERE url = %s", (site,))
