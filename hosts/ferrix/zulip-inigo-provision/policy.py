"""Pure identity checks shared by the host tests and Zulip-side program."""
# The root organization has an empty slug; "mmjo" is only its display name.
REALM_ID = ""
REALM_URL = "https://chat.mmjo.com"
OWNER_EMAIL = "admin@mmjo.com"
OWNER_ID = 8
BOT_EMAIL = "inigo@mmjo.com"
BOT_NAME = "Inigo"
LEGACY_ID = 9
LEGACY_NAME = "Inigo legacy"
LEGACY_API_EMAIL = "user9@chat.mmjo.com"
ARCHIVE_EMAIL = "inigo-retired@mmjo.com"


import contextlib


STAGES = frozenset(("transport", "runtime", "schema", "realm", "owner",
                    "bot", "permissions", "name", "create",
                    "migration", "archive", "migrate", "migration_verify",
                    "verify", "credential", "complete"))
CATEGORIES = frozenset(("command_unavailable", "command_failed", "invalid_response",
                        "version_mismatch", "incompatible_api", "identity_mismatch",
                        "permission_denied", "name_conflict", "email_conflict",
                        "action_failed", "verification_failed", "unsafe_credential"))


class SafeFailure(ValueError):
    def __init__(self, stage, category):
        self.stage = stage if stage in STAGES else "runtime"
        self.category = category if category in CATEGORIES else "action_failed"
        super().__init__(self.stage + ":" + self.category)


@contextlib.contextmanager
def at_stage(stage, category):
    try:
        yield
    except SafeFailure:
        raise
    except Exception:
        raise SafeFailure(stage, category) from None


def decide(realm, owner, bot):
    """Return the operation; never modify a preexisting account."""
    if (realm != {"string_id": REALM_ID, "url": REALM_URL, "deactivated": False}
            or realm.get("deactivated") is not False):
        raise ValueError("realm identity mismatch")
    if (not owner or type(owner.get("id")) is not int or owner["id"] != OWNER_ID
            or owner.get("delivery_email", "").lower() != OWNER_EMAIL
            or owner.get("is_active") is not True or owner.get("is_bot") is not False
            or owner.get("role") not in (100, 200, 300, 400)):
        raise ValueError("owner identity mismatch")
    if bot is None:
        return "created"
    expected = {
        "email": BOT_EMAIL, "delivery_email": BOT_EMAIL, "full_name": BOT_NAME,
        "is_active": True, "is_bot": True, "bot_type": 1,
        "bot_owner_id": owner["id"], "role": 400, "is_staff": False,
        "can_forge_sender": False, "can_create_users": False,
        "can_change_user_emails": False,
    }
    if (type(bot.get("id")) is not int or bot["id"] <= 0 or bot["id"] == LEGACY_ID
            or any(type(bot.get(key)) is not type(value) or bot.get(key) != value
                   for key, value in expected.items())):
        raise ValueError("existing account identity mismatch")
    return "existing"


def migration_state(legacy, realm_id):
    """Only the explicitly authorized, inactive human ID may release the address."""
    expected = dict(id=LEGACY_ID, realm_id=realm_id, full_name=LEGACY_NAME,
                    email=LEGACY_API_EMAIL,
                    is_active=False, is_bot=False, bot_type=None)
    if any(type(legacy.get(k)) is not type(v) or legacy.get(k) != v
           for k, v in expected.items()):
        raise ValueError("migration identity mismatch")
    for email, status in ((BOT_EMAIL, "required"), (ARCHIVE_EMAIL, "already_archived")):
        if legacy.get("delivery_email") == email:
            return status
    raise ValueError("migration address mismatch")
