import unittest
from decimal import Decimal

from Core import validators
from Core.errors import ValidationError
from Core.models import Transaction, deposit_interest_cents
from Core.money import cents, format_money, from_cents, parse_amount
from Core.products import DEPOSIT_PRODUCTS, product_for
from Core.security import (
    generate_account_number,
    hash_password,
    hash_recovery_code,
    verify_password,
)


class MoneyTests(unittest.TestCase):
    def test_cents_and_from_cents_round_trip(self):
        self.assertEqual(cents(Decimal("12.34")), 1234)
        self.assertEqual(from_cents(1234), Decimal("12.34"))
        self.assertEqual(cents(Decimal("0.005")), 1)

    def test_format_money(self):
        self.assertEqual(format_money(0), "0.00 RON")
        self.assertEqual(format_money(123456), "1,234.56 RON")
        self.assertEqual(format_money(-5000), "-50.00 RON")
        self.assertEqual(format_money(5000, sign=True), "+50.00 RON")
        self.assertEqual(format_money(-5000, sign=True), "-50.00 RON")
        self.assertEqual(format_money(2015, currency="EUR"), "20.15 EUR")
        self.assertEqual(format_money(-1075, sign=True, currency="USD"), "-10.75 USD")

    def test_parse_amount_accepts_common_formats(self):
        self.assertEqual(parse_amount("250"), Decimal("250.00"))
        self.assertEqual(parse_amount(" 250,5 "), Decimal("250.50"))
        self.assertEqual(parse_amount("1,000.50"), Decimal("1000.50"))
        self.assertEqual(parse_amount("1 000"), Decimal("1000.00"))
        self.assertEqual(parse_amount(Decimal("12.30")), Decimal("12.30"))

    def test_parse_amount_rejects_bad_values(self):
        for bad in ("", "abc", "-5", "1.234", "0", "NaN", "Infinity"):
            with self.assertRaises(ValidationError, msg=bad):
                parse_amount(bad)

    def test_parse_amount_limits(self):
        with self.assertRaises(ValidationError):
            parse_amount("99.99", minimum=Decimal("100"))
        self.assertEqual(parse_amount("100", minimum=Decimal("100")), Decimal("100.00"))
        with self.assertRaises(ValidationError):
            parse_amount("1000000.01")
        with self.assertRaises(ValidationError):
            parse_amount(None)
        with self.assertRaises(ValidationError) as error:
            parse_amount("50", minimum=Decimal("100"))
        self.assertNotIn("RON", str(error.exception))
        self.assertEqual(parse_amount("0", minimum=Decimal("0")), Decimal("0.00"))


class ValidatorTests(unittest.TestCase):
    def test_names(self):
        self.assertEqual(validators.validate_name("  Ana-Maria ", "First name"), "Ana-Maria")
        self.assertEqual(validators.validate_name("O'Connor", "Last name"), "O'Connor")
        for bad in ("", "A", "123", "Ana2", "Ana <script>"):
            with self.assertRaises(ValidationError, msg=bad):
                validators.validate_name(bad, "First name")

    def test_cnp(self):
        self.assertEqual(validators.validate_cnp(" 1234567890123 "), "1234567890123")
        for bad in ("", "123", "12345678901234", "12345678901ab"):
            with self.assertRaises(ValidationError, msg=bad):
                validators.validate_cnp(bad)

    def test_phone(self):
        self.assertEqual(validators.validate_phone("0712345678"), "0712345678")
        for bad in ("", "071234567", "0812345678", "07123456789", "071234567a"):
            with self.assertRaises(ValidationError, msg=bad):
                validators.validate_phone(bad)

    def test_email(self):
        self.assertEqual(validators.validate_email("  Ana.Smith@Example.COM "), "ana.smith@example.com")
        for bad in ("", "ana", "ana@", "ana@example", "ana@example.c", "a b@example.com"):
            with self.assertRaises(ValidationError, msg=bad):
                validators.validate_email(bad)

    def test_password(self):
        self.assertEqual(validators.validate_password("secret12", "secret12"), "secret12")
        cases = [
            ("", ""),
            ("short1", "short1"),
            ("onlyletters", "onlyletters"),
            ("12345678", "12345678"),
            ("secret12", "secret13"),
            ("a1" * 70, "a1" * 70),
        ]
        for password, confirm in cases:
            with self.assertRaises(ValidationError, msg=password):
                validators.validate_password(password, confirm)

    def test_note(self):
        self.assertEqual(validators.validate_note("  rent  "), "rent")
        self.assertEqual(validators.validate_note(""), "")
        with self.assertRaises(ValidationError):
            validators.validate_note("x" * 81)

    def test_account_number(self):
        self.assertEqual(validators.validate_account_number("4012 3456 7890 1234"), "4012345678901234")
        for bad in ("", "1234", "40123456789012345", "401234567890123a"):
            with self.assertRaises(ValidationError, msg=bad):
                validators.validate_account_number(bad)


