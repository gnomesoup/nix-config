"""Executed only inside the pinned Zulip 11.6 application shell.

policy.py is prepended by the host. No settings/secrets are printed.
"""
import contextlib
import inspect
import json
import os


def provision_in_zulip(*, check=False):
    with at_stage("runtime", "incompatible_api"):
        from django.db import transaction
        from django.db.models import Q
        from version import ZULIP_VERSION_WITHOUT_COMMIT
        from zerver.actions.create_user import do_create_user, notify_created_bot
        from zerver.actions.user_settings import do_change_user_delivery_email
        from zerver.lib.users import (
            check_bot_name_available, check_can_create_bot,
            check_full_name, check_valid_bot_type,
        )
        from zerver.models import Realm, UserProfile
    with at_stage("runtime", "version_mismatch"):
        if ZULIP_VERSION_WITHOUT_COMMIT != "11.6":
            raise ValueError()
    bot_fields = (
        "id", "email", "delivery_email", "full_name", "is_active", "is_bot",
        "bot_type", "bot_owner_id", "role", "is_staff", "can_forge_sender",
        "can_create_users", "can_change_user_emails", "realm_id",
    )
    legacy_fields = (*bot_fields, "email_address_visibility")
    with at_stage("schema", "incompatible_api"):
        for field in bot_fields:
            UserProfile._meta.get_field(field)
        # 11.6 stores api_key as a concrete CharField. Inspect metadata only;
        # including it in .only() or accessing an instance would read the key.
        UserProfile._meta.get_field("api_key")
        UserProfile._meta.get_field("email_address_visibility")
        for field in ("id", "string_id", "deactivated"):
            Realm._meta.get_field(field)
        # Bind planned calls without invoking actions or accessing credential values.
        create_args = dict(
            email=BOT_EMAIL, password=None, realm=None, full_name=BOT_NAME,
            bot_type=1, role=400, bot_owner=None, acting_user=None,
            default_all_public_streams=False, default_sending_stream=None,
            default_events_register_stream=None,
        )
        inspect.signature(do_create_user).bind(**create_args)
        inspect.signature(notify_created_bot).bind(None)
        inspect.signature(do_change_user_delivery_email).bind(None, ARCHIVE_EMAIL, acting_user=None)
        inspect.signature(UserProfile.email_address_is_realm_public).bind(None)
        inspect.signature(check_bot_name_available).bind(
            realm_id=1, full_name=BOT_NAME, is_activation=False)
        inspect.signature(check_can_create_bot).bind(None, 1)
        inspect.signature(check_valid_bot_type).bind(None, 1)
        inspect.signature(check_full_name).bind(
            full_name_raw=BOT_NAME, user_profile=None, realm=None)
        if UserProfile.DEFAULT_BOT != 1 or UserProfile.ROLE_MEMBER != 400:
            raise ValueError()
    # Explicit projection excludes owner/legacy/bot password and API-key columns.
    users = UserProfile.objects.only(*bot_fields, "email_address_visibility")
    # Only provisioning serializes writers. Preflight takes no transaction/row locks.
    atomic = contextlib.nullcontext if check else transaction.atomic
    def locked(query):
        return query if check else query.select_for_update()
    with at_stage("realm", "identity_mismatch"), atomic():
        realm = locked(Realm.objects).get(string_id=REALM_ID)
        realm_data = {"string_id": realm.string_id, "url": realm.url,
                      "deactivated": realm.deactivated}
        with at_stage("owner", "identity_mismatch"):
            owner = locked(users).get(realm=realm, delivery_email__iexact=OWNER_EMAIL)
            owner_data = {name: getattr(owner, name) for name in (
                "id", "delivery_email", "is_active", "is_bot", "role")}
            decide(realm_data, owner_data, None)
        with at_stage("migration", "identity_mismatch"):
            # Immutable ID, not an email/name search: never move another identity.
            legacy = locked(users).get(id=LEGACY_ID)
            legacy_data = {name: getattr(legacy, name) for name in legacy_fields}
            migration = migration_state(legacy_data, realm.id)
            # Hidden-address accounts keep their API pseudonym. If visibility
            # changed to public, the supported action would overwrite it.
            if migration == "required" and legacy.email_address_is_realm_public():
                raise ValueError()
        with at_stage("archive", "email_conflict"):
            archived = list(locked(users).filter(realm=realm).filter(
                Q(email__iexact=ARCHIVE_EMAIL) | Q(delivery_email__iexact=ARCHIVE_EMAIL)))
            if any(user.id != LEGACY_ID for user in archived):
                raise ValueError()
        with at_stage("bot", "identity_mismatch"):
            matches = list(locked(users).filter(realm=realm).filter(
                Q(email__iexact=BOT_EMAIL) | Q(delivery_email__iexact=BOT_EMAIL)))
            matches = [user for user in matches if user.id != LEGACY_ID]
            if len(matches) > 1:
                raise ValueError()
            bot = matches[0] if matches else None
            if migration == "required" and bot is not None:
                raise ValueError()
            status = decide(realm_data, owner_data, None if bot is None else
                            {name: getattr(bot, name) for name in bot_fields})
        if bot is None:
            with at_stage("name", "name_conflict"):
                if check_full_name(full_name_raw=BOT_NAME, user_profile=owner, realm=realm) != BOT_NAME:
                    raise ValueError()
                check_bot_name_available(realm_id=realm.id, full_name=BOT_NAME,
                                         is_activation=False)
            with at_stage("permissions", "permission_denied"):
                check_can_create_bot(owner, UserProfile.DEFAULT_BOT)
                check_valid_bot_type(owner, UserProfile.DEFAULT_BOT)
        if check:
            return {
                "status": "checked", "stage": "complete", "realm": realm.string_id,
                "site": realm.url, "bot_email": BOT_EMAIL, "owner_email": OWNER_EMAIL,
                "user_id": None if bot is None else bot.id,
                "bot_status": "absent" if bot is None else "existing",
                "name_status": "available" if bot is None else "existing",
                "migration_status": migration, "legacy_user_id": LEGACY_ID,
                "archive_email": ARCHIVE_EMAIL,
            }
        if migration == "required":
            with at_stage("migrate", "action_failed"):
                # This one fixed move is authorized by the server administrator,
                # not delegated through the owner's REST email-change permission.
                do_change_user_delivery_email(legacy, ARCHIVE_EMAIL, acting_user=None)
            with at_stage("migration_verify", "verification_failed"):
                migrated = users.get(id=LEGACY_ID)
                expected = dict(legacy_data, delivery_email=ARCHIVE_EMAIL)
                if {name: getattr(migrated, name) for name in legacy_fields} != expected:
                    raise ValueError()
                if migration_state(expected, realm.id) != "already_archived":
                    raise ValueError()
                if users.filter(realm=realm).filter(
                        Q(email__iexact=BOT_EMAIL) | Q(delivery_email__iexact=BOT_EMAIL)).exists():
                    raise ValueError()
        if status == "created":
            with at_stage("create", "action_failed"):
                create_args.update(realm=realm, bot_owner=owner, acting_user=owner)
                bot = do_create_user(**create_args)
                notify_created_bot(bot)
        with at_stage("verify", "verification_failed"):
            bot = users.get(id=bot.id, realm=realm)
            decide(realm_data, owner_data, {name: getattr(bot, name) for name in bot_fields})
            result = {
                "status": status, "realm": realm.string_id, "site": realm.url,
                "bot_email": bot.delivery_email, "user_id": bot.id,
                "owner_email": OWNER_EMAIL, "api_key": bot.api_key,
            }
    return result


def run_container():
    # Never relay app logging, exceptions, ORM representations, or tracebacks.
    with open(os.devnull, "w") as sink:
        try:
            with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                result = provision_in_zulip(check=CHECK_ONLY)
        except SafeFailure as exc:
            result = {"status": "error", "stage": exc.stage, "category": exc.category}
        except Exception:
            result = {"status": "error", "stage": "runtime", "category": "action_failed"}
    print(json.dumps(result, separators=(",", ":")))


run_container()
