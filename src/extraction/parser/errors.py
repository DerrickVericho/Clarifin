"""Specific failures for untrusted packages."""


class PackageError(ValueError):
    """A package cannot be interpreted under the extraction contract."""


class ArchiveError(PackageError):
    """An archive is corrupt, unsafe, or structurally invalid."""


class UploadLimitError(ArchiveError):
    """An upload exceeds a configured resource limit."""


class MissingDEIError(ArchiveError):
    """A package does not contain its required DEI file."""


class FilingValidationError(PackageError):
    """Filing metadata or numeric content is invalid."""


class EntryPointError(PackageError):
    """Role filenames disagree or use an unverified entry point."""


class ConflictingFactError(PackageError):
    """Two occurrences of a fact disagree on their value."""


class RoleIdentityError(PackageError):
    """One role code has conflicting identities or no title."""
