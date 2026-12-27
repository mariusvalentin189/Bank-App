"""Input validation for registration, profile, and payment forms."""

import re

from .errors import ValidationError

EMAIL_PATTERN = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
PHONE_PATTERN = re.compile(r"^07\d{8}$")
CNP_PATTERN = re.compile(r"^\d{13}$")
ACCOUNT_NUMBER_PATTERN = re.compile(r"^\d{16}$")
NOTE_MAX_LENGTH = 80


def validate_name(value: str, label: str) -> str:
    text = (value or "").strip()
    if not text:
        raise ValidationError(f"Enter your {label.lower()}.")
    if len(text) < 2:
        raise ValidationError(f"{label} must have at least 2 characters.")
    if len(text) > 50:
        raise ValidationError(f"{label} is too long (50 characters at most).")
    if not all(ch.isalpha() or ch in " -'" for ch in text) or not any(ch.isalpha() for ch in text):
        raise ValidationError(f"{label} can only contain letters, spaces, hyphens, and apostrophes.")
    return text


def validate_cnp(value: str) -> str:
    text = re.sub(r"\s+", "", value or "")
    if not text:
        raise ValidationError("Enter your personal identification number (CNP).")
    if not CNP_PATTERN.match(text):
        raise ValidationError("The CNP must have exactly 13 digits.")
    return text


def validate_phone(value: str) -> str:
    text = re.sub(r"\s+", "", value or "")
    if not text:
        raise ValidationError("Enter your phone number.")
    if not PHONE_PATTERN.match(text):
        raise ValidationError("Enter a Romanian mobile number: 10 digits, starting with 07.")
    return text


def validate_email(value: str) -> str:
    text = (value or "").strip().lower()
    if not text:
        raise ValidationError("Enter your email address.")
    if len(text) > 100 or not EMAIL_PATTERN.match(text):
        raise ValidationError("Enter a valid email address, for example name@example.com.")
    return text


def validate_password(password: str, confirm_password: str | None = None) -> str:
    password = password or ""
    if not password:
        raise ValidationError("Enter a password.")
    if len(password) < 8:
        raise ValidationError("The password must have at least 8 characters.")
    if len(password) > 128:
        raise ValidationError("The password is too long (128 characters at most).")
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        raise ValidationError("The password must contain at least one letter and one digit.")
    if confirm_password is not None and password != confirm_password:
        raise ValidationError("The passwords do not match.")
    return password


def validate_note(value: str, max_length: int = NOTE_MAX_LENGTH) -> str:
    text = (value or "").strip()
    if len(text) > max_length:
        raise ValidationError(f"The note is too long ({max_length} characters at most).")
    return text


def validate_account_number(value: str) -> str:
    number = re.sub(r"\s+", "", value or "")
    if not number:
        raise ValidationError("Enter the account number of the receiver.")
    if not ACCOUNT_NUMBER_PATTERN.match(number):
        raise ValidationError("Enter a valid 16-digit account number.")
    return number
