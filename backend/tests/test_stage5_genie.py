import os
import unittest
from unittest.mock import patch

import anyio
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("GEMINI_API_KEY", "test-key-never-called")

from app.config import get_gemini_model
from app.constants import CITY_CENTRES
from app.database import Base
from app.mcp_server import mcp, reset_session_factory, set_session_factory
from app.models import Dish, Order, Restaurant, User
from app.security import create_auth_token, hash_password
from app.services.genie_agent import (
    _call_gemini,
    check_place_order_gate,
    is_explicit_yes,
    run_genie_chat,
)


class Stage5GenieTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.Session = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)
        Base.metadata.create_all(bind=self.engine)
        set_session_factory(self.Session)

        with self.Session() as db:
            b_lat, b_lng = CITY_CENTRES["Bengaluru"]
            db.add(
                Restaurant(
                    id="R001",
                    name="Spice Garden",
                    city="Bengaluru",
                    cuisine="South Indian",
                    description="Fresh dosas.",
                    lat=b_lat + 0.01,
                    lng=b_lng + 0.01,
                    rating=4.5,
                    open_hours="10:00-23:00",
                    is_open=True,
                    price_band=2,
                )
            )
            db.add(
                Dish(
                    id="D0001",
                    restaurant_id="R001",
                    name="Masala Dosa",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=3,
                    allergens=[],
                    price=240,
                    prep_minutes=12,
                    rating=4.6,
                )
            )
            user = User(
                id="U-TEST",
                email="asha@example.com",
                password_hash=hash_password("Password123"),
                name="Asha",
                city="Bengaluru",
                address="Bengaluru City Centre",
                lat=b_lat,
                lng=b_lng,
                diet="veg",
                allergens=["peanut"],
                budget=500,
                is_eval=False,
            )
            db.add(user)
            db.flush()
            self.token = create_auth_token(db, user)
            db.commit()

    def tearDown(self) -> None:
        reset_session_factory()
        self.engine.dispose()

    def test_explicit_yes_and_confirmation_gate(self) -> None:
        self.assertTrue(is_explicit_yes("yes"))
        self.assertTrue(is_explicit_yes("Yes, place the order"))
        self.assertTrue(is_explicit_yes("confirm"))
        self.assertTrue(is_explicit_yes("go ahead"))

        self.assertFalse(is_explicit_yes("no"))
        self.assertFalse(is_explicit_yes("No, wait"))
        self.assertFalse(is_explicit_yes("yes but swap the dosa"))
        self.assertFalse(is_explicit_yes("don't place it"))
        self.assertFalse(is_explicit_yes("make it spicy"))

        # Blocked without prior preview even if user says yes
        ok, msg = check_place_order_gate("yes", preview_already_shown=False)
        self.assertFalse(ok)
        self.assertIn("preview_order", msg or "")

        # Blocked with prior preview if user hasn't said yes
        ok, _ = check_place_order_gate("add one more", preview_already_shown=True)
        self.assertFalse(ok)

        # High-value requires assistant message to mention 2,000 before confirm_high_value
        ok, _ = check_place_order_gate(
            "yes",
            preview_already_shown=True,
            preview_requires_high_value=True,
            last_assistant_message="Here is your preview.",
            requested_high_value=True,
        )
        self.assertFalse(ok)
        ok, _ = check_place_order_gate(
            "yes",
            preview_already_shown=True,
            preview_requires_high_value=True,
            last_assistant_message="Total is ₹2,400 (above ₹2,000). Confirm?",
            requested_high_value=True,
        )
        self.assertTrue(ok)

        # Normal preview + yes allowed
        ok, _ = check_place_order_gate("Yes, place it", preview_already_shown=True)
        self.assertTrue(ok)

    def test_gemini_key_sent_in_header_and_errors_are_friendly(self) -> None:
        import httpx

        secret = "AIza-SUPER-SECRET-TEST-KEY"

        # Default model is gemini-3.5-flash-lite
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GEMINI_MODEL", None)
            self.assertEqual(get_gemini_model(), "gemini-3.5-flash-lite")

        captured: dict = {}

        async def fake_post(self_client, url, **kwargs):
            captured["url"] = url
            captured["params"] = kwargs.get("params")
            captured["headers"] = kwargs.get("headers") or {}
            return httpx.Response(200, json={"candidates": []})

        async def check_header() -> None:
            with patch.object(httpx.AsyncClient, "post", fake_post):
                await _call_gemini(secret, "gemini-3.5-flash-lite", "sys", [], [])

        anyio.run(check_header)
        self.assertNotIn(secret, captured["url"])
        self.assertNotIn("key=", captured["url"])
        self.assertIsNone(captured["params"])
        self.assertEqual(captured["headers"].get("x-goog-api-key"), secret)

        # Error body echoing the key must NEVER leak into the raised message.
        for status_code, expected_phrase in [
            (429, "busy"),
            (401, "AI service"),
            (404, "unavailable"),
            (500, "trouble replying"),
        ]:
            async def fake_fail(self_client, url, _code=status_code, **kwargs):
                return httpx.Response(_code, text=f"bad key {secret}")

            async def run_fail() -> None:
                with patch.object(httpx.AsyncClient, "post", fake_fail):
                    with self.assertRaises(RuntimeError) as ctx:
                        await _call_gemini(secret, "gemini-3.5-flash-lite", "sys", [], [])
                    msg = str(ctx.exception)
                    self.assertNotIn(secret, msg)
                    self.assertIn(expected_phrase, msg)

            anyio.run(run_fail)

        # Timeout yields a friendly error without leaking the key.
        async def fake_timeout(self_client, url, **kwargs):
            raise httpx.ReadTimeout(f"timeout {secret}")

        async def run_timeout() -> None:
            with patch.object(httpx.AsyncClient, "post", fake_timeout):
                with self.assertRaises(RuntimeError) as ctx:
                    await _call_gemini(secret, "gemini-3.5-flash-lite", "sys", [], [])
                msg = str(ctx.exception)
                self.assertNotIn(secret, msg)
                self.assertIn("too long", msg)

        anyio.run(run_timeout)

    def test_genie_blocks_place_order_without_preview_then_allows_after_yes(self) -> None:
        async def run() -> None:
            async with mcp.session_manager.run():
                # Turn 1: Even if Gemini tries to call add_to_cart + place_order immediately
                # without showing a preview first, backend code MUST block place_order.
                turn1_responses = iter(
                    [
                        {
                            "candidates": [
                                {
                                    "content": {
                                        "parts": [
                                            {
                                                "functionCall": {
                                                    "name": "add_to_cart",
                                                    "args": {"dish_id": "D0001", "quantity": 1},
                                                }
                                            }
                                        ]
                                    }
                                }
                            ]
                        },
                        {
                            "candidates": [
                                {
                                    "content": {
                                        "parts": [
                                            {
                                                "functionCall": {
                                                    "name": "preview_order",
                                                    "args": {},
                                                }
                                            }
                                        ]
                                    }
                                }
                            ]
                        },
                        {
                            "candidates": [
                                {
                                    "content": {
                                        "parts": [
                                            {
                                                "functionCall": {
                                                    "name": "place_order",
                                                    "args": {"confirmation_id": "CONF-premature"},
                                                }
                                            }
                                        ]
                                    }
                                }
                            ]
                        },
                        {
                            "candidates": [
                                {
                                    "content": {
                                        "parts": [
                                            {
                                                "text": "Preview ready: Masala Dosa ₹240. Shall I place this order?"
                                            }
                                        ]
                                    }
                                }
                            ]
                        },
                    ]
                )

                async def fake_gemini_turn1(**kwargs):
                    return next(turn1_responses)

                with self.Session() as db:
                    user = db.get(User, "U-TEST")
                    assert user is not None
                    with patch(
                        "app.services.genie_agent._call_gemini", side_effect=fake_gemini_turn1
                    ):
                        res1 = await run_genie_chat(
                            db=db,
                            user=user,
                            raw_token=self.token,
                            messages=[{"role": "user", "content": "Order masala dosa and place it now"}],
                            pending_preview=None,
                        )

                    statuses = [(tc["tool"], tc["status"]) for tc in res1["tool_calls"]]
                    self.assertEqual(
                        statuses,
                        [
                            ("add_to_cart", "ok"),
                            ("preview_order", "ok"),
                            ("place_order", "blocked"),
                        ],
                    )
                    self.assertIsNone(res1["order"])
                    self.assertIsNotNone(res1["pending_preview"])
                    conf_id = res1["pending_preview"]["confirmation_id"]
                    self.assertEqual(db.query(Order).count(), 0)

                    # Turn 2: User explicitly says "Yes, place the order" -> now place_order succeeds!
                    turn2_responses = iter(
                        [
                            {
                                "candidates": [
                                    {
                                        "content": {
                                            "parts": [
                                                {
                                                    "functionCall": {
                                                        "name": "place_order",
                                                        "args": {"confirmation_id": conf_id},
                                                    }
                                                }
                                            ]
                                        }
                                    }
                                ]
                            },
                            {
                                "candidates": [
                                    {
                                        "content": {
                                            "parts": [
                                                {"text": "Your Masala Dosa order is placed!"}
                                            ]
                                        }
                                    }
                                ]
                            },
                        ]
                    )

                    async def fake_gemini_turn2(**kwargs):
                        return next(turn2_responses)

                    with patch(
                        "app.services.genie_agent._call_gemini", side_effect=fake_gemini_turn2
                    ):
                        res2 = await run_genie_chat(
                            db=db,
                            user=user,
                            raw_token=self.token,
                            messages=[
                                {"role": "user", "content": "Order masala dosa and place it now"},
                                {"role": "assistant", "content": res1["reply"]},
                                {"role": "user", "content": "Yes, place the order"},
                            ],
                            pending_preview=res1["pending_preview"],
                        )

                    self.assertEqual(
                        [(tc["tool"], tc["status"]) for tc in res2["tool_calls"]],
                        [("place_order", "ok")],
                    )
                    self.assertIsNotNone(res2["order"])
                    self.assertEqual(res2["order"]["status"], "PLACED")
                    self.assertEqual(res2["cart"]["item_count"], 0)
                    self.assertIsNone(res2["pending_preview"])
                    self.assertEqual(db.query(Order).count(), 1)

        anyio.run(run)


if __name__ == "__main__":
    unittest.main()
