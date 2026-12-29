# SPDX-License-Identifier: AGPL-3.0-only
"""Database errors without the values they quote."""

from sqlalchemy.exc import SQLAlchemyError, StatementError


def without_parameters(exc: Exception) -> Exception:
    """The error as a run's row and the log may carry it.

    A database error quotes its statement's parameters, and PostgreSQL the refused row: private
    research. Its stand-in keeps the kind of error and the traceback. Others stay as they are.
    """
    if not isinstance(exc, SQLAlchemyError):
        return exc
    kind = type(exc).__name__
    if isinstance(exc, StatementError):
        kind += f" ({type(exc.orig).__name__})"
    return RuntimeError(f"database error: {kind}").with_traceback(exc.__traceback__)