class SecurityTests(unittest.TestCase):
    def test_hash_and_verify(self):
        stored = hash_password("secret12")
        self.assertNotIn("secret12", stored)
        self.assertTrue(stored.startswith("pbkdf2_sha256$"))
        self.assertTrue(verify_password("secret12", stored))
        self.assertFalse(verify_password("secret13", stored))

    def test_hash_uses_random_salt(self):
        self.assertNotEqual(hash_password("secret12"), hash_password("secret12"))

    def test_verify_rejects_malformed_hash(self):
        for bad in ("", "plain", "md5$1$aa$bb", "pbkdf2_sha256$x$zz$yy", None):
            self.assertFalse(verify_password("secret12", bad))

    def test_recovery_code_hash(self):
        first = hash_recovery_code("abc123")
        self.assertEqual(first, hash_recovery_code("abc123"))
        self.assertNotEqual(first, hash_recovery_code("abc124"))
        self.assertEqual(len(first), 64)
        self.assertNotIn("abc123", first)

    def test_generate_account_number(self):
        existing = {"40" + "0" * 14}
        number = generate_account_number(existing)
        self.assertEqual(len(number), 16)
        self.assertTrue(number.isdigit())
        self.assertTrue(number.startswith("40"))
        self.assertNotIn(number, existing)


class ProductTests(unittest.TestCase):
    def test_interest_rounding(self):
        self.assertEqual(deposit_interest_cents(100000, Decimal("5.00"), 12), 5000)
        self.assertEqual(deposit_interest_cents(100000, Decimal("2.75"), 3), 688)
        self.assertEqual(deposit_interest_cents(100000, Decimal("3.75"), 6), 1875)
        self.assertEqual(deposit_interest_cents(10000, Decimal("5.00"), 12), 500)

    def test_product_lookup(self):
        self.assertEqual(product_for(12).months, 12)
        self.assertEqual(product_for(1).label, "1 month")
        self.assertEqual(product_for(12).label, "12 months")
        self.assertEqual(product_for("6").months, 6)
        self.assertEqual(product_for(9).months, 9)
        self.assertEqual(product_for(24).months, 24)
        for bad in (0, 5, 11, "abc", None):
            with self.assertRaises(ValidationError):
                product_for(bad)

    def test_products_have_valid_terms(self):
        self.assertEqual([p.months for p in DEPOSIT_PRODUCTS], [1, 3, 6, 9, 12, 18, 24])
        self.assertTrue(all(p.annual_rate > 0 for p in DEPOSIT_PRODUCTS))
        self.assertEqual(product_for(18).minimum_cents, 50000)
        self.assertEqual(product_for(24).minimum_cents, 100000)


class TransactionModelTests(unittest.TestCase):
    def test_transaction_formats_in_its_currency(self):
        tx = Transaction(
            id=1, account_id=2, kind="transfer_in", amount_cents=2015,
            description="Transfer", balance_after_cents=12015, created_at="2026-12-27T10:00:00",
            currency="EUR",
        )
        self.assertEqual(tx.formatted_amount, "+20.15 EUR")
        self.assertEqual(tx.formatted_balance, "120.15 EUR")


if __name__ == "__main__":
    unittest.main()
