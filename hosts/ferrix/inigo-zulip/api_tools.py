"""Four GET-only metadata tools, not a general-purpose Zulip API client.

The normal member bot credential also permits other operations on the server;
only this tool surface is read-only. No administrator credential is used here.
"""

import base64
import http.client
import json
import re

from .adapter import ZulipError, read_api_key

BOT_EMAIL = "inigo@mmjo.com"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_USER_ID = 2147483647
USERS_PATH = "/api/v1/users?include_custom_profile_fields=false"
TOOL_DESCRIPTIONS = {
    "zulip_list_users": "List/search accessible Zulip accounts, including inactive users and bots. Pagination is local to the filtered accessible account list, not a global directory guarantee.",
    "zulip_get_user": "Inspect one accessible Zulip account by numeric user ID (no messages or API keys).",
    "zulip_get_identity": "Read the dedicated normal-member bot's authenticated Zulip identity; does not grant administrator access.",
    "zulip_get_server_info": "Read basic Zulip server and organization information.",
}
# Scalar types and nullable fields follow Zulip 11.6's User schema. Never copy
# arbitrary values, even when their field names are allowlisted.
USER_FIELDS = {
    "user_id": (int,),
    "full_name": (str,),
    "email": (str,),
    "delivery_email": (str, type(None)),
    "is_active": (bool,),
    "is_bot": (bool,),
    "bot_type": (int, type(None)),
    "bot_owner_id": (int, type(None)),
    "is_admin": (bool,),
    "is_owner": (bool,),
    "is_guest": (bool,),
    "role": (int,),
}
SERVER_FIELDS = {
    "zulip_version": (str,),
    "zulip_feature_level": (int,),
    "realm_name": (str,),
    "realm_url": (str,),
    "realm_uri": (str,),
    "realm_web_public_access_enabled": (bool,),
}


class ToolError(Exception):
    """Only fixed local codes cross the tool boundary."""


def request(path):
    # Defense in depth: callers cannot introduce endpoints, queries, or methods.
    if path not in ("/api/v1/users/me", USERS_PATH, "/api/v1/server_settings"):
        match = re.fullmatch(
            r"/api/v1/users/([1-9][0-9]{0,9})\?include_custom_profile_fields=false",
            path,
        )
        if match is None or int(match[1]) > MAX_USER_ID:
            raise ToolError("INVALID_ARGUMENT")
    key = read_api_key()
    token = base64.b64encode(f"{BOT_EMAIL}:{key}".encode()).decode("ascii")
    connection = None
    try:
        connection = http.client.HTTPSConnection("chat.mmjo.com", timeout=15)
        # http.client never follows redirects and ignores proxy environment vars.
        connection.request(
            "GET",
            path,
            headers={"Authorization": "Basic " + token, "Accept": "application/json"},
        )
        response = connection.getresponse()
        status = response.status
        if 300 <= status < 400:
            raise ToolError("UNSAFE_REDIRECT")
        if status != 200:
            raise ToolError(
                {
                    401: "AUTHENTICATION_ERROR",
                    403: "PERMISSION_DENIED",
                    404: "NOT_FOUND",
                    429: "RATE_LIMITED",
                }.get(status, "HTTP_ERROR")
            )
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise ToolError("RESPONSE_TOO_LARGE")
        try:
            payload = json.loads(
                body, object_pairs_hook=unique_object, parse_constant=invalid_constant
            )
        except (ValueError, UnicodeError, RecursionError):
            raise ToolError("PROTOCOL_ERROR") from None
        if not isinstance(payload, dict) or payload.get("result") != "success":
            raise ToolError("PROTOCOL_ERROR")
        return payload
    except TimeoutError:
        raise ToolError("TIMEOUT") from None
    except (OSError, http.client.HTTPException):
        raise ToolError("NETWORK_ERROR") from None
    finally:
        if connection is not None:
            connection.close()


def invalid_constant(value):
    raise ValueError("Invalid JSON constant")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def project(payload, fields):
    if not isinstance(payload, dict):
        raise ToolError("PROTOCOL_ERROR")
    result = {}
    for key, types in fields.items():
        if key in payload:
            value = payload[key]
            if type(value) not in types:
                raise ToolError("PROTOCOL_ERROR")
            result[key] = value
    return result


def project_user(payload):
    result = project(payload, USER_FIELDS)
    user_id = result.get("user_id")
    if type(user_id) is not int or not 1 <= user_id <= MAX_USER_ID:
        raise ToolError("PROTOCOL_ERROR")
    return result


