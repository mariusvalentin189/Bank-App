import io
import json
import smtplib
import unittest
from decimal import Decimal
from unittest import mock

from Core import validators
from Core.email_delivery import (
    EmailSettings,
    build_recovery_email,
    email_settings_from_env,
    send_recovery_code,
)
from Core.errors import ValidationError
from Core.exchange_rates import fetch_live_rates, pair_rate
from Core.models import Account, MonthlySummaryRow, Transaction, deposit_interest_cents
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


class AccountModelTests(unittest.TestCase):
    def test_interest_rate_labels(self):
        current = Account(
            id=1, user_id=1, account_number="40" + "0" * 14, account_type="Current",
            currency="RON", balance_cents=0, created_at="2026-12-27T10:00:00",
            last_interest_date="2026-12-27",
        )
        savings = Account(
            id=2, user_id=1, account_number="40" + "1" * 14, account_type="Savings",
            currency="EUR", balance_cents=0, created_at="2026-12-27T10:00:00",
        )
        self.assertEqual(current.interest_rate, Decimal("0.50"))
        self.assertEqual(current.formatted_interest_rate, "0.50%")
        self.assertEqual(savings.interest_rate, Decimal("2.00"))
        self.assertEqual(savings.formatted_interest_rate, "2.00%")


class MonthlySummaryRowTests(unittest.TestCase):
    def test_formatting(self):
        row = MonthlySummaryRow(currency="EUR", money_in_cents=8000, money_out_cents=2000, count=2)
        self.assertEqual(row.net_cents, 6000)
        self.assertEqual(row.formatted_in, "80.00 EUR")
        self.assertEqual(row.formatted_out, "-20.00 EUR")
        self.assertEqual(row.formatted_net, "60.00 EUR")

        zero = MonthlySummaryRow(currency="RON", money_in_cents=0, money_out_cents=0, count=0)
        self.assertEqual(zero.formatted_in, "0.00 RON")
        self.assertEqual(zero.formatted_out, "0.00 RON")
        self.assertEqual(zero.formatted_net, "0.00 RON")

        negative = MonthlySummaryRow(currency="RON", money_in_cents=100, money_out_cents=500, count=2)
        self.assertEqual(negative.formatted_net, "-4.00 RON")


class FakeRateResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class ExchangeRateServiceTests(unittest.TestCase):
    def test_pair_rate(self):
        per_ron = {"RON": Decimal("1"), "EUR": Decimal("0.2"), "USD": Decimal("0.25")}
        self.assertEqual(pair_rate(per_ron, "RON", "EUR"), Decimal("0.200000"))
        self.assertEqual(pair_rate(per_ron, "EUR", "RON"), Decimal("5.000000"))
        self.assertEqual(pair_rate(per_ron, "EUR", "USD"), Decimal("1.250000"))
        self.assertEqual(pair_rate(per_ron, "EUR", "EUR"), Decimal("1"))

    def test_fetch_live_rates_parses_the_reply(self):
        payload = {
            "amount": 1.0, "base": "RON", "date": "2026-12-28",
            "rates": {"EUR": 0.18696, "USD": 0.19962},
        }
        response = FakeRateResponse(json.dumps(payload).encode("utf-8"))
        with mock.patch("Core.exchange_rates.urlopen", return_value=response) as fake:
            per_ron, rate_date = fetch_live_rates("https://example.test/rates")
        self.assertEqual(rate_date, "2026-12-28")
        self.assertEqual(per_ron["RON"], Decimal("1"))
        self.assertEqual(per_ron["EUR"], Decimal("0.18696"))
        self.assertEqual(per_ron["USD"], Decimal("0.19962"))
        request = fake.call_args.args[0]
        self.assertEqual(request.full_url, "https://example.test/rates")

    def test_fetch_live_rates_rejects_bad_replies(self):
        replies = (
            {"rates": {"EUR": 0.18}},  # USD is missing
            {"rates": {"EUR": 0.18, "USD": "abc"}},
            {"rates": {"EUR": 0, "USD": 0.2}},
            {"nope": 1},
        )
        for payload in replies:
            response = FakeRateResponse(json.dumps(payload).encode("utf-8"))
            with mock.patch("Core.exchange_rates.urlopen", return_value=response):
                with self.assertRaises(ValidationError, msg=str(payload)):
                    fetch_live_rates("https://example.test/rates")


