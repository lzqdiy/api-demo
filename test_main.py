import pytest
from fastapi.testclient import TestClient
from datetime import datetime, timedelta
from main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def authorized(monkeypatch):
    import auth
    monkeypatch.setitem(app.dependency_overrides, auth.current_user,
                        lambda: {"username": "tester", "role": "admin"})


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
        display = {"formula": "√(9)+0.2×3", "result": "3.6"}
        assert first.post("/calculations", json=display).json() == display
        assert reopened.get("/calculations/last").json() == display
        assert other.get("/calculations/last").json()["result"] == 3
        assert first.post("/calculations", json=dict(display, result="Infinity")).status_code == 422
    finally:
        with psycopg.connect(url) as conn:
            for browser in (first, other):
                if key := browser.cookies.get("calculator_id"):
                    conn.execute("DELETE FROM calculator_display WHERE browser_id = %s", (UUID(key),))
                    conn.execute("DELETE FROM last_calculation WHERE browser_id = %s", (UUID(key),))


@pytest.fixture
def chat_account(monkeypatch):
    import auth
    import os
    from uuid import uuid4

    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    monkeypatch.setenv("DATABASE_URL", url)
    name = uuid4().hex
    with auth.database() as db:
        db.execute("INSERT INTO app_users VALUES (%s,%s,%s,'admin')", (name, bytes(16), bytes(64)))
    monkeypatch.setitem(app.dependency_overrides, auth.current_user,
                        lambda: {"username": name, "role": "admin"})
    try:
        yield
    finally:
        with auth.database() as db:
            db.execute("DELETE FROM app_users WHERE username=%s", (name,))


def test_shared_chat(monkeypatch, chat_account):
    import main
    from io import BytesIO
    import json

    url = main.os.environ["TEST_DATABASE_URL"]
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
        def clear_during_reply(messages, username):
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


@pytest.mark.parametrize("image", ["", "invalid", "aGVsbG8=", "a" * 2800001])
def test_invalid_chat_image(image):
    assert client.post("/api/chat", json={"image": image}).status_code == 422


def test_shared_chat_image(monkeypatch, chat_account):
    import main
    import base64
    import json
    from io import BytesIO

    calls = []
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-v4-flash")

    def mock_vision(request, timeout):
        calls.append(json.loads(request.data))
        return BytesIO(b'{"choices":[{"message":{"content":"OK"},"finish_reason":"stop"}]}')

    monkeypatch.setattr(main, "urlopen", mock_vision)
    a, b = TestClient(app), TestClient(app)
    raw = b"\xff\xd8\xff\xe0test\xff\xd9"
    image = base64.b64encode(raw).decode()
    turn = a.post("/api/chat", json={"image": image}).json()
    cid = turn["conversation_id"]
    path = f"/api/chat/{cid}"
    try:
        assert turn["reply"] == "OK" and turn["has_image"]
        assert calls[0]["model"] == "deepseek-flash"
        assert calls[0]["messages"][0]["content"][0]["text"] == turn["question"]
        part = {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image}}
        assert calls[0]["messages"][0]["content"][1] == part
        assert b.get(path).json() == [turn]
        assert b.get(path + "/1/image").content == raw
        data = {"conversation_id": cid, "image": image, "message": "hello"}
        assert b.post("/api/chat", json=data).json()["has_image"]
        assert calls[1]["messages"][-1]["content"] == [{"type": "text", "text": "hello"}, part]
        assert calls[1]["messages"][0]["content"] == turn["question"]
        assert b.post("/api/chat", json={"conversation_id": cid, "message": "next"}).status_code == 200
        assert calls[-1]["model"] == "deepseek-v4-flash"
        assert image not in json.dumps(calls[-1])
        assert a.get(path + "/2/image").content == raw
    finally:
        a.delete(path)
    assert b.get(path + "/1/image").status_code == 404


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
    base = "/api/bookmarks"
    saved = first.post(base, json=data).json()
    item = f"{base}/{saved['id']}"
    second = f"https://{uuid4().hex}.example.org/"
    changed = f"https://{uuid4().hex}.example.org/"
    try:
        assert saved in other.get(base).json()
        data["name"] = "Updated"
        assert other.post(base, json=data).json() == dict(data, id=saved["id"])
        neighbor = other.post(base, json={"name": "Second", "url": second}).json()
        assert first.put(item, json=neighbor).status_code == 409
        assert first.put(item, json={"name": " ", "url": changed}).status_code == 422
        edited = {"name": "Edited", "url": changed}
        updated = first.put(item, json=edited).json()
        assert updated == dict(edited, id=saved["id"])
        assert other.get(base).json()[:2] == [neighbor, updated]
        assert other.post(f"{item}/swap/{neighbor['id']}").status_code == 200
        assert first.get(base).json()[:2] == [updated, neighbor]
        assert other.delete(item).status_code == 200
        assert updated not in first.get(base).json()
        assert first.delete(item).status_code == 404
    finally:
        with psycopg.connect(url) as conn:
            conn.execute("DELETE FROM shared_bookmarks WHERE url IN (%s, %s, %s)", (site, second, changed))


