"""Observed private-email identities must authorize by the pinned numeric ID."""

import asyncio
import unittest
from unittest.mock import patch

import httpx
from gateway.config import PlatformConfig

from test_adapter import adapter


class PrivateIdentityTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def owner(**changes):
        return {
            "user_id": 8,
            "email": "user8@chat.mmjo.com",
            "delivery_email": None,
            "is_active": True,
            "is_bot": False,
            **changes,
        }

    def client(self, members):
        def serve(request):
            if request.url.path.endswith("/users/me"):
                payload = {"user_id": 42, "email": "inigo@mmjo.com", "is_bot": True}
            else:
                payload = {"members": members}
            return httpx.Response(200, json={"result": "success", **payload})

        return adapter.ZulipClient(
            "https://chat.mmjo.com", "inigo@mmjo.com", "test-secret",
            transport=httpx.MockTransport(serve),
        )

    async def test_pinned_owner_resolves_when_delivery_email_is_hidden(self):
        members = [self.owner(), self.owner(user_id=77, email="admin@mmjo.com")]
        client = self.client(members)
        try:
            self.assertEqual(
                await client.resolve_identities("admin@mmjo.com", allowed_user_id=8),
                (42, 8),
            )
        finally:
            await client.close()

    async def test_pinned_owner_never_falls_back_to_another_email_match(self):
        cases = [
            [],
            [self.owner(user_id=77, email="admin@mmjo.com")],
            [self.owner(is_active=False)],
            [self.owner(is_bot=True)],
            [self.owner(), self.owner()],
        ]
        for members in cases:
            client = self.client(members)
            try:
                with self.subTest(members=members), self.assertRaises(adapter.ZulipError):
                    await client.resolve_identities("admin@mmjo.com", allowed_user_id=8)
            finally:
                await client.close()

    async def test_adapter_connect_grants_only_the_pinned_private_owner(self):
        from gateway.platform_registry import PlatformEntry, platform_registry

        class Context:
            def register_platform(self, **kwargs):
                platform_registry.register(PlatformEntry(source="plugin", **kwargs))

        adapter.register(Context())

        async def serve(request):
            if request.url.path.endswith("/users/me"):
                payload = {"user_id": 42, "email": "inigo@mmjo.com", "is_bot": True}
            elif request.url.path.endswith("/users"):
                payload = {
                    "members": [
                        self.owner(),
                        self.owner(user_id=77, email="admin@mmjo.com"),
                    ]
                }
            elif request.url.path.endswith("/register"):
                payload = {"queue_id": "test-queue", "last_event_id": 0}
            elif request.method == "GET":
                await asyncio.Future()
                raise AssertionError("Unexpectedly completed test long poll")
            else:
                payload = {}
            return httpx.Response(200, json={"result": "success", **payload})

        config = PlatformConfig(
            extra={"bot_email": "inigo@mmjo.com", "allowed_user_id": 8}
        )
        with patch.object(adapter.ZulipAdapter, "_write_runtime_status_safe"):
            instance = adapter.ZulipAdapter(config, transport=httpx.MockTransport(serve))
            try:
                with patch.object(adapter, "read_api_key", return_value="test-secret"):
                    self.assertTrue(await instance.connect())
                self.assertEqual(instance._allowed_id, 8)
                self.assertEqual(config.extra["allowed_users"], ["8"])
            finally:
                await instance.disconnect()
        self.assertEqual(config.extra["allowed_users"], [])

    def test_pinned_owner_configuration_requires_a_positive_integer(self):
        valid = {"bot_email": "inigo@mmjo.com", "allowed_user_id": 8}
        self.assertTrue(adapter.validate_config(PlatformConfig(extra=valid)))
        for value in (True, False, 0, -1, "8", 8.0, 2147483647 + 1):
            config = PlatformConfig(extra={**valid, "allowed_user_id": value})
            with self.subTest(value=value):
                self.assertFalse(adapter.validate_config(config))


if __name__ == "__main__":
    unittest.main()
