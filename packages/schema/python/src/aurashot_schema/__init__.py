"""AuraShot project schema: generated Pydantic models + validation."""

from .models import Project
from .operations import (
    OPERATIONS,
    OperationError,
    apply_operation,
    refresh_upscale_warnings,
    upscale_factor,
)
from .validate import (
    Issue,
    ProjectValidationError,
    check_project,
    load_schema,
    validate_project,
)

SCHEMA_VERSION = "1.0"

__all__ = [
    "OPERATIONS",
    "SCHEMA_VERSION",
    "Issue",
    "OperationError",
    "Project",
    "ProjectValidationError",
    "apply_operation",
    "check_project",
    "load_schema",
    "refresh_upscale_warnings",
    "upscale_factor",
    "validate_project",
]
