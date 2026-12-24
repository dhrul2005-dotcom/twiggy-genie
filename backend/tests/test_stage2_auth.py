import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import anyio
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Ensure app.database can initialize even if no .env exists in test environments.
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from app.constants import CITY_CENTRES
from app.database import Base, get_db
from app.main import app
from app.models import AuthToken
from app.security import hash_token


async def asgi_request(
    method: str,
    path: str,
    json_body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    parsed = urlsplit(path)
    body = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
    raw_headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    if headers:
        for k, v in headers.items():
            raw_headers.append((k.lower().encode("latin-1"), v.encode("latin-1")))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": parsed.path,
        "raw_path": parsed.path.encode("latin-1"),
        "query_string": parsed.query.encode("latin-1"),
        "headers": raw_headers,
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }

    sent = False
    status_code = 0
    chunks: list[bytes] = []

    async def receive() -> dict:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        nonlocal status_code
        if message["type"] == "http.response.start":
            status_code = message["status"]
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    await app(scope, receive, send)
    raw = b"".join(chunks)
    return status_code, (json.loads(raw.decode("utf-8")) if raw else {})


def call(
    method: str,
    path: str,
    json_body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    return anyio.run(asgi_request, method, path, json_body, headers)


class Stage2AuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.test_engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.TestSession = sessionmaker(
            bind=self.test_engine, autoflush=False, autocommit=False
        )
        Base.metadata.create_all(bind=self.test_engine)

        def override_get_db():
            db = self.TestSession()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db

    def tearDown(self) -> None:
        app.dependency_overrides.clear()
        self.test_engine.dispose()

    def test_signup_defaults_to_city_centre_and_hides_password(self) -> None:
        status, data = call(
            "POST",
            "/api/auth/signup",
            {
                "email": "Asha@Example.com",
                "password": "StrongPassword123",
                "name": "Asha",
                "city": "bengaluru",
                "diet": "veg",
                "allergens": ["Peanut", "dairy", "peanut"],
                "budget": 450,
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(data["token_type"], "bearer")
        user = data["user"]
        self.assertNotIn("password_hash", user)
        self.assertNotIn("password", user)
        self.assertEqual(user["email"], "asha@example.com")
        self.assertEqual(user["city"], "Bengaluru")
        self.assertEqual(user["address"], "Bengaluru City Centre")
        self.assertEqual((user["lat"], user["lng"]), CITY_CENTRES["Bengaluru"])
        self.assertEqual(user["diet"], "veg")
        self.assertEqual(user["allergens"], ["peanut", "dairy"])
        self.assertEqual(user["budget"], 450)
        self.assertFalse(user["is_eval"])

    def test_duplicate_signup_returns_409(self) -> None:
        payload = {"email": "dup@example.com", "password": "Password123", "city": "Pune"}
        s1, _ = call("POST", "/api/auth/signup", payload)
        s2, _ = call("POST", "/api/auth/signup", {**payload, "email": "DUP@example.com"})
        self.assertEqual(s1, 201)
        self.assertEqual(s2, 409)

    def test_login_success_and_wrong_password(self) -> None:
        call(
            "POST",
            "/api/auth/signup",
            {"email": "me@example.com", "password": "CorrectHorse1", "city": "Delhi"},
        )
        s_bad, _ = call(
            "POST",
            "/api/auth/login",
            {"email": "me@example.com", "password": "WrongPassword"},
        )
        self.assertEqual(s_bad, 401)

        s_ok, data = call(
            "POST",
            "/api/auth/login",
            {"email": "ME@example.com", "password": "CorrectHorse1"},
        )
        self.assertEqual(s_ok, 200)
        self.assertTrue(data["token"])

    def test_profile_requires_valid_unexpired_token_and_logout_revokes(self) -> None:
        s_no_tok, _ = call("GET", "/api/profile")
        self.assertEqual(s_no_tok, 401)

        s_bad_tok, _ = call(
            "GET", "/api/profile", headers={"Authorization": "Bearer not-a-real-token"}
        )
        self.assertEqual(s_bad_tok, 401)

        _, signup_data = call(
            "POST",
            "/api/auth/signup",
            {"email": "u1@example.com", "password": "Password123", "city": "Mumbai"},
        )
        token = signup_data["token"]
        headers = {"Authorization": f"Bearer {token}"}

        s_prof, prof = call("GET", "/api/profile", headers=headers)
        self.assertEqual(s_prof, 200)
        self.assertEqual(prof["city"], "Mumbai")

        # Update city -> address/coords move to new city centre automatically
        s_upd, upd = call(
            "PATCH",
            "/api/profile",
            {"city": "Hyderabad", "diet": "jain", "allergens": ["soy"], "budget": 700},
            headers=headers,
        )
        self.assertEqual(s_upd, 200)
        self.assertEqual(upd["city"], "Hyderabad")
        self.assertEqual(upd["address"], "Hyderabad City Centre")
        self.assertEqual((upd["lat"], upd["lng"]), CITY_CENTRES["Hyderabad"])
        self.assertEqual(upd["diet"], "jain")
        self.assertEqual(upd["allergens"], ["soy"])
        self.assertEqual(upd["budget"], 700)

        # Logout revokes token
        s_out, _ = call("POST", "/api/auth/logout", headers=headers)
        self.assertEqual(s_out, 200)
        s_after, _ = call("GET", "/api/profile", headers=headers)
        self.assertEqual(s_after, 401)

        # Expired token is rejected
        _, login_data = call(
            "POST",
            "/api/auth/login",
            {"email": "u1@example.com", "password": "Password123"},
        )
        exp_token = login_data["token"]
        with self.TestSession() as db:
            row = db.get(AuthToken, hash_token(exp_token))
            assert row is not None
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
            db.commit()

        s_exp, _ = call(
            "GET", "/api/profile", headers={"Authorization": f"Bearer {exp_token}"}
        )
        self.assertEqual(s_exp, 401)

    def test_eval_token_creates_isolated_fresh_users(self) -> None:
        s1, d1 = call(
            "POST",
            "/api/eval/token",
            {"diet": "eggetarian", "allergens": ["peanut"], "city": "Chennai", "budget": 500},
        )
        s2, d2 = call(
            "POST",
            "/api/eval/token",
            {"diet": "jain", "allergens": ["dairy", "soy"], "city": "Pune", "budget": 300},
        )
        self.assertEqual(s1, 200)
        self.assertEqual(s2, 200)
        self.assertEqual(list(d1.keys()), ["token"])
        self.assertNotEqual(d1["token"], d2["token"])

        _, p1 = call("GET", "/api/profile", headers={"Authorization": f"Bearer {d1['token']}"})
        _, p2 = call("GET", "/api/profile", headers={"Authorization": f"Bearer {d2['token']}"})
        self.assertNotEqual(p1["id"], p2["id"])
        self.assertTrue(p1["is_eval"])
        self.assertEqual(p1["diet"], "eggetarian")
        self.assertEqual(p1["allergens"], ["peanut"])
        self.assertEqual(p1["city"], "Chennai")
        self.assertEqual(p1["address"], "Chennai City Centre")
        self.assertEqual(p2["diet"], "jain")
        self.assertEqual(p2["allergens"], ["dairy", "soy"])
        self.assertEqual(p2["budget"], 300)

    def test_validation_rejects_bad_city_diet_and_partial_coords(self) -> None:
        s_city, _ = call(
            "POST",
            "/api/eval/token",
            {"diet": "veg", "allergens": [], "city": "Atlantis", "budget": 500},
        )
        self.assertEqual(s_city, 422)

        s_diet, _ = call(
            "POST",
            "/api/eval/token",
            {"diet": "vegan", "allergens": [], "city": "Pune", "budget": 500},
        )
        self.assertEqual(s_diet, 422)

        s_coords, _ = call(
            "POST",
            "/api/eval/token",
            {"diet": "veg", "allergens": [], "city": "Pune", "budget": 500, "lat": 18.5},
        )
        self.assertEqual(s_coords, 422)


if __name__ == "__main__":
    unittest.main()