def identity(args):
    return {
        "user": project_user(request("/api/v1/users/me")),
        "untrusted_content": True,
    }


def list_users(args):
    # Zulip 11.6 returns all accessible users in this one response (no upstream
    # offset/limit API). Do not filter by activity or bot status, or silently
    # truncate a large response and then claim that it is a complete directory.
    payload = request(USERS_PATH)
    query = args.get("query", "").casefold()
    members = payload.get("members")
    if not isinstance(members, list):
        raise ToolError("PROTOCOL_ERROR")
    users = [project_user(user) for user in members]
    if len({user["user_id"] for user in users}) != len(users):
        raise ToolError("PROTOCOL_ERROR")
    users = [
        user
        for user in users
        if any(
            query in str(user.get(field) or "").casefold()
            for field in ("full_name", "email", "delivery_email", "user_id")
        )
    ]
    offset, limit = args.get("offset", 0), args.get("limit", 50)
    page = users[offset : offset + limit]
    more = offset + len(page) < len(users)
    return {
        "users": page,
        "total": len(users),
        "returned": len(page),
        "offset": offset,
        "has_more": more,
        "next_offset": offset + len(page) if more else None,
        "scope": "accessible_accounts",
        "untrusted_content": True,
    }


def validate_args(name, args):
    allowed = (
        {"query", "offset", "limit"}
        if name == "zulip_list_users"
        else ({"user_id"} if name == "zulip_get_user" else set())
    )
    if (
        name not in TOOL_DESCRIPTIONS
        or not isinstance(args, dict)
        or set(args) - allowed
    ):
        raise ToolError("INVALID_ARGUMENT")
    if name == "zulip_get_user":
        value = args.get("user_id")
        if type(value) is not int or not 1 <= value <= MAX_USER_ID:
            raise ToolError("INVALID_ARGUMENT")
    if name == "zulip_list_users":
        for field, default, low, high in (
            ("offset", 0, 0, 1000000),
            ("limit", 50, 1, 100),
        ):
            value = args.get(field, default)
            if type(value) is not int or not low <= value <= high:
                raise ToolError("INVALID_ARGUMENT")
        query = args.get("query", "")
        if not isinstance(query, str) or len(query) > 200:
            raise ToolError("INVALID_ARGUMENT")


def handler_for(name):
    def handler(args, **kwargs):
        try:
            validate_args(name, args)
            if name == "zulip_get_identity":
                return json.dumps(identity(args))
            if name == "zulip_list_users":
                return json.dumps(list_users(args))
            if name == "zulip_get_user":
                payload = request(
                    f"/api/v1/users/{args['user_id']}?include_custom_profile_fields=false"
                )
                user = project_user(payload.get("user"))
                if user["user_id"] != args["user_id"]:
                    raise ToolError("PROTOCOL_ERROR")
                return json.dumps({"user": user, "untrusted_content": True})
            payload = request("/api/v1/server_settings")
            return json.dumps(
                {"server": project(payload, SERVER_FIELDS), "untrusted_content": True}
            )
        except ToolError as error:
            return json.dumps({"error": str(error)})
        except ZulipError:
            return json.dumps({"error": "CREDENTIAL_ERROR"})
        except TimeoutError:
            return json.dumps({"error": "TIMEOUT"})
        except (OSError, http.client.HTTPException):
            return json.dumps({"error": "NETWORK_ERROR"})
        except Exception:  # noqa: BLE001 - no exception text may leave the tool boundary
            return json.dumps({"error": "INTERNAL_ERROR"})

    return handler


def available():
    try:
        read_api_key()
        return True
    except ZulipError:
        return False


def register(ctx):
    for name, description in TOOL_DESCRIPTIONS.items():
        ctx.register_tool(
            name=name,
            toolset="zulip",
            schema={
                "name": name,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "maxLength": 200},
                        "offset": {"type": "integer", "minimum": 0, "maximum": 1000000},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                    }
                    if name == "zulip_list_users"
                    else (
                        {
                            "user_id": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": MAX_USER_ID,
                            }
                        }
                        if name == "zulip_get_user"
                        else {}
                    ),
                    "additionalProperties": False,
                    "required": ["user_id"] if name == "zulip_get_user" else [],
                },
            },
            handler=handler_for(name),
            check_fn=available,
        )
