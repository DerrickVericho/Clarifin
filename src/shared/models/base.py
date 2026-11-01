"""Shared declarative registry for database table mappings."""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# PostgreSQL's own default names, so mapped names match the live database. CHECK
# constraints and indexes are named explicitly where they are declared.
NAMING_CONVENTION = {
    "pk": "%(table_name)s_pkey",
    "uq": "%(table_name)s_%(column_0_N_name)s_key",
    "fk": "%(table_name)s_%(column_0_N_name)s_fkey",
}


class Base(DeclarativeBase):
    """Register mapped tables across project domains."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
