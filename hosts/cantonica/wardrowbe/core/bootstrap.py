"""Root unit creates runtime credentials; contents must never be logged.

state.json is authoritative. Interrupted env writes are repaired from that state,
never by rotating database credentials. Directory must live below a trusted parent.
"""
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

KEYS = ("postgres_password", "secret_key", "nextauth_secret", "forward_auth_secret")


def bootstrap(directory):
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=False, exist_ok=True)
    dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.fstat(dfd).st_uid != os.geteuid():
            raise ValueError("untrusted directory owner")
        os.fchmod(dfd, 0o700)
        lock = os.open(".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
        try:
            secure_file(lock)
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                fd = os.open("state.json", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dfd)
            except FileNotFoundError:
                if (directory.parent / "postgres" / "PG_VERSION").exists() or any(
                    os.path.lexists(directory / name)
                    for name in ("postgres.env", "backend.env", "frontend.env")
                ):
                    raise ValueError("state missing; refusing credential rotation")
                state = {key: secrets.token_hex(32) for key in KEYS}
                atomic_write(dfd, "state.json", json.dumps(state, sort_keys=True) + "\n")
            else:
                with os.fdopen(fd) as stream:
                    secure_file(stream.fileno())
                    state = json.load(stream)
            if not isinstance(state, dict) or set(state) != set(KEYS) or not all(
                isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in state.values()
            ):
                raise ValueError("invalid credential state; refusing rotation")
            files = {
                "postgres.env": {"POSTGRES_PASSWORD": state["postgres_password"]},
                "backend.env": {
                    "DATABASE_URL": "postgresql+asyncpg://wardrobe:" + state["postgres_password"] + "@wardrowbe-postgres:5432/wardrobe",
                    "SECRET_KEY": state["secret_key"],
                    "FORWARD_AUTH_SECRET": state["forward_auth_secret"],
                },
                "frontend.env": {
                    "NEXTAUTH_SECRET": state["nextauth_secret"],
                    "FORWARD_AUTH_SECRET": state["forward_auth_secret"],
                },
            }
            for name, values in files.items():
                atomic_write(dfd, name, "".join(f"{k}={v}\n" for k, v in values.items()))
        finally:
            os.close(lock)
    finally:
        os.close(dfd)


def secure_file(fd):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1:
        raise ValueError("untrusted credential file")
    os.fchmod(fd, 0o600)


def atomic_write(dfd, name, text):
    # Never follow an existing destination (including a symlink).
    tmp = ".pending-" + secrets.token_hex(12)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
        os.fsync(dfd)
    finally:
        try:
            os.unlink(tmp, dir_fd=dfd)
        except FileNotFoundError:
            pass


if __name__ == "__main__":
    try:
        bootstrap(sys.argv[1])
    except Exception:
        # Parsers and OS exceptions may include confidential input; do not echo them.
        sys.exit("Wardrowbe credential bootstrap failed; inspect state permissions/integrity locally")
