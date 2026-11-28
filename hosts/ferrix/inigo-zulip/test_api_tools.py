"""Read-only tools exercised through the installed Hermes plugin loader."""

import base64
import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

ROOT = Path(os.environ.get("INIGO_ZULIP_PLUGIN_DIR", Path(__file__).parent)).resolve()
TOOLS = {
    "zulip_list_users",
    "zulip_get_user",
    "zulip_get_identity",
    "zulip_get_server_info",
}


class ToolTests(unittest.TestCase):
    @contextmanager
    def loaded(self, settings=""):
        from hermes_cli.plugins import PluginManager
        from hermes_cli.plugins_discovery import scan_directory
        from tools.registry import registry

        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as directory:
            home = Path(directory)
            (home / "plugins").mkdir()
            (home / "plugins" / "nix-managed-inigo-zulip-plugin").symlink_to(ROOT)
            for subdir in ("cron", "sessions", "logs", "memories", "credentials"):
                (home / subdir).mkdir()
            (home / "credentials" / "inigo-zulip-api-key").write_text("test-secret\n")
            (home / "config.yaml").write_text(
                "plugins:\n  enabled: [inigo-zulip]\n  entries:\n"
                "    inigo-zulip:\n      settings:\n"
                + (settings or "        site: https://chat.mmjo.com\n")
            )
            with patch.dict(
                os.environ,
                {
                    "HERMES_HOME": directory,
                    "CREDENTIALS_DIRECTORY": str(home / "credentials"),
                },
            ):
                manager = PluginManager(scope_key=directory)
                try:
                    manager._load_plugin(scan_directory(home / "plugins", "user")[0])
                    entries = {
                        name: registry.get_entry(name, scope=directory)
                        for name in TOOLS
                    }
                    self.assertTrue(
                        all(entries.values()),
                        "Read-only Zulip tools are not registered",
                    )
                    yield entries
                finally:
                    manager.unload("inigo-zulip")
                self.assertTrue(
                    all(
                        registry.get_entry(name, scope=directory) is None
                        for name in TOOLS
                    )
                )

    @contextmanager
    def response(self, payload):
        from unittest.mock import MagicMock

        connection = MagicMock()
        connection.getresponse.return_value.status = 200
        connection.getresponse.return_value.read.return_value = json.dumps(
            payload
        ).encode()
        with patch("http.client.HTTPSConnection", return_value=connection):
            yield connection

    def test_list_search_includes_inactive_and_bots_with_truthful_pagination(self):
        members = [
            {
                "user_id": 9,
                "email": "inigo-retired@mmjo.com",
                "full_name": "Inigo",
                "is_active": False,
                "is_bot": False,
            },
            {
                "user_id": 42,
                "email": "inigo@mmjo.com",
                "full_name": "Inigo",
                "is_active": True,
                "is_bot": True,
                "bot_type": 1,
                "bot_owner_id": 1,
                "api_key": "never-return",
            },
            {
                "user_id": 1,
                "email": "admin@mmjo.com",
                "full_name": "Admin",
                "is_active": True,
                "is_bot": False,
            },
        ]
        with (
            self.loaded() as entries,
            self.response({"result": "success", "members": members}) as connection,
        ):
            entry = entries["zulip_list_users"]
            first = json.loads(entry.handler({"query": "INIGO", "limit": 1}))
            self.assertEqual(first["users"], [members[0]])
            self.assertEqual(
                {
                    key: first[key]
                    for key in (
                        "total",
                        "returned",
                        "offset",
                        "has_more",
                        "next_offset",
                    )
                },
                {
                    "total": 2,
                    "returned": 1,
                    "offset": 0,
                    "has_more": True,
                    "next_offset": 1,
                },
            )
            self.assertEqual(first["scope"], "accessible_accounts")
            self.assertTrue(first["untrusted_content"])
            second = json.loads(
                entry.handler({"query": "inigo", "offset": 1, "limit": 1})
            )
            self.assertEqual(second["users"][0]["user_id"], 42)
            self.assertNotIn("never-return", json.dumps(second))
            self.assertFalse(second["has_more"])
            self.assertIsNone(second["next_offset"])
            all_users = json.loads(entry.handler({}))
            self.assertEqual(all_users["total"], 3)
            self.assertEqual(all_users["returned"], 3)
            empty = json.loads(entry.handler({"offset": 100}))
            self.assertEqual(empty["users"], [])
            self.assertEqual(empty["total"], 3)
            self.assertFalse(empty["has_more"])
            connection.request.assert_called_with(
                "GET",
                "/api/v1/users?include_custom_profile_fields=false",
                headers=unittest.mock.ANY,
            )
            self.assertEqual(
                set(entry.schema["parameters"]["properties"]),
                {"query", "offset", "limit"},
            )

    def test_identity_uses_dedicated_credential_and_projects_fields(self):
        from unittest.mock import MagicMock

        payload = {
            "result": "success",
            "user_id": 42,
            "email": "inigo@mmjo.com",
            "full_name": "Inigo",
            "is_bot": True,
            "is_active": True,
            "bot_owner_id": 1,
            "api_key": "never-return",
            "password": "never-return",
            "profile_data": {"secret": "never-return"},
        }
        connection = MagicMock()
        connection.getresponse.return_value.status = 200
        connection.getresponse.return_value.read.return_value = json.dumps(
            payload
        ).encode()
        with (
            self.loaded() as entries,
            patch(
                "http.client.HTTPSConnection", return_value=connection
            ) as constructor,
        ):
            result = json.loads(entries["zulip_get_identity"].handler({}))
            self.assertEqual(
                result,
                {
                    "user": {
                        key: payload[key]
                        for key in (
                            "user_id",
                            "email",
                            "full_name",
                            "is_bot",
                            "is_active",
                            "bot_owner_id",
                        )
                    },
                    "untrusted_content": True,
                },
            )
            constructor.assert_called_once_with("chat.mmjo.com", timeout=15)
            method, path = connection.request.call_args.args
            self.assertEqual((method, path), ("GET", "/api/v1/users/me"))
            headers = connection.request.call_args.kwargs["headers"]
            token = base64.b64encode(b"inigo@mmjo.com:test-secret").decode()
            self.assertEqual(headers["Authorization"], "Basic " + token)
            self.assertNotIn("never-return", json.dumps(result))
            connection.close.assert_called_once()

    def test_get_user_by_numeric_id_exposes_only_account_metadata(self):
        user = {
            "user_id": 9,
            "email": "inigo-retired@mmjo.com",
            "delivery_email": "inigo-retired@mmjo.com",
            "full_name": "Inigo",
            "is_active": False,
            "is_bot": False,
            "role": 400,
            "is_admin": False,
            "is_owner": False,
            "api_key": "never-return",
        }
        with (
            self.loaded() as entries,
            self.response({"result": "success", "user": user}) as connection,
        ):
            entry = entries["zulip_get_user"]
            result = json.loads(entry.handler({"user_id": 9}))
            self.assertEqual(
                result,
                {
                    "user": {k: v for k, v in user.items() if k != "api_key"},
                    "untrusted_content": True,
                },
            )
            connection.request.assert_called_once_with(
                "GET",
                "/api/v1/users/9?include_custom_profile_fields=false",
                headers=unittest.mock.ANY,
            )
            self.assertEqual(entry.schema["parameters"]["required"], ["user_id"])

    def test_server_info_whitelists_basic_organization_and_version_fields(self):
        info = {
            "zulip_version": "11.0",
            "zulip_feature_level": 400,
            "realm_name": "mmjo",
            "realm_url": "https://chat.mmjo.com",
            "realm_uri": "https://chat.mmjo.com",
            "realm_web_public_access_enabled": False,
        }
        with (
            self.loaded() as entries,
            self.response(
                {
                    "result": "success",
                    **info,
                    "authentication_methods": {"api_key": "never-return"},
                    "realm_description": "never-return",
                }
            ) as connection,
        ):
            self.assertEqual(
                json.loads(entries["zulip_get_server_info"].handler({})),
                {"server": info, "untrusted_content": True},
            )
            connection.request.assert_called_once_with(
                "GET", "/api/v1/server_settings", headers=unittest.mock.ANY
            )

    def test_invalid_arguments_fail_closed_before_network(self):
        cases = {
            "zulip_get_identity": [
                None,
                [],
                {"endpoint": "/messages"},
                {"api_key": "secret"},
            ],
            "zulip_get_server_info": [{"site": "https://evil.example"}],
            "zulip_get_user": [
                {},
                {"user_id": True},
                {"user_id": 0},
                {"user_id": -1},
                {"user_id": "9/messages"},
                {"user_id": 1.5},
                {"user_id": 2**40},
                {"user_id": 9, "method": "POST"},
            ],
            "zulip_list_users": [
                {"limit": 0},
                {"limit": 101},
                {"limit": True},
                {"limit": 1.2},
                {"offset": -1},
                {"offset": 1000001},
                {"offset": False},
                {"query": None},
                {"query": "a" * 201},
                {"include_messages": True},
            ],
        }
        with (
            self.loaded() as entries,
            patch("http.client.HTTPSConnection") as constructor,
        ):
            for name, arguments in cases.items():
                for args in arguments:
                    with self.subTest(name=name, args=args):
                        self.assertEqual(
                            json.loads(entries[name].handler(args)),
                            {"error": "INVALID_ARGUMENT"},
                        )
            constructor.assert_not_called()

    def test_http_failures_return_fixed_codes_without_reading_error_body_or_redirecting(
        self,
    ):
        cases = {
            301: "UNSAFE_REDIRECT",
            302: "UNSAFE_REDIRECT",
            307: "UNSAFE_REDIRECT",
            401: "AUTHENTICATION_ERROR",
            403: "PERMISSION_DENIED",
            404: "NOT_FOUND",
            429: "RATE_LIMITED",
            500: "HTTP_ERROR",
            204: "HTTP_ERROR",
        }
        with self.loaded() as entries:
            for status, code in cases.items():
                with (
                    self.subTest(status=status),
                    self.response(
                        {"result": "error", "msg": "test-secret"}
                    ) as connection,
                ):
                    connection.getresponse.return_value.status = status
                    self.assertEqual(
                        json.loads(entries["zulip_get_user"].handler({"user_id": 9})),
                        {"error": code},
                    )
                    connection.getresponse.return_value.read.assert_not_called()
                    connection.request.assert_called_once()
                    connection.close.assert_called_once()

    def test_transport_failures_are_sanitized_and_closed(self):
        import http.client
        import ssl

        cases = [
            (TimeoutError("test-secret"), "TIMEOUT"),
            (OSError("test-secret"), "NETWORK_ERROR"),
            (ssl.SSLError("test-secret"), "NETWORK_ERROR"),
            (http.client.HTTPException("test-secret"), "NETWORK_ERROR"),
        ]
        with self.loaded() as entries:
            for exception, code in cases:
                with self.subTest(code=code), self.response({}) as connection:
                    connection.request.side_effect = exception
                    self.assertEqual(
                        json.loads(entries["zulip_get_identity"].handler({})),
                        {"error": code},
                    )
                    connection.close.assert_called_once()

    def test_invalid_json_result_and_response_shapes_are_sanitized(self):
        cases = [
            None,
            [],
            {},
            {"result": "error", "msg": "test-secret"},
            {"result": "success"},
            {"result": "success", "members": None},
            {"result": "success", "members": [None]},
            {"result": "success", "members": [{"user_id": True}]},
            {"result": "success", "members": [{"user_id": 9}, {"user_id": 9}]},
        ]
        with self.loaded() as entries:
            for payload in cases:
                with self.subTest(payload=payload), self.response(payload):
                    self.assertEqual(
                        json.loads(entries["zulip_list_users"].handler({})),
                        {"error": "PROTOCOL_ERROR"},
                    )
            with self.response({}) as connection:
                for body in (
                    b"test-secret",
                    b"\xff",
                    b'{"result":"success","members":NaN}',
                    b'{"result":"success","result":"error"}',
                ):
                    connection.getresponse.return_value.read.return_value = body
                    self.assertEqual(
                        json.loads(entries["zulip_list_users"].handler({})),
                        {"error": "PROTOCOL_ERROR"},
                    )

    def test_response_size_is_bounded_before_parsing(self):
        with self.loaded() as entries, self.response({}) as connection:
            connection.getresponse.return_value.read.return_value = b"x" * (
                4 * 1024 * 1024 + 1
            )
            self.assertEqual(
                json.loads(entries["zulip_list_users"].handler({})),
                {"error": "RESPONSE_TOO_LARGE"},
            )
            connection.getresponse.return_value.read.assert_called_once_with(
                4 * 1024 * 1024 + 1
            )
            connection.close.assert_called_once()

    def test_projected_metadata_rejects_nested_or_wrong_scalar_types(self):
        invalid_user = {
            "full_name": {"api_key": "test-secret"},
            "email": [],
            "delivery_email": {},
            "is_active": 1,
            "is_bot": "true",
            "is_admin": None,
            "is_owner": [],
            "is_guest": 0,
            "role": True,
            "bot_type": {},
            "bot_owner_id": False,
        }
        invalid_server = {
            "realm_name": {"api_key": "test-secret"},
            "zulip_version": [],
            "zulip_feature_level": True,
            "realm_url": {},
            "realm_uri": [],
            "realm_web_public_access_enabled": "false",
        }
        with self.loaded() as entries:
            for field, value in invalid_user.items():
                with (
                    self.subTest(field=field),
                    self.response({"result": "success", "user_id": 9, field: value}),
                ):
                    self.assertEqual(
                        json.loads(entries["zulip_get_identity"].handler({})),
                        {"error": "PROTOCOL_ERROR"},
                    )
            for field, value in invalid_server.items():
                with (
                    self.subTest(field=field),
                    self.response({"result": "success", field: value}),
                ):
                    self.assertEqual(
                        json.loads(entries["zulip_get_server_info"].handler({})),
                        {"error": "PROTOCOL_ERROR"},
                    )
            for user in (
                None,
                [],
                {},
                {"user_id": "9"},
                {"user_id": 0},
                {"user_id": 10},
            ):
                with (
                    self.subTest(user=user),
                    self.response({"result": "success", "user": user}),
                ):
                    self.assertEqual(
                        json.loads(entries["zulip_get_user"].handler({"user_id": 9})),
                        {"error": "PROTOCOL_ERROR"},
                    )
            with self.response(
                {
                    "result": "success",
                    "user": {
                        "user_id": 9,
                        "delivery_email": None,
                        "bot_type": None,
                        "bot_owner_id": None,
                    },
                }
            ):
                self.assertEqual(
                    json.loads(entries["zulip_get_user"].handler({"user_id": 9}))[
                        "user"
                    ],
                    {
                        "user_id": 9,
                        "delivery_email": None,
                        "bot_type": None,
                        "bot_owner_id": None,
                    },
                )

    def test_endpoint_whitelist_and_unknown_tools_fail_closed(self):
        import importlib

        with (
            self.loaded() as entries,
            patch("http.client.HTTPSConnection") as constructor,
        ):
            module = importlib.import_module(
                entries["zulip_get_identity"].handler.__module__
            )
            for path in (
                "/api/v1/messages",
                "https://evil.example",
                "/api/v1/users/0?include_custom_profile_fields=false",
                "/api/v1/users/01?include_custom_profile_fields=false",
                "/api/v1/users/me?x=1",
                "/api/v1/users/9",
                "/api/v1/users/2147483648?include_custom_profile_fields=false",
            ):
                with (
                    self.subTest(path=path),
                    self.assertRaises(module.ToolError) as caught,
                ):
                    module.request(path)
                self.assertEqual(str(caught.exception), "INVALID_ARGUMENT")
            self.assertEqual(
                json.loads(module.handler_for("unknown")({})),
                {"error": "INVALID_ARGUMENT"},
            )
            constructor.assert_not_called()
            self.assertEqual(
                entries["zulip_get_user"].schema["parameters"]["properties"]["user_id"][
                    "maximum"
                ],
                2147483647,
            )

    def test_missing_systemd_credential_does_not_use_other_sources(self):
        with (
            self.loaded() as entries,
            patch.dict(
                os.environ,
                {
                    "CREDENTIALS_DIRECTORY": "/nonexistent",
                    "ZULIP_API_KEY": "never-use",
                    "ZULIP_EMAIL": "admin@mmjo.com",
                },
            ),
            patch("http.client.HTTPSConnection") as constructor,
        ):
            for entry in entries.values():
                self.assertFalse(entry.check_fn())
                args = (
                    {"user_id": 9} if entry.schema["name"] == "zulip_get_user" else {}
                )
                self.assertEqual(
                    json.loads(entry.handler(args)), {"error": "CREDENTIAL_ERROR"}
                )
            constructor.assert_not_called()

    def test_transport_creation_read_and_cleanup_failures_never_escape(self):
        with self.loaded() as entries:
            handler = entries["zulip_get_identity"].handler
            with patch(
                "http.client.HTTPSConnection", side_effect=OSError("test-secret")
            ):
                self.assertEqual(json.loads(handler({})), {"error": "NETWORK_ERROR"})
            for stage in ("getresponse", "read", "close"):
                with self.subTest(stage=stage), self.response({}) as connection:
                    target = (
                        connection.getresponse.return_value
                        if stage == "read"
                        else connection
                    )
                    getattr(target, stage).side_effect = OSError("test-secret")
                    self.assertEqual(
                        json.loads(handler({})), {"error": "NETWORK_ERROR"}
                    )
                    connection.close.assert_called_once()
            with self.response({}) as connection:
                connection.request.side_effect = RuntimeError("test-secret")
                self.assertEqual(json.loads(handler({})), {"error": "INTERNAL_ERROR"})
                connection.close.assert_called_once()

    def test_registers_only_four_sync_read_only_tools(self):
        with self.loaded() as entries:
            for name, entry in entries.items():
                self.assertEqual(entry.toolset, "zulip")
                self.assertFalse(entry.is_async)
                self.assertEqual(entry.schema["name"], name)
                self.assertFalse(entry.schema["parameters"]["additionalProperties"])
                self.assertTrue(entry.check_fn())


if __name__ == "__main__":
    unittest.main()
