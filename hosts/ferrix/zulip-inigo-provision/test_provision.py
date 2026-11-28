"""Local tests; Docker is never contacted. Run with python3 -m unittest -v."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent


class ProvisionTests(unittest.TestCase):
    def test_help_and_unknown_arguments_never_provision(self):
        for args, status in ((["--help"], 0), (["--rotate"], 2)):
            with self.subTest(args=args):
                result = subprocess.run([sys.executable, str(HERE / "provision.py"), *args],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, status)
                self.assertNotIn("api_key", result.stdout + result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    @unittest.skipUnless(os.environ.get("INIGO_PROVISION_CLI"), "installed-package check")
    @unittest.skipIf(os.geteuid() == 0, "requires an actual unprivileged caller")
    def test_installed_command_is_runnable_and_root_only(self):
        result = subprocess.run([os.environ["INIGO_PROVISION_CLI"]], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "inigo-zulip-provision: must run as root\n")

    @unittest.skipIf(os.geteuid() == 0, "requires an actual unprivileged caller")
    def test_unprivileged_cli_fails_without_output(self):
        result = subprocess.run(
            [sys.executable, str(HERE / "provision.py")], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "inigo-zulip-provision: must run as root\n")


class IdentityTests(unittest.TestCase):
    def identities(self):
        realm = {"string_id": "", "url": "https://chat.mmjo.com", "deactivated": False}
        owner = {"id": 8, "delivery_email": "admin@mmjo.com", "is_active": True,
                 "is_bot": False, "role": 100}
        bot = {"id": 44, "email": "inigo@mmjo.com",
               "delivery_email": "inigo@mmjo.com", "full_name": "Inigo",
               "is_active": True, "is_bot": True, "bot_type": 1,
               "bot_owner_id": 8, "role": 400, "is_staff": False,
               "can_forge_sender": False, "can_create_users": False,
               "can_change_user_emails": False}
        return realm, owner, bot

    def test_wrong_identity_or_privileges_fail_closed(self):
        from policy import decide
        cases = [
            (0, "url", "https://elsewhere.example"), (0, "string_id", "other"),
            (0, "string_id", "mmjo"), (0, "string_id", "zulipinternal"),
            (0, "deactivated", True), (0, "deactivated", 0),
            (1, "is_active", False), (1, "is_bot", True), (1, "role", 600),
            (1, "delivery_email", "other@mmjo.com"), (1, "id", True), (1, "id", 17),
            (2, "is_active", False), (2, "is_bot", False), (2, "bot_type", 2),
            (2, "bot_owner_id", 18), (2, "full_name", "Someone"), (2, "role", 100),
            (2, "email", "other@mmjo.com"), (2, "delivery_email", "other@mmjo.com"),
            (2, "is_staff", True), (2, "can_forge_sender", True),
            (2, "can_create_users", True), (2, "can_change_user_emails", True),
            (2, "bot_type", True), (2, "is_bot", 1), (2, "id", True), (2, "id", 9),
        ]
        for target, name, value in cases:
            with self.subTest(target=target, name=name, value=value):
                values = self.identities()
                values[target][name] = value
                with self.assertRaises(ValueError):
                    decide(*values)

    def test_identity_decides_create_or_reuse_without_mutation(self):
        from policy import decide
        realm, owner, bot = self.identities()
        import copy
        original = copy.deepcopy((realm, owner, bot))
        self.assertEqual(decide(realm, owner, None), "created")
        self.assertEqual(decide(realm, owner, bot), "existing")
        self.assertEqual((realm, owner, bot), original)


class ContainerTests(unittest.TestCase):
    """Execute embedded code with a tiny in-memory ORM; not a live Zulip test."""
    def environment(self, *, existing=False, active=True, fail_create=False, archived=False):
        import contextlib
        import copy
        import types
        from unittest.mock import patch
        realm = types.SimpleNamespace(id=2, string_id="", url="https://chat.mmjo.com",
                                      deactivated=False, get_bot_domain=lambda: "chat.mmjo.com")
        class User(types.SimpleNamespace):
            DEFAULT_BOT = 1
            ROLE_MEMBER = 400
            def email_address_is_realm_public(self):
                return self.email_address_visibility == 1
            @property
            def api_key(self):
                events.append("legacy_key_read" if self.id == 9 else "key_read")
                return ("b" if self.id == 9 else "a") * 32
        r, o, b = IdentityTests().identities()
        owner = User(**o, email='user8@chat.mmjo.com', realm_id=2, realm=realm,
                     full_name='Michael Pfammatter', bot_type=None, email_address_visibility=3,
                     can_change_user_emails=False)
        old_email = 'inigo-retired@mmjo.com' if archived or existing else 'inigo@mmjo.com'
        legacy = User(id=9, email='user9@chat.mmjo.com', delivery_email=old_email,
                      full_name="Inigo legacy", realm_id=2, realm=realm, is_bot=False,
                      is_active=active, role=400, bot_owner_id=None, bot_type=None,
                      email_address_visibility=3, is_staff=False, can_forge_sender=False,
                      can_create_users=False, can_change_user_emails=False)
        rows = [owner, legacy]
        if existing:
            rows.append(User(**b, realm_id=2, realm=realm))
        events = []
        class Q:
            def __init__(self, **kwargs): self.parts = [kwargs]
            def __or__(self, other):
                q = Q(); q.parts = self.parts + other.parts; return q
        def matches(row, kwargs):
            for k, v in kwargs.items():
                field, _, lookup = k.partition('__')
                actual = getattr(row, field, None)
                if lookup == 'iexact':
                    if actual is None or actual.lower() != v.lower(): return False
                elif actual != v: return False
            return True
        class Query:
            def __init__(self, data, selected=None):
                self.data, self.selected = data, selected
            def select_for_update(self):
                events.append('row_lock')
                return self
            def only(self, *fields):
                if 'api_key' in fields or 'password' in fields: raise AssertionError('secret query')
                return Query(self.data, set(fields))
            def load(self, row):
                if isinstance(row, User):
                    if self.selected is None:
                        events.append('credential_columns_selected')
                    else:
                        events.append('safe_user_projection')
                return row
            def filter(self, *qs, **kwargs):
                return Query([r for r in self.data if matches(r, kwargs) and
                              all(any(matches(r, p) for p in q.parts) for q in qs)], self.selected)
            def get(self, **kwargs):
                found = self.filter(**kwargs).data
                if len(found) != 1: raise ValueError('private ORM failure')
                return self.load(found[0])
            def exists(self): return bool(self.data)
            def values_list(self, field, flat): return [getattr(r, field) for r in self.data]
            def count(self): return len(self.data)
            def __iter__(self): return iter([self.load(row) for row in self.data])
        @contextlib.contextmanager
        def atomic():
            original = [(u, copy.copy(u.__dict__)) for u in rows]
            events.append('begin')
            try: yield
            except Exception:
                rows[:] = [u for u, _ in original]
                for u, data in original: u.__dict__.clear(); u.__dict__.update(data)
                events.append('rollback')
                raise
            else: events.append('commit')
        class JsonableError(Exception): pass
        def name(realm_id, full_name, *, is_activation):
            events.append('name_check')
            if Query(rows).filter(realm_id=realm_id, full_name=full_name, is_active=True).exists():
                raise JsonableError('Name in use')
        def create(email, password, realm, full_name, bot_type, role, bot_owner, acting_user,
                   default_all_public_streams, default_sending_stream, default_events_register_stream):
            events.append('create')
            if fail_create: raise RuntimeError('sensitive create failure')
            self.assertEqual(email, 'inigo@mmjo.com')
            self.assertFalse(any(u.email.lower() == email.lower() or
                                 u.delivery_email.lower() == email.lower() for u in rows))
            bot = User(**b, realm_id=2, realm=realm)
            rows.append(bot)
            return bot
        def notify(bot): events.append('notify')
        def change_email(user_profile, new_email, *, acting_user):
            self.assertIsNone(acting_user)
            self.assertIs(user_profile, legacy)
            self.assertEqual(user_profile.id, 9)
            self.assertEqual(new_email, 'inigo-retired@mmjo.com')
            events.append('legacy_email_change')
            user_profile.delivery_email = new_email
            if user_profile.email_address_is_realm_public():
                user_profile.email = new_email
        def permission(owner, bot_type): events.append('permission_check')
        def full_name(full_name_raw, *, user_profile, realm): return full_name_raw
        fields = types.SimpleNamespace(get_field=lambda field: field)
        User._meta = fields
        User.objects = Query(rows)
        Realm = types.SimpleNamespace(objects=Query([realm]), _meta=fields)
        modules = {
            'django.db': dict(transaction=types.SimpleNamespace(atomic=atomic)),
            'django.db.models': dict(Q=Q),
            'version': dict(ZULIP_VERSION_WITHOUT_COMMIT='11.6'),
            'zerver.actions.create_user': dict(do_create_user=create, notify_created_bot=notify),
            'zerver.actions.user_settings': dict(do_change_user_delivery_email=change_email),
            'zerver.lib.exceptions': dict(JsonableError=JsonableError),
            'zerver.lib.users': dict(check_bot_name_available=name, check_can_create_bot=permission,
                                     check_valid_bot_type=permission,
                                     check_full_name=full_name),
            'zerver.models': dict(Realm=Realm, UserProfile=User),
        }
        namespace = {}
        exec((HERE / 'policy.py').read_text() + '\n' +
             (HERE / 'container.py').read_text().rsplit('\nrun_container()', 1)[0], namespace)
        patches = patch.dict(sys.modules, {k: types.SimpleNamespace(**v) for k, v in modules.items()})
        return namespace, patches, events, legacy, rows, modules

    def test_active_display_name_conflict_never_mutates_any_account(self):
        import types
        for check in (False, True):
            ns, patches, events, legacy, rows, modules = self.environment(active=False)
            rows.append(types.SimpleNamespace(id=77, realm=legacy.realm, realm_id=2,
                        email='other@mmjo.com', delivery_email='other@mmjo.com',
                        full_name='Inigo', is_active=True))
            with patches, self.assertRaisesRegex(ValueError, 'name:name_conflict'):
                ns['provision_in_zulip'](check=check)
            self.assertFalse(legacy.is_active)
            self.assertNotIn('legacy_email_change', events)
            self.assertNotIn('deactivate', events)
            self.assertNotIn('create', events)
            self.assertNotIn('key_read', events)

    def test_creation_migrates_only_inactive_human_address_once_and_reuses_bot(self):
        ns, patches, events, legacy, rows, modules = self.environment(active=False)
        original = legacy.__dict__.copy()
        legacy_key = legacy.api_key
        events.clear()
        with patches:
            first = ns['provision_in_zulip']()
            second = ns['provision_in_zulip']()
        self.assertEqual(legacy.__dict__, dict(original, delivery_email='inigo-retired@mmjo.com'))
        self.assertEqual(legacy.email, 'user9@chat.mmjo.com')
        self.assertEqual(legacy.full_name, 'Inigo legacy')
        self.assertEqual(legacy.email_address_visibility, 3)
        self.assertEqual((first['status'], second['status']), ('created', 'existing'))
        self.assertEqual(first['api_key'], second['api_key'])
        self.assertNotEqual(first['api_key'], legacy_key)
        self.assertNotIn('deactivate', events)
        self.assertEqual(events.count('create'), 1)
        self.assertEqual(events.count('legacy_email_change'), 1)
        self.assertNotIn('legacy_key_read', events)
        self.assertLess(events.index('begin'), events.index('legacy_email_change'))
        self.assertLess(events.index('legacy_email_change'), events.index('create'))
        self.assertLess(events.index('begin'), events.index('create'))
        self.assertLess(events.index('notify'), events.index('commit'))

    def test_failed_creation_leaves_existing_accounts_unchanged(self):
        ns, patches, events, legacy, rows, modules = self.environment(active=False, fail_create=True)
        original = legacy.__dict__.copy()
        with patches, self.assertRaisesRegex(ValueError, 'create:action_failed'):
            ns['provision_in_zulip']()
        self.assertEqual(legacy.__dict__, original)
        self.assertNotIn('deactivate', events)
        self.assertIn('rollback', events)
        self.assertIn('legacy_email_change', events)
        self.assertNotIn('key_read', events)

    def test_preflight_predicts_migration_or_existing_bot_without_writes(self):
        for existing in (False, True):
            ns, patches, events, legacy, rows, modules = self.environment(existing=existing, active=False)
            before = legacy.__dict__.copy()
            with patches:
                result = ns['provision_in_zulip'](check=True)
            self.assertEqual(result['status'], 'checked')
            self.assertEqual(result['stage'], 'complete')
            self.assertEqual(result['name_status'], 'existing' if existing else 'available')
            self.assertEqual(result['bot_status'], 'existing' if existing else 'absent')
            self.assertNotIn('legacy_status', result)
            self.assertEqual(result['migration_status'], 'already_archived' if existing else 'required')
            self.assertEqual(result['legacy_user_id'], 9)
            self.assertEqual(result['archive_email'], 'inigo-retired@mmjo.com')
            self.assertEqual(legacy.__dict__, before)
            self.assertIn('safe_user_projection', events)
            for forbidden in ('key_read', 'legacy_key_read', 'legacy_email_change', 'credential_columns_selected', 'deactivate', 'create', 'notify', 'row_lock', 'begin'):
                self.assertNotIn(forbidden, events)

    def test_archive_collision_checks_both_fields_case_insensitively_even_inactive(self):
        import types
        for check in (True, False):
            for field in ('email', 'delivery_email'):
                ns, patches, events, legacy, rows, modules = self.environment(active=False)
                values = dict(id=77, realm=legacy.realm, email='other@mmjo.com',
                              delivery_email='other@mmjo.com', is_active=False)
                values[field] = 'INIGO-RETIRED@MMJO.COM'
                rows.append(types.SimpleNamespace(**values))
                with patches, self.assertRaisesRegex(ValueError, 'archive:email_conflict'):
                    ns['provision_in_zulip'](check=check)
                self.assertNotIn('legacy_email_change', events)
                self.assertNotIn('create', events)
                self.assertNotIn('legacy_key_read', events)

    def test_migration_rejects_missing_wrong_id_type_active_or_address(self):
        cases = [('id', 99), ('realm_id', 4), ('full_name', 'Other'), ('full_name', 'Inigo'),
                 ('is_bot', True), ('bot_type', 1), ('is_active', True),
                 ('is_active', 0), ('email', 'other@mmjo.com'), ('email', 'inigo@mmjo.com'),
                 ('delivery_email', 'other@mmjo.com'), ('email_address_visibility', 1)]
        for check in (True, False):
            for field, value in cases:
                with self.subTest(check=check, field=field):
                    ns, patches, events, legacy, rows, modules = self.environment(active=False)
                    setattr(legacy, field, value)
                    before = legacy.__dict__.copy()
                    with patches, self.assertRaisesRegex(ValueError, 'migration:identity_mismatch'):
                        ns['provision_in_zulip'](check=check)
                    self.assertEqual(legacy.__dict__, before)
                    self.assertNotIn('legacy_email_change', events)
                    self.assertNotIn('create', events)
            ns, patches, events, legacy, rows, modules = self.environment(active=False)
            rows.remove(legacy)
            with patches, self.assertRaisesRegex(ValueError, 'migration:identity_mismatch'):
                ns['provision_in_zulip'](check=check)

    def test_archived_human_with_absent_bot_is_safe_to_retry(self):
        ns, patches, events, legacy, rows, modules = self.environment(active=False, archived=True)
        before = legacy.__dict__.copy()
        with patches:
            checked = ns['provision_in_zulip'](check=True)
            result = ns['provision_in_zulip']()
        self.assertEqual(checked['migration_status'], 'already_archived')
        self.assertEqual(checked['bot_status'], 'absent')
        self.assertEqual(result['status'], 'created')
        self.assertEqual(legacy.__dict__, before)
        self.assertNotIn('legacy_email_change', events)
        self.assertNotIn('legacy_key_read', events)

    def test_server_authorized_move_does_not_require_or_grant_owner_email_permission(self):
        for check in (True, False):
            ns, patches, events, legacy, rows, modules = self.environment(active=False)
            owner = rows[0]
            owner.can_change_user_emails = False
            owner.role = 400
            before = owner.__dict__.copy()
            legacy.realm.get_bot_domain = lambda: self.fail('default domain convention used')
            with patches:
                result = ns['provision_in_zulip'](check=check)
            self.assertEqual(result['bot_email'], 'inigo@mmjo.com')
            self.assertEqual(owner.__dict__, before)
            self.assertEqual(events.count('permission_check'), 2)

    def test_owner_email_does_not_authorize_a_different_user_id(self):
        for check in (True, False):
            ns, patches, events, legacy, rows, modules = self.environment(active=False)
            rows[0].id = 17
            with patches, self.assertRaisesRegex(ValueError, 'owner:identity_mismatch'):
                ns['provision_in_zulip'](check=check)
            self.assertNotIn('legacy_email_change', events)
            self.assertNotIn('create', events)

    def test_target_address_cannot_be_stolen_from_an_unrelated_user(self):
        import types
        for check in (True, False):
            ns, patches, events, legacy, rows, modules = self.environment(active=False, archived=True)
            rows.append(types.SimpleNamespace(id=77, realm=legacy.realm,
                        email='INIGO@MMJO.COM', delivery_email='other@mmjo.com'))
            with patches, self.assertRaisesRegex(ValueError, 'bot:identity_mismatch'):
                ns['provision_in_zulip'](check=check)
            self.assertNotIn('legacy_email_change', events)
            self.assertNotIn('create', events)

    def test_incomplete_or_unsafe_email_action_is_rolled_back_before_bot_creation(self):
        for change in ('no_change', 'api_email_changed', 'reactivate', 'elevate_staff', 'privacy_changed', 'rename'):
            ns, patches, events, legacy, rows, modules = self.environment(active=False)
            before = legacy.__dict__.copy()
            def incorrect(user_profile, new_email, *, acting_user):
                if change == 'no_change':
                    return
                user_profile.delivery_email = new_email
                if change == 'api_email_changed':
                    user_profile.email = new_email
                if change == 'reactivate':
                    user_profile.is_active = True
                if change == 'elevate_staff':
                    user_profile.is_staff = True
                if change == 'privacy_changed':
                    user_profile.email_address_visibility = 1
                if change == 'rename':
                    user_profile.full_name = 'Inigo'
            with patches:
                setattr(sys.modules['zerver.actions.user_settings'], 'do_change_user_delivery_email', incorrect)
                with self.assertRaisesRegex(ValueError, 'migration_verify:verification_failed'):
                    ns['provision_in_zulip']()
            self.assertEqual(legacy.__dict__, before)
            self.assertIn('rollback', events)
            self.assertNotIn('create', events)
            self.assertNotIn('key_read', events)

    def test_migration_action_signature_drift_is_rejected_by_check(self):
        ns, patches, events, legacy, rows, modules = self.environment(active=False)
        with patches:
            setattr(sys.modules['zerver.actions.user_settings'], 'do_change_user_delivery_email', lambda: None)
            with self.assertRaisesRegex(ValueError, 'schema:incompatible_api'):
                ns['provision_in_zulip'](check=True)
        self.assertEqual(events, [])

    def test_preflight_checks_credential_field_schema_without_reading_values(self):
        ns, patches, events, legacy, rows, modules = self.environment(active=False)
        requested = []
        def missing_api_key(field):
            requested.append(field)
            if field == 'api_key':
                raise LookupError('schema drift')
            return field
        modules['zerver.models']['UserProfile']._meta.get_field = missing_api_key
        with patches, self.assertRaisesRegex(ValueError, 'schema:incompatible_api'):
            ns['provision_in_zulip'](check=True)
        self.assertIn('api_key', requested)
        self.assertNotIn('key_read', events)

    def test_upstream_failures_emit_only_safe_fixed_diagnostics(self):
        import contextlib
        import io
        secret = 'test-only-sensitive-upstream-detail'
        for target, expected in [('check_bot_name_available', ('name', 'name_conflict')),
                                 ('check_can_create_bot', ('permissions', 'permission_denied')),
                                 ('do_change_user_delivery_email', ('migrate', 'action_failed')),
                                 ('do_create_user', ('create', 'action_failed'))]:
            ns, patches, events, legacy, rows, modules = self.environment(active=False)
            def fail(*args, **kwargs):
                print(secret)
                print(secret, file=sys.stderr)
                raise RuntimeError(secret)
            ns['CHECK_ONLY'] = not target.startswith('do_')
            output, errors = io.StringIO(), io.StringIO()
            with patches:
                module = ('zerver.actions.create_user' if target == 'do_create_user' else
                          'zerver.actions.user_settings' if target == 'do_change_user_delivery_email' else
                          'zerver.lib.users')
                setattr(sys.modules[module], target, fail)
                with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                    ns['run_container']()
            self.assertEqual(json.loads(output.getvalue()), dict(status='error', stage=expected[0], category=expected[1]))
            self.assertNotIn(secret, output.getvalue() + errors.getvalue())
            self.assertEqual(errors.getvalue(), '')
            self.assertNotIn('key_read', events)

    def test_version_and_action_signature_drift_fail_before_database_queries(self):
        for drift in ('version', 'signature'):
            ns, patches, events, legacy, rows, modules = self.environment(active=False)
            with patches:
                if drift == 'version':
                    sys.modules['version'].ZULIP_VERSION_WITHOUT_COMMIT = '12.0'
                    expected = 'runtime:version_mismatch'
                else:
                    sys.modules['zerver.actions.create_user'].do_create_user = lambda: None
                    expected = 'schema:incompatible_api'
                with self.assertRaisesRegex(ValueError, expected):
                    ns['provision_in_zulip'](check=True)
            self.assertEqual(events, [])

    def test_existing_bot_does_not_need_creation_permission_or_name_uniqueness(self):
        for check in (False, True):
            ns, patches, events, legacy, rows, modules = self.environment(existing=True, active=False)
            rows[0].role = 400
            def denied(*args, **kwargs):
                raise AssertionError('creation-only validation called')
            users = modules['zerver.lib.users']
            for name in ('check_can_create_bot', 'check_valid_bot_type', 'check_bot_name_available'):
                users[name] = denied
            with patches:
                # patch.dict captured module objects, so update their attributes explicitly.
                for name in ('check_can_create_bot', 'check_valid_bot_type', 'check_bot_name_available'):
                    setattr(sys.modules['zerver.lib.users'], name, denied)
                result = ns['provision_in_zulip'](check=check)
            self.assertEqual(result['status'], 'checked' if check else 'existing')
            self.assertNotIn('name_check', events)

    def test_member_owner_can_create_when_official_permission_allows(self):
        ns, patches, events, legacy, rows, modules = self.environment(active=False)
        rows[0].role = 400
        with patches:
            result = ns['provision_in_zulip'](check=True)
        self.assertEqual(result['bot_status'], 'absent')
        self.assertEqual(events.count('permission_check'), 2)


class CredentialTests(unittest.TestCase):
    def test_invalid_keys_never_create_files(self):
        import tempfile
        from provision import persist_key

        for invalid in ("", "x" * 31, "x" * 33, "x" * 31 + "\n", "é" * 32, None):
            with self.subTest(invalid=repr(invalid)), tempfile.TemporaryDirectory() as directory:
                Path(directory).chmod(0o700)
                with self.assertRaisesRegex(ValueError, "invalid key"):
                    persist_key(Path(directory), invalid, expected_uid=os.geteuid())
                self.assertEqual(list(Path(directory).iterdir()), [])

    def test_existing_credential_without_newline_is_reused(self):
        import tempfile
        from provision import persist_key
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            directory.chmod(0o700)
            path = directory / "api-key"
            path.write_text("a" * 32)
            path.chmod(0o400)
            before = path.stat()
            persist_key(directory, "a" * 32, expected_uid=os.geteuid())
            self.assertEqual(path.read_text(), "a" * 32)
            self.assertEqual(path.stat().st_ino, before.st_ino)

    def test_key_is_private_atomic_and_idempotent(self):
        import tempfile
        from provision import persist_key

        with tempfile.TemporaryDirectory() as directory:
            Path(directory).chmod(0o700)
            path = Path(directory) / "api-key"
            persist_key(Path(directory), "a" * 32, expected_uid=os.geteuid())
            self.assertEqual(path.read_text(), "a" * 32 + "\n")
            self.assertEqual(path.stat().st_mode & 0o777, 0o400)
            self.assertEqual(path.stat().st_uid, os.geteuid())
            before = path.stat()
            persist_key(Path(directory), "a" * 32, expected_uid=os.geteuid())
            self.assertEqual(path.stat().st_ino, before.st_ino)
            self.assertEqual(path.stat().st_mtime_ns, before.st_mtime_ns)
            with self.assertRaisesRegex(ValueError, "credential mismatch"):
                persist_key(Path(directory), "b" * 32, expected_uid=os.geteuid())
            self.assertEqual(path.read_text(), "a" * 32 + "\n")
            self.assertEqual(sorted(p.name for p in Path(directory).iterdir()), ["api-key"])


class DockerBoundaryTests(unittest.TestCase):
    def test_check_exchange_has_no_key_and_injects_read_only_mode(self):
        from unittest.mock import Mock
        from provision import fetch_bot
        payload = dict(status='checked', stage='complete', realm='', site='https://chat.mmjo.com',
                       bot_email='inigo@mmjo.com', owner_email='admin@mmjo.com',
                       user_id=None, bot_status='absent', name_status='available',
                       migration_status='required', legacy_user_id=9, archive_email='inigo-retired@mmjo.com')
        runner = Mock(return_value=subprocess.CompletedProcess([], 0, json.dumps(payload), 'private'))
        metadata, key = fetch_bot(check=True, runner=runner)
        self.assertEqual(metadata, payload)
        self.assertIsNone(key)
        self.assertIn('CHECK_ONLY = True', runner.call_args.kwargs['input'])
        for field, value in [('legacy_user_id', 10), ('legacy_user_id', True),
                             ('archive_email', 'other@mmjo.com'), ('migration_status', 'secret'),
                             ('legacy_status', 'secret'),
                             ('stage', 'secret'), ('api_key', 'a' * 32)]:
            runner.return_value = subprocess.CompletedProcess([], 0, json.dumps(dict(payload, **{field:value})), '')
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'transport:invalid_response'):
                fetch_bot(check=True, runner=runner)
        for migration, bot_status, user_id, name_status in [
                ('already_archived', 'absent', None, 'available'),
                ('already_archived', 'existing', 44, 'existing')]:
            candidate = dict(payload, migration_status=migration, bot_status=bot_status,
                             user_id=user_id, name_status=name_status)
            runner.return_value = subprocess.CompletedProcess([], 0, json.dumps(candidate), '')
            self.assertEqual(fetch_bot(check=True, runner=runner), (candidate, None))
        for migration, bot_status, user_id, name_status in [
                ('required', 'existing', 44, 'existing'),
                ('already_archived', 'existing', 9, 'existing'),
                ('already_archived', 'existing', True, 'existing'),
                ('already_archived', 'absent', 44, 'available'),
                ('already_archived', 'existing', 44, 'available')]:
            candidate = dict(payload, migration_status=migration, bot_status=bot_status,
                             user_id=user_id, name_status=name_status)
            runner.return_value = subprocess.CompletedProcess([], 0, json.dumps(candidate), '')
            with self.assertRaisesRegex(ValueError, 'transport:invalid_response'):
                fetch_bot(check=True, runner=runner)

    def test_allowlisted_remote_stage_category_survives_without_exception_text(self):
        from unittest.mock import Mock
        from provision import fetch_bot
        for stage, category in [('owner', 'identity_mismatch'), ('permissions', 'permission_denied'),
                                ('name', 'name_conflict'), ('schema', 'incompatible_api')]:
            runner = Mock(return_value=subprocess.CompletedProcess([], 0, json.dumps(
                dict(status='error', stage=stage, category=category)), 'sensitive traceback'))
            with self.subTest(stage=stage), self.assertRaisesRegex(ValueError, stage + ':' + category):
                fetch_bot(check=True, runner=runner)
        runner.return_value = subprocess.CompletedProcess([], 0, json.dumps(
            dict(status='error', stage='a' * 32, category='private')), '')
        with self.assertRaisesRegex(ValueError, 'transport:invalid_response'):
            fetch_bot(check=True, runner=runner)

    def test_obsolete_retirement_diagnostics_are_not_accepted(self):
        from unittest.mock import Mock
        from provision import fetch_bot
        for stage, category in [('legacy', 'dependent_accounts'), ('retire', 'action_failed')]:
            runner = Mock(return_value=subprocess.CompletedProcess([], 0, json.dumps(
                dict(status='error', stage=stage, category=category)), ''))
            with self.subTest(stage=stage), self.assertRaisesRegex(ValueError, 'transport:invalid_response'):
                fetch_bot(check=True, runner=runner)

    def test_cli_check_never_calls_mutating_or_credential_paths(self):
        import contextlib
        import io
        from unittest.mock import patch
        import provision
        output = io.StringIO()
        with patch.object(sys, 'argv', ['inigo-zulip-provision', '--check']), \
             patch.object(provision.os, 'geteuid', return_value=0), \
             patch.object(provision, 'fetch_bot', return_value=({'status': 'checked'}, None)) as fetch, \
             patch.object(provision, 'run_provision', side_effect=AssertionError('must not mutate')), \
             patch.object(provision, 'read_existing_key', side_effect=AssertionError('must not read key')), \
             contextlib.redirect_stdout(output):
            self.assertEqual(provision.main(), 0)
        fetch.assert_called_once_with(check=True)
        self.assertEqual(json.loads(output.getvalue()), {'status': 'checked'})

    def test_docker_failures_and_untrusted_output_are_redacted(self):
        from unittest.mock import Mock
        from provision import fetch_bot
        secret = "a" * 32
        valid = {"status": "existing", "realm": "", "site": "https://chat.mmjo.com",
                 "bot_email": "inigo@mmjo.com", "user_id": 44,
                 "owner_email": "admin@mmjo.com", "api_key": secret}
        responses = [(1, json.dumps(valid)), (0, "unexpected " + secret),
                     (0, json.dumps({"error": secret})), (0, "[]")]
        for name, bad in (("realm", "other"), ("site", "https://evil.example"),
                          ("bot_email", "someone@example.com"), ("owner_email", "x@example.com"),
                          ("status", secret), ("user_id", True), ("user_id", 9), ("api_key", "invalid")):
            responses.append((0, json.dumps(dict(valid, **{name: bad}))))
        responses.append((0, json.dumps(dict(valid, unexpected_secret=secret))))
        for status, output in responses:
            with self.subTest(status=status, output=output):
                runner = Mock(return_value=subprocess.CompletedProcess([], status, output, secret))
                with self.assertRaises(ValueError) as caught:
                    fetch_bot(runner=runner)
                self.assertNotIn(secret, str(caught.exception))
        for exception in (subprocess.TimeoutExpired(["docker"], 180, output=secret),
                          OSError(secret)):
            with self.subTest(exception=type(exception).__name__):
                with self.assertRaises(ValueError) as caught:
                    fetch_bot(runner=Mock(side_effect=exception))
                self.assertNotIn(secret, str(caught.exception))

    def test_compose_exchange_keeps_key_off_metadata_and_uses_stdin(self):
        from unittest.mock import Mock
        from provision import fetch_bot
        import ast

        payload = {"status": "created", "realm": "", "site": "https://chat.mmjo.com",
                   "bot_email": "inigo@mmjo.com", "user_id": 44,
                   "owner_email": "admin@mmjo.com", "api_key": "a" * 32}
        runner = Mock(return_value=subprocess.CompletedProcess([], 0, json.dumps(payload), "ignored"))
        metadata, key = fetch_bot(runner=runner)
        self.assertEqual(key, "a" * 32)
        self.assertEqual(metadata, {k: v for k, v in payload.items() if k != "api_key"})
        self.assertNotIn(key, json.dumps(metadata))
        args, kwargs = runner.call_args
        command = args[0]
        self.assertEqual(command[1:11], ["compose", "--project-name", "zulip", "-f",
                        "/etc/zulip/compose.yaml", "exec", "-T", "--user", "root", "zulip"])
        self.assertEqual(command[11:15], ["su", "zulip", "-c", command[14]])
        self.assertIn("/home/zulip/deployments/current/manage.py shell", command[14])
        self.assertIn("--verbosity 0", command[14])
        self.assertTrue(kwargs["capture_output"])
        self.assertTrue(kwargs["text"])
        ast.parse(kwargs["input"])
        self.assertIn("do_create_user(", kwargs["input"])
        self.assertIn("notify_created_bot(bot)", kwargs["input"])
        self.assertNotIn(key, str(command))


class OrchestrationTests(unittest.TestCase):
    def test_unsafe_local_file_fails_before_docker(self):
        from unittest.mock import Mock
        from provision import run_provision
        import tempfile
        for kind in ("symlink", "hardlink", "fifo", "public", "bad-format", "directory"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                directory = Path(directory)
                directory.chmod(0o700)
                target = directory / "api-key"
                unrelated = directory / "unrelated"
                unrelated.write_text("not an API credential")
                if kind == "symlink":
                    target.symlink_to(unrelated)
                elif kind == "hardlink":
                    os.link(unrelated, target)
                    target.chmod(0o400)
                elif kind == "fifo":
                    os.mkfifo(target, 0o400)
                elif kind == "directory":
                    target.mkdir()
                else:
                    target.write_text("a" * 32 + "\n" if kind == "public" else "invalid\n")
                    target.chmod(0o644 if kind == "public" else 0o400)
                runner = Mock(side_effect=AssertionError("Docker must not run"))
                with self.assertRaises((ValueError, OSError)):
                    run_provision(directory, expected_uid=os.geteuid(), runner=runner)
                runner.assert_not_called()
                self.assertEqual(unrelated.read_text(), "not an API credential")

    def test_locked_or_unsafe_directory_fails_before_docker(self):
        from unittest.mock import Mock
        from provision import run_provision
        import tempfile
        import fcntl
        for kind in ("locked", "public-directory", "symlink-directory", "wrong-owner"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as parent:
                directory = Path(parent) / "state"
                directory.mkdir()
                directory.chmod(0o700)
                uid = os.geteuid()
                runner = Mock(side_effect=AssertionError("Docker must not run"))
                if kind == "public-directory":
                    directory.chmod(0o755)
                elif kind == "symlink-directory":
                    link = Path(parent) / "link"
                    link.symlink_to(directory, target_is_directory=True)
                    directory = link
                elif kind == "wrong-owner":
                    uid += 1
                with open(directory / ".lock", "w") as lock:
                    os.chmod(directory / ".lock", 0o600)
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    with self.assertRaises((ValueError, OSError)):
                        run_provision(directory, expected_uid=uid, runner=runner)
                runner.assert_not_called()

    def test_docker_failure_never_publishes_a_credential(self):
        from unittest.mock import Mock
        from provision import run_provision
        import tempfile
        runner = Mock(return_value=subprocess.CompletedProcess([], 1, "secret-suppressed", "secret-suppressed"))
        with tempfile.TemporaryDirectory() as parent:
            directory = Path(parent) / "state"
            with self.assertRaises(ValueError):
                run_provision(directory, expected_uid=os.geteuid(), runner=runner)
            self.assertFalse((directory / "api-key").exists())

    def test_two_runs_reuse_credential_and_only_return_public_metadata(self):
        from unittest.mock import Mock
        from provision import run_provision
        import tempfile
        import contextlib
        import io
        payload = {"status": "created", "realm": "", "site": "https://chat.mmjo.com",
                   "bot_email": "inigo@mmjo.com", "user_id": 44,
                   "owner_email": "admin@mmjo.com", "api_key": "a" * 32}
        runner = Mock(return_value=subprocess.CompletedProcess([], 0, json.dumps(payload), ""))
        with tempfile.TemporaryDirectory() as parent:
            directory = Path(parent) / "state"
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                first = run_provision(directory, expected_uid=os.geteuid(), runner=runner)
                before = (directory / "api-key").stat()
                payload["status"] = "existing"
                runner.return_value = subprocess.CompletedProcess([], 0, json.dumps(payload), "")
                second = run_provision(directory, expected_uid=os.geteuid(), runner=runner)
            self.assertEqual(first["status"], "created")
            self.assertEqual(second["status"], "existing")
            self.assertEqual((directory / "api-key").stat().st_ino, before.st_ino)
            self.assertNotIn("a" * 32, json.dumps((first, second)))
            self.assertEqual(stdout.getvalue() + stderr.getvalue(), "")
            self.assertEqual(runner.call_count, 2)


if __name__ == "__main__":
    unittest.main()
