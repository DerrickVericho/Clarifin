"""Shared declarative registry for database table mappings."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Register mapped tables across project domains."""
