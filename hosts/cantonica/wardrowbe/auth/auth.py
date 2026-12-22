"""Local password provisioning and runtime configuration; never log secrets."""
import argparse
import fcntl
import getpass
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import stat
import sys
from contextlib import contextmanager
from argon2 import PasswordHasher, Type, extract_parameters
from argon2.exceptions import VerifyMismatchError

SECRET_NAMES = ('jwt', 'storage', 'session')
USER = 'angela'
DEFAULT_SECRETS = Path('/var/lib/wardrowbe/auth')
DEFAULT_USERS = Path('/var/lib/authelia-wardrowbe')


def directory(path, owner=None):
    path = Path(path)
    path.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    info = os.fstat(fd)
    if info.st_uid not in (os.geteuid(), owner):
        os.close(fd)
        raise ValueError('untrusted directory owner')
    os.fchmod(fd, 0o700)
    return fd


def read_private(dfd, name, owner=None):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dfd)
    with os.fdopen(fd) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid not in (os.geteuid(), owner):
            raise ValueError('untrusted private file')
        os.fchmod(stream.fileno(), 0o600)
        return stream.read()


def write_private(dfd, name, text, owner=None):
    # Never overwrite symlink/special/hardlinked destinations.
    try:
        read_private(dfd, name, owner)
    except FileNotFoundError:
        pass
    temp = '.pending-' + secrets.token_hex(12)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(text)
            if owner is not None:
                os.fchown(stream.fileno(), owner, -1)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
        os.fsync(dfd)
    finally:
        try:
            os.unlink(temp, dir_fd=dfd)
        except FileNotFoundError:
            pass


@contextmanager
def locked(path, owner=None):
    dfd = directory(path, owner)
    fd = os.open('.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid():
            raise ValueError('untrusted lock')
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield dfd
    finally:
        os.close(fd)
        os.close(dfd)


def user_database(dfd, owner=None):
    return validate_users(json.loads(read_private(dfd, 'users.yml', owner)))


def validate_users(data):
    if not isinstance(data, dict) or set(data) != {'users'} or not isinstance(data['users'], dict) or not data['users']:
        raise ValueError('invalid user database')
    emails = set()
    for username, user in data['users'].items():
        validate_username(username)
        if not isinstance(user, dict):
            raise ValueError('invalid user metadata')
        email = user.get('email')
        name = user.get('displayname')
        groups = user.get('groups')
        if (not isinstance(email, str) or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email)
                or email.casefold() in emails or not isinstance(name, str) or not name.strip()
                or any(ord(c) < 32 for c in name) or not isinstance(groups, list)
                or 'wardrowbe' not in groups or not all(isinstance(g, str) for g in groups)):
            raise ValueError('invalid user metadata')
        emails.add(email.casefold())
        if extract_parameters(user['password']).type != Type.ID:
            raise ValueError('password must be Argon2id')
    return data


def validate_username(username):
    if not isinstance(username, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', username):
        raise ValueError('invalid username')


def new_user(username, password):
    validate_username(username)
    return {'displayname': username.replace('-', ' ').replace('_', ' ').title(),
            'email': username + '@cantonica.home.arpa', 'groups': ['wardrowbe'],
            'password': PasswordHasher().hash(password)}


def bootstrap(secret_path, user_path, owner=None):
    with locked(secret_path) as sfd:
        names = set(os.listdir(sfd))
        found = set(SECRET_NAMES) & names
        if found and found != set(SECRET_NAMES):
            raise ValueError('incomplete secrets; refusing rotation')
        if not found:
            if 'initialized' in names or os.path.lexists(Path(user_path) / 'users.yml'):
                raise ValueError('lost secrets; refusing rotation')
            for name in SECRET_NAMES:
                write_private(sfd, name, secrets.token_hex(32) + '\n')
        for name in SECRET_NAMES:
            if not re.fullmatch('[0-9a-f]{64}\\n?', read_private(sfd, name)):
                raise ValueError('corrupt secret; refusing rotation')
        ufd = directory(user_path, owner)
        try:
            try:
                user_database(ufd, owner)
            except FileNotFoundError:
                if 'initialized' in names:
                    raise ValueError('lost users; refusing password reset') from None
                # No usable default password: this random value is discarded.
                data = {'users': {USER: new_user(USER, secrets.token_urlsafe(64))}}
                write_private(ufd, 'users.yml', json.dumps(data) + '\n', owner)
            if owner is not None:
                os.fchown(ufd, owner, -1)
        finally:
            os.close(ufd)
        write_private(sfd, 'initialized', '1\n')


def set_password(secret_path, user_path, password, owner=None, *, username=USER, create=False):
    validate_username(username)
    if len(password) < 12 or '\x00' in password:
        raise ValueError('password must have at least 12 characters')
    with locked(secret_path):
        ufd = directory(user_path, owner)
        try:
            data = user_database(ufd, owner)
            if create:
                if username in data['users']:
                    raise ValueError('account already exists')
                data['users'][username] = new_user(username, password)
            else:
                if username not in data['users']:
                    raise ValueError('unknown account; explicit creation required')
                data['users'][username]['password'] = PasswordHasher().hash(password)
            validate_users(data)
            write_private(ufd, 'users.yml', json.dumps(data) + '\n', owner)
        finally:
            os.close(ufd)


def password_prompt(secret_path, user_path, owner=None, *, username=USER, create=False):
    validate_username(username)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError('real terminal required')
    password = getpass.getpass('New Wardrobe password for ' + username + ' (at least 12 characters): ')
    if password != getpass.getpass('Confirm password: '):
        raise ValueError('passwords did not match')
    set_password(secret_path, user_path, password, owner, username=username, create=create)
    print('Wardrobe password updated.')


def render_header(state_path, runtime_path):
    state_path = Path(state_path)
    dfd = os.open(state_path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        data = json.loads(read_private(dfd, state_path.name))
    finally:
        os.close(dfd)
    value = data['forward_auth_secret']
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('invalid forward auth secret')
    with locked(runtime_path) as out:
        write_private(out, 'forward-header.conf', 'proxy_set_header X-Forward-Auth-Secret "' + value + '";\n')


def main():
    parser = argparse.ArgumentParser(description='Wardrowbe local authentication administration')
    parser.add_argument('action', choices=['bootstrap', 'password', 'render-header'])
    parser.add_argument('username', nargs='?', default=USER)
    parser.add_argument('--add', action='store_true', help='Explicitly create an additional account')
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise ValueError('run as root')
    if args.action == 'bootstrap':
        bootstrap(DEFAULT_SECRETS, DEFAULT_USERS, pwd.getpwnam('authelia-wardrowbe').pw_uid)
    elif args.action == 'password':
        password_prompt(DEFAULT_SECRETS, DEFAULT_USERS, pwd.getpwnam('authelia-wardrowbe').pw_uid,
                        username=args.username, create=args.add)
    else:
        render_header('/var/lib/wardrowbe/secrets/state.json', '/run/wardrowbe-nginx')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        sys.exit('Wardrowbe authentication setup failed; inspect local permissions/integrity (no secrets logged)')
