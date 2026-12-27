"""Errors that the banking logic raises on purpose.

The user interface catches BankError and shows its message to the user.
"""


class BankError(Exception):
    """Base class for all expected bank errors."""


class ValidationError(BankError):
    """The user typed something that is not valid."""


class AuthenticationError(BankError):
    """Login failed."""


class InsufficientFundsError(BankError):
    """The account does not have enough money for the operation."""


class NotFoundError(BankError):
    """The requested user, account, or deposit does not exist."""
