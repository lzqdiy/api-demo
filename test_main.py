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
