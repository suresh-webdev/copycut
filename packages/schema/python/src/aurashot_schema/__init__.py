"""AuraShot project schema: generated Pydantic models + validation."""

from .models import Project
from .validate import (
    Issue,
    ProjectValidationError,
    check_project,
    load_schema,
    validate_project,
)

SCHEMA_VERSION = "1.0"

__all__ = [
    "SCHEMA_VERSION",
    "Issue",
    "Project",
    "ProjectValidationError",
    "check_project",
    "load_schema",
    "validate_project",
]
