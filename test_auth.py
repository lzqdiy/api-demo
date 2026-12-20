import os
import secrets
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

import auth
from main import app

WRITE = {"X-App-Request": "1"}
CID = "4c4d9661-470a-4474-b77a-e6b3098a4798"


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/chat"), ("POST", "/api/chat"),
    ("GET", f"/api/chat/{CID}"), ("DELETE", f"/api/chat/{CID}"),
    ("GET", f"/api/chat/{CID}/1/image"),
    ("GET", "/api/avatars/user"), ("PUT", "/api/avatars/user"),
    ("GET", "/api/bookmarks"), ("POST", "/api/bookmarks"),
    ("PUT", "/api/bookmarks/1"), ("DELETE", "/api/bookmarks/1"),
    ("POST", "/api/bookmarks/1/swap/2"), ("GET", "/calculations/last"),
    ("POST", "/calculations"), ("POST", "/add"), ("GET", "/api/auth/me")
])
def test_anonymous(method, path):
    assert TestClient(app).request(method, path, headers=WRITE).status_code == 401


def test_write_header():
    client = TestClient(app)
    assert client.post("/api/auth/login", json={}).status_code == 403
    assert client.post("/api/auth/logout").status_code == 403


def test_permissions(monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(auth, "database", lambda: db)
    member = {"username": "member", "role": "user"}
    db.__enter__.return_value.execute.return_value.fetchone.return_value = member
    client = TestClient(app, cookies={"session": "test"})
    assert client.get("/api/auth/me").json() == member
    assert client.post("/api/chat", json={}).status_code == 403
    assert client.delete(f"/api/chat/{CID}", headers=WRITE).status_code == 403
    assert client.put("/api/avatars/user", headers=WRITE, json={"image": None}).status_code == 403
    assert client.get("/calculations/last").status_code == 200


def test_login_cookie(monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(auth, "database", lambda: db)
    execute = db.__enter__.return_value.execute
    password = secrets.token_hex(12)
    row = dict(username="tester", role="user", salt=bytes(16),
               password_hash=auth.derive(password, bytes(16)))
    execute.return_value.fetchone.side_effect = [
        {"attempts": 1}, row, {"attempts": 2}, row, {"username": "tester"},
        {"attempts": 11}, row,
    ]
    client = TestClient(app, base_url="https://testserver", headers=WRITE)
    def login(value):
        return client.post("/api/auth/login", json=dict(username="tester", password=value))
    assert login("incorrect").status_code == 401
    response = login(password)
    assert response.json() == {"username": "tester", "role": "user"}
    cookie = response.headers["set-cookie"].lower()
    assert all(part in cookie for part in ("httponly", "secure", "samesite=lax", "max-age=604800"))
    token = client.cookies["session"]
    assert execute.call_args.args[1][0] == auth.digest(token)
    assert login(password).status_code == 429
    assert client.post("/api/auth/logout").status_code == 200
    assert execute.call_args.args[1] == (auth.digest(token),)
    assert "session" not in client.cookies


def test_session_database(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    monkeypatch.setenv("DATABASE_URL", url)
    name, password = secrets.token_hex(12), secrets.token_hex(16)
    salt = secrets.token_bytes(16)
    with auth.database() as db:
        db.execute("INSERT INTO app_users VALUES (%s,%s,%s,'user')",
                   (name, salt, auth.derive(password, salt)))
    try:
        client = TestClient(app, headers=WRITE, base_url="https://testserver")
        for operation in ("logout", "expire"):
            response = client.post("/api/auth/login", json=dict(username=name, password=password))
            assert response.status_code == 200
            assert client.get("/api/auth/me").json()["username"] == name
            token = client.cookies["session"]
            if operation == "logout":
                assert client.post("/api/auth/logout").status_code == 200
            else:
                with auth.database() as db:
                    db.execute("UPDATE app_sessions SET expires_at=now() WHERE username=%s", (name,))
            replay = TestClient(app, cookies={"session": token})
            assert replay.get("/api/auth/me").status_code == 401
    finally:
        with auth.database() as db:
            db.execute("DELETE FROM app_users WHERE username=%s", (name,))


@pytest.mark.parametrize("method,suffix", [
    ("GET", "/limits"), ("POST", "/limits"),
    ("GET", ""), ("POST", ""), ("POST", "/role"), ("POST", "/password"), ("POST", "/remove")
])
def test_management_permissions(monkeypatch, method, suffix):
    path = "/api/auth/users" + suffix
    client = TestClient(app, headers=WRITE)
    assert client.request(method, path).status_code == 401
    monkeypatch.setitem(app.dependency_overrides, auth.current_user,
                        lambda: {"username": "member", "role": "user"})
    assert client.request(method, path).status_code == 403


def test_user_management_database(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    monkeypatch.setenv("DATABASE_URL", url)
    root, name = secrets.token_hex(12), secrets.token_hex(12)
    pwd, new = secrets.token_hex(16), secrets.token_hex(16)
    salt = secrets.token_bytes(16)
    with auth.database() as db:
        db.execute("INSERT INTO app_users VALUES (%s,%s,%s,'admin')",
                   (root, salt, auth.derive(pwd, salt)))
    a, b = [TestClient(app, headers=WRITE, base_url="https://testserver") for _ in range(2)]
    path = "/api/auth/users"
    def login(client, username, password):
        return client.post("/api/auth/login", json=dict(username=username, password=password))
    try:
        assert login(a, root, pwd).status_code == 200
        assert a.post(path+"/remove", json=dict(username=root)).status_code == 409
        assert a.post(path+"/role", json=dict(username=root, role="user")).status_code == 409
        assert a.post(path, json=dict(username=name,password="short")).status_code == 422
        data = dict(username=name, password=pwd)
        assert a.post(path, json=data).status_code == 201
        assert a.post(path, json=data).status_code == 409
        rows = a.get(path).json()
        assert dict(username=name, role="user") in rows
        assert all(set(row) == {"username", "role"} for row in rows)
        assert login(b, name, pwd).status_code == 200
        assert b.get(path).status_code == 403
        assert a.post(path+"/role", json=dict(username=name, role="admin")).status_code == 200
        assert b.get(path).status_code == 401
        assert login(b, name, pwd).json()["role"] == "admin"
        assert b.get(path).status_code == 200
        assert a.post(path+"/password", json=dict(username=name,password=new)).status_code == 200
        assert b.get(path).status_code == 401
        assert login(b, name, pwd).status_code == 401
        assert login(b, name, new).status_code == 200
        assert a.post(path+"/remove", json=dict(username=name)).status_code == 200
        assert b.get(path).status_code == 401
        assert login(b, name, new).status_code == 401
        assert a.post(path+"/remove", json=dict(username=name)).status_code == 404
    finally:
        with auth.database() as db:
            db.execute("DELETE FROM app_users WHERE username IN (%s,%s)", (root, name))


def test_startup_without_initial_settings(monkeypatch):
    monkeypatch.delenv("INITIAL_ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("INITIAL_ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    monkeypatch.setenv("INITIAL_ADMIN_USERNAME", "admin")
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        with TestClient(app):
            pass


@pytest.fixture
def bootstrap_db(monkeypatch):
    from psycopg import connect, sql
    from psycopg.conninfo import make_conninfo

    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    schema = "bootstrap_" + secrets.token_hex(8)
    with connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            monkeypatch.setenv("DATABASE_URL", make_conninfo(url, options="-csearch_path=" + schema))
            monkeypatch.setenv("INITIAL_ADMIN_USERNAME", "first")
            monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", secrets.token_hex(20))
            yield
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_admin_startup_and_restart(bootstrap_db, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    password = os.environ["INITIAL_ADMIN_PASSWORD"]
    def start(_):
        with TestClient(app) as client:
            assert client.get("/health").is_success
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(start, range(3)))
    with auth.database() as db:
        original = db.execute("SELECT * FROM app_users").fetchall()
        assert len(original) == 1 and original[0]["role"] == "admin"
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", secrets.token_hex(20))
    start(0)
    monkeypatch.setenv("INITIAL_ADMIN_USERNAME", "second")
    start(0)
    with auth.database() as db:
        assert db.execute("SELECT * FROM app_users").fetchall() == original
    monkeypatch.delenv("INITIAL_ADMIN_USERNAME")
    monkeypatch.delenv("INITIAL_ADMIN_PASSWORD")
    with TestClient(app, headers=WRITE, base_url="https://testserver") as client:
        response = client.post("/api/auth/login", json=dict(username="first", password=password))
        assert response.json() == {"username": "first", "role": "admin"}
        assert client.get("/api/auth/users").json() == [response.json()]


def test_admin_startup_invalid_settings(bootstrap_db, monkeypatch):
    monkeypatch.delenv("INITIAL_ADMIN_PASSWORD")
    with pytest.raises(RuntimeError, match="INITIAL_ADMIN_PASSWORD"):
        auth.initialize_admin()
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", "short-test")
    with pytest.raises(RuntimeError) as exc:
        auth.initialize_admin()
    assert "short-test" not in str(exc.value)
    assert "INITIAL_ADMIN_PASSWORD 长度不足" in str(exc.value)
    assert "INITIAL_ADMIN_USERNAME" not in str(exc.value)
    monkeypatch.setenv("INITIAL_ADMIN_PASSWORD", secrets.token_hex(20))
    with auth.database() as db:
        db.execute("INSERT INTO app_users VALUES ('first',%s,%s,'user')", (bytes(16), bytes(64)))
    with pytest.raises(RuntimeError, match="INITIAL_ADMIN_USERNAME"):
        auth.initialize_admin()
    with auth.database() as db:
        assert db.execute("SELECT role FROM app_users").fetchall() == [{"role": "user"}]


def test_ai_quota_concurrency_and_isolation(bootstrap_db, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import main

    monkeypatch.setattr(main, "AI_LIMITS", main.load_ai_limits({"AI_USER_MINUTE_LIMIT": "3"}))
    with auth.database() as db:
        for name in ("alice", "bob"):
            db.execute("INSERT INTO app_users VALUES (%s,%s,%s,'user')", (name, bytes(16), bytes(64)))

    def attempt(_):
        try:
            main.reserve_ai_call("alice")
            return 200
        except main.HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        responses = list(pool.map(attempt, range(10)))
    assert responses.count(200) == 3 and responses.count(429) == 7
    main.reserve_ai_call("bob")
    with auth.database() as db:
        rows = db.execute("SELECT username, daily, monthly FROM ai_usage ORDER BY username").fetchall()
    assert rows == [dict(username="alice", daily=3, monthly=3), dict(username="bob", daily=1, monthly=1)]


def test_personal_limits(bootstrap_db, monkeypatch):
    import main
    monkeypatch.setattr(main, "AI_LIMITS", main.load_ai_limits({"AI_USER_MINUTE_LIMIT": "7"}))
    path = "/api/auth/users/limits"
    with TestClient(app, headers=WRITE, base_url="https://testserver") as client:
        assert client.post("/api/auth/login", json=dict(
            username="first", password=os.environ["INITIAL_ADMIN_PASSWORD"])).is_success
        assert client.post("/api/auth/users", json=dict(
            username="member", password=secrets.token_hex(16))).is_success
        def set_limits(**changes):
            values = dict(username="member", minute=None, daily=None, monthly=None)
            return client.post(path, json={**values, **changes})

        assert set_limits(username="missing").status_code == 404
        for invalid in (0, -1, 1.5, True, "3", 2147483648):
            assert set_limits(minute=invalid).status_code == 422
        assert set_limits(daily=1).is_success
        data = client.get(path).json()
        assert data["defaults"]["user"]["minute"] == 7
        assert data["users"][-1] == dict(username="member", role="user",
                                         minute=None, daily=1, monthly=None)
        main.reserve_ai_call("member")
        for limits, message in [({"daily": 1}, "今日"), ({"monthly": 1}, "本月"),
                                ({"minute": 1}, "60 秒")]:
            assert set_limits(**limits).is_success
            with pytest.raises(main.HTTPException) as exc:
                main.reserve_ai_call("member")
            assert exc.value.status_code == 429 and message in exc.value.detail
        assert set_limits(minute=2).is_success
        main.reserve_ai_call("member")
        assert set_limits().is_success
        main.reserve_ai_call("member")
        with auth.database() as db:
            assert not db.execute("SELECT 1 FROM ai_user_limits").fetchone()
            assert db.execute("SELECT daily FROM ai_usage").fetchone()["daily"] == 3
        assert set_limits(username="first", monthly=10).is_success
        assert client.get(path).json()["users"][0]["monthly"] == 10
