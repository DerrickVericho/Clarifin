"""Manage API keys and Google sign-in users from a terminal.

Run `python -m auth.cli --help`.
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from auth.records import AccessRole
from auth.services import ApiKeyService, UserService
from shared.config.db import DatabaseSettings, create_database_engine
from shared.config.settings import RedisSettings
from shared.exceptions.errors import AppException
from shared.resources import create_redis_client

ROLE_CHOICES = [role.value for role in AccessRole]


def build_parser() -> argparse.ArgumentParser:
    """Describe the API key commands and the `user` commands."""
    parser = argparse.ArgumentParser(prog="python -m auth.cli")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create", help="issue a key and print it once")
    create.add_argument("name", help="who holds the key, e.g. agent-upload")
    create.add_argument("--role", choices=ROLE_CHOICES, required=True)

    revoke = commands.add_parser("revoke", help="stop a key from authenticating")
    revoke.add_argument("name")

    commands.add_parser("list", help="show every key without its secret")

    user = commands.add_parser("user", help="manage who may sign in with Google")
    user_commands = user.add_subparsers(dest="user_command", required=True)

    add = user_commands.add_parser(
        "add", help="register an email with a role before its first login"
    )
    add.add_argument("email")
    add.add_argument("--role", choices=ROLE_CHOICES, required=True)

    role = user_commands.add_parser(
        "role", help="change a user's role and end their active sessions"
    )
    role.add_argument("email")
    role.add_argument("--role", choices=ROLE_CHOICES, required=True)

    disable = user_commands.add_parser(
        "disable", help="block sign-in and end the user's active sessions"
    )
    disable.add_argument("email")

    user_commands.add_parser("list", help="show every user")
    return parser


async def execute(
    arguments: argparse.Namespace,
    sessions: async_sessionmaker[AsyncSession],
    redis: Redis,
) -> str:
    """Execute one parsed command and return what it prints."""
    if arguments.command == "user":
        return await _execute_user(arguments, UserService(sessions, redis))

    service = ApiKeyService(sessions)

    if arguments.command == "create":
        secret = await service.issue_key(arguments.name, AccessRole(arguments.role))
        return (
            f"Created {arguments.name} ({arguments.role}).\n"
            f"API key, shown only now: {secret}"
        )

    if arguments.command == "revoke":
        await service.revoke_key(arguments.name)
        return f"Revoked {arguments.name}."

    rows = [
        f"{key.name}\t{key.role}\t{key.created_at:%Y-%m-%d %H:%M}\t"
        + (f"revoked {key.revoked_at:%Y-%m-%d %H:%M}" if key.revoked_at else "active")
        for key in await service.list_keys()
    ]
    return "\n".join(rows) or "No API keys."


async def run(
    arguments: argparse.Namespace, database: DatabaseSettings, redis: RedisSettings
) -> str:
    """Open the configured database and Redis for one command and close them after."""
    engine = await create_database_engine(database)
    client = create_redis_client(redis)

    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        return await execute(arguments, sessions, client)
    finally:
        await client.aclose()
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return a process exit code."""
    arguments = build_parser().parse_args(argv)

    try:
        output = asyncio.run(run(arguments, DatabaseSettings(), RedisSettings()))
    except AppException as failure:
        print(f"error: {failure}", file=sys.stderr)
        return 1

    print(output)
    return 0


async def _execute_user(arguments: argparse.Namespace, service: UserService) -> str:
    """Execute one `user` subcommand and return what it prints."""
    if arguments.user_command == "add":
        email = await service.add_user(arguments.email, AccessRole(arguments.role))
        return f"Added {email} ({arguments.role})."

    if arguments.user_command == "role":
        ended = await service.set_role(arguments.email, AccessRole(arguments.role))
        return (
            f"{arguments.email} is now {arguments.role}; ended {ended} active "
            "session(s). They get the new role at their next sign-in."
        )

    if arguments.user_command == "disable":
        ended = await service.disable_user(arguments.email)
        return f"Disabled {arguments.email}; ended {ended} active session(s)."

    rows = [
        f"{user.email}\t{user.role}\t{user.created_at:%Y-%m-%d %H:%M}\t"
        + (
            f"disabled {user.disabled_at:%Y-%m-%d %H:%M}"
            if user.disabled_at
            else ("linked" if user.google_sub else "never signed in")
        )
        for user in await service.list_users()
    ]
    return "\n".join(rows) or "No users."


if __name__ == "__main__":
    sys.exit(main())