@pytest.mark.parametrize("role,minute,day,month", [("user", 5, 50, 1000), ("admin", 20, 200, 5000)])
def test_ai_quota_windows(role, minute, day, month, monkeypatch):
    import main
    monkeypatch.setattr(main, "AI_LIMITS", main.load_ai_limits({}))
    now = datetime(2026, 12, 30, 23, 59, 55)
    def check(daily, monthly, recent, delay):
        row = dict(usage_date=now.date(), daily=daily, monthly=monthly, recent=recent)
        with pytest.raises(main.HTTPException) as exc:
            main.next_usage(row, now, role)
        assert exc.value.status_code == 429
        assert exc.value.headers["Retry-After"] == str(delay)
        return row
    check(day, month, [], 86405)
    check(day, month - 1, [], 5)
    row = check(minute, minute, [now - timedelta(seconds=50)] * minute, 10)
    # A new day does not erase the rolling minute.
    with pytest.raises(main.HTTPException):
        main.next_usage(row, now + timedelta(seconds=5), role)
    assert main.next_usage(row, now + timedelta(seconds=10), role)[1:3] == (1, minute + 1)
    assert main.next_usage(row, datetime(2027, 1, 1), role)[1:3] == (1, 1)


def test_chat_quota_response(monkeypatch, chat_account):
    import main
    from base64 import b64encode

    calls = []
    def mock_api(request, timeout):
        calls.append(request)
        raise OSError("upstream unavailable")
    monkeypatch.setattr(main, "urlopen", mock_api)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test")
    monkeypatch.setenv("AI_ADMIN_MINUTE_LIMIT", "1")
    monkeypatch.setattr(main, "AI_LIMITS", main.load_ai_limits(main.os.environ))
    assert client.post("/api/chat", json={"message": " "}).status_code == 422
    assert client.post("/api/chat", json={"message": "hello"}).status_code == 502
    image = b64encode(bytes.fromhex("ffd8ffe0ffd9")).decode()
    result = TestClient(app).post("/api/chat", json={"image": image})
    assert result.status_code == 429
    assert 1 <= int(result.headers["retry-after"]) <= 60
    assert "60 秒" in result.json()["detail"]
    assert len(calls) == 1
    assert client.get("/api/chat").status_code == 200


def test_ai_limit_settings():
    from main import load_ai_limits
    assert load_ai_limits({}) == {"user": (5, 50, 1000), "admin": (20, 200, 5000)}
    assert load_ai_limits({"AI_ADMIN_DAILY_LIMIT": " 80 "}) == {
        "user": (5, 50, 1000), "admin": (20, 80, 5000)
    }
    assert load_ai_limits({
        "AI_USER_MINUTE_LIMIT": "2", "AI_USER_DAILY_LIMIT": "10", "AI_USER_MONTHLY_LIMIT": "90",
        "AI_ADMIN_MINUTE_LIMIT": "8", "AI_ADMIN_DAILY_LIMIT": "40", "AI_ADMIN_MONTHLY_LIMIT": "300",
    }) == {"user": (2, 10, 90), "admin": (8, 40, 300)}


@pytest.mark.parametrize("value", ["", "0", "-1", "1.5", "abc", "2147483648"])
def test_invalid_ai_limit(value):
    from main import load_ai_limits
    with pytest.raises(RuntimeError, match="AI_USER_MONTHLY_LIMIT"):
        load_ai_limits({"AI_USER_MONTHLY_LIMIT": value})