class FakeSMTP:
    def __init__(self, host, port, timeout=None, *, extn=True, fail_login=False):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.extn = extn
        self.fail_login = fail_login
        self.ehlo_calls = 0
        self.starttls_calls = 0
        self.login_args = None
        self.messages = []
        self.quit_called = False

    def ehlo(self):
        self.ehlo_calls += 1

    def has_extn(self, name):
        return self.extn and name == "starttls"

    def starttls(self, context=None):
        self.starttls_calls += 1

    def login(self, user, password):
        if self.fail_login:
            raise smtplib.SMTPAuthenticationError(535, b"bad login")
        self.login_args = (user, password)

    def send_message(self, message):
        self.messages.append(message)

    def quit(self):
        self.quit_called = True


class EmailDeliveryTests(unittest.TestCase):
    def test_settings_from_env(self):
        settings = email_settings_from_env({})
        self.assertFalse(settings.configured)
        self.assertEqual(settings.port, 587)

        settings = email_settings_from_env({
            "BANK_APP_SMTP_HOST": "smtp.example.com",
            "BANK_APP_SMTP_PORT": "465",
            "BANK_APP_SMTP_USER": "bank@example.com",
            "BANK_APP_SMTP_PASSWORD": "pw",
        })
        self.assertTrue(settings.configured)
        self.assertEqual(
            (settings.host, settings.port, settings.user, settings.password, settings.sender),
            ("smtp.example.com", 465, "bank@example.com", "pw", "bank@example.com"),
        )

        odd = email_settings_from_env({
            "BANK_APP_SMTP_HOST": "h", "BANK_APP_SMTP_PORT": "abc", "BANK_APP_SMTP_FROM": "sender@example.com",
        })
        self.assertEqual(odd.port, 587)
        self.assertEqual(odd.sender, "sender@example.com")

    def test_build_message(self):
        message = build_recovery_email("bank@example.com", "ana@example.com", "ABC123", 24)
        self.assertEqual(message["From"], "bank@example.com")
        self.assertEqual(message["To"], "ana@example.com")
        self.assertIn("My Bank", message["Subject"])
        body = message.get_content()
        self.assertIn("ABC123", body)
        self.assertIn("24 hours", body)

    def test_send_with_starttls_and_login(self):
        created = {}

        def factory(host, port, timeout=None):
            created["client"] = FakeSMTP(host, port, timeout)
            return created["client"]

        settings = EmailSettings(
            host="smtp.example.com", port=587, user="bank@example.com",
            password="pw", sender="bank@example.com",
        )
        send_recovery_code(settings, "ana@example.com", "ABC123", smtp_factory=factory)
        smtp = created["client"]
        self.assertEqual((smtp.host, smtp.port), ("smtp.example.com", 587))
        self.assertEqual(smtp.starttls_calls, 1)
        self.assertEqual(smtp.login_args, ("bank@example.com", "pw"))
        self.assertEqual(len(smtp.messages), 1)
        self.assertEqual(smtp.messages[0]["To"], "ana@example.com")
        self.assertIn("ABC123", smtp.messages[0].get_content())
        self.assertTrue(smtp.quit_called)

    def test_no_starttls_and_no_login_when_not_needed(self):
        smtp = FakeSMTP("h", 25, extn=False)
        settings = EmailSettings(host="h", port=25, sender="s@example.com")
        send_recovery_code(
            settings, "a@example.com", "X",
            smtp_factory=lambda host, port, timeout=None: smtp,
        )
        self.assertEqual(smtp.starttls_calls, 0)
        self.assertIsNone(smtp.login_args)
        self.assertEqual(len(smtp.messages), 1)

    def test_errors_become_validation_errors(self):
        with self.assertRaises(ValidationError):
            send_recovery_code(EmailSettings(), "a@example.com", "X")

        def refuse(host, port, timeout=None):
            raise ConnectionRefusedError("refused")

        with self.assertRaises(ValidationError) as error:
            send_recovery_code(
                EmailSettings(host="h", sender="s@example.com"), "a@example.com", "X",
                smtp_factory=refuse,
            )
        self.assertIn("Could not connect", str(error.exception))

        smtp = FakeSMTP("h", 587, fail_login=True)
        with self.assertRaises(ValidationError) as error:
            send_recovery_code(
                EmailSettings(host="h", user="u", password="p", sender="s@example.com"),
                "a@example.com", "X",
                smtp_factory=lambda host, port, timeout=None: smtp,
            )
        self.assertIn("did not accept", str(error.exception))
        self.assertTrue(smtp.quit_called)
        self.assertEqual(smtp.messages, [])


if __name__ == "__main__":
    unittest.main()
