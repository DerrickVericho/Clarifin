"""Create, revoke and list API keys from a terminal: `python -m auth.cli --help`."""

import argparse
import asyncio
import sys
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from auth.records import AccessRole
from auth.services import ApiKeyService
from shared.config.db import create_database_engine
from shared.config.settings import DatabaseSettings
from shared.exceptions.errors import AppException


def build_parser() -> argparse.ArgumentParser:
    """Describe the create, revoke and list commands."""
    parser = argparse.ArgumentParser(prog="python -m auth.cli")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create", help="issue a key and print it once")
    create.add_argument("name", help="who holds the key, e.g. agent-upload")
    create.add_argument(
        "--role", choices=[role.value for role in AccessRole], required=True
    )

    revoke = commands.add_parser("revoke", help="stop a key from authenticating")
    revoke.add_argument("name")

    commands.add_parser("list", help="show every key without its secret")
    return parser


async def execute(
    arguments: argparse.Namespace, sessions: async_sessionmaker[AsyncSession]
) -> str:
    """Execute one parsed command and return what it prints."""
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


async def run(arguments: argparse.Namespace, settings: DatabaseSettings) -> str:
    """Open the configured database for one command and close it afterwards."""
    engine = await create_database_engine(settings)

    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        return await execute(arguments, sessions)
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return a process exit code."""
    arguments = build_parser().parse_args(argv)

    try:
        output = asyncio.run(run(arguments, DatabaseSettings()))
    except AppException as failure:
        print(f"error: {failure}", file=sys.stderr)
        return 1

    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
