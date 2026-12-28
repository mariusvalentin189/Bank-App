# My Bank

**A desktop banking simulator built with Python, PyQt6, and SQLite.**

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![PyQt6 6.12.2](https://img.shields.io/badge/PyQt6-6.12.2-41CD52?logo=qt&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-sqlite3-003B57?logo=sqlite&logoColor=white)
![Tests](https://img.shields.io/badge/tests-103%20passing-2EA043)
![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

My Bank is a local desktop application that simulates everyday online banking. You can create an account, log in, open Current and Savings accounts in RON (Romanian leu), EUR, or USD, deposit and withdraw money, send instant or scheduled transfers, open fixed-term deposits that earn interest, set a daily spending limit, review or export every transaction, and switch between a light and a dark theme.

> This is a learning and portfolio project. It does not connect to a real bank, and no real money is involved.

![Overview page](docs/overview.png)

## Table of Contents

- [Features](#features)
- [Screenshots](#screenshots)
- [Tech Stack](#tech-stack)
- [Getting Started](#getting-started)
- [Usage](#usage)
- [Term Deposits](#term-deposits)
- [Project Structure](#project-structure)
- [Testing](#testing)
- [Security Notes](#security-notes)
- [Limitations and Roadmap](#limitations-and-roadmap)
- [License](#license)

## Features

- **Registration and login** - sign up with your name, CNP (Romanian personal identification number, 13 digits), Romanian mobile number, email, and password. A new user gets a free Current account in RON with a unique 16-digit account number.
- **Password reset with a recovery code** - use **Forgot password?** on the login page to get a one-time code (valid 24 hours), then set a new password without the old one.
- **Overview** - total balance, money available to spend, and money locked in term deposits, shown in RON. The page converts other currencies to RON so they can be added together.
- **Accounts** - open up to 6 Current or Savings accounts in RON, EUR, or USD. Deposit or withdraw money from any of them.
- **Transfers** - send money between your own accounts or to another customer by 16-digit account number. When the two accounts use different currencies, the amount converts automatically using built-in exchange rates, and the page shows the rate before you send.
- **Scheduled transfers** - enter a future date on the Send money page to plan a one-off transfer. Pending transfers appear in a list where you can cancel them. Due transfers run automatically when you log in or open a page.
- **Term deposits** - lock money for 1, 3, 6, 9, 12, 18, or 24 months at a fixed interest rate. The page shows the payout at maturity before you confirm. The payout stays in the currency of the account that opened the deposit.
- **Activity** - a full transaction table with date, account, description, amount, and balance after, with a filter per account and an **Export CSV** button.
- **Daily spending limit** - each user has a cap (default 5,000.00 RON per day) on withdrawals, transfers, and scheduled transfers. Other currencies count at their RON value. See today's spending and change the limit on the Profile page.
- **Profile** - view your personal details (the CNP is masked), see today's spending, change the daily limit, and change your password.
- **Light and dark theme** - switch between the light and dark look from the login page or the bottom of the sidebar. The app remembers your choice.
- **Validation and clear messages** - every form checks its input and explains what is wrong.
- **Persistent local data** - everything is saved in a single SQLite file. No server or database setup is needed.

## Screenshots

| Login | Create account |
| --- | --- |
| ![Login](docs/login.png) | ![Create account](docs/register.png) |

| Accounts | Send money |
| --- | --- |
| ![Accounts](docs/accounts.png) | ![Send money](docs/transfer.png) |

| Term deposits | Activity |
| --- | --- |
| ![Term deposits](docs/deposits.png) | ![Activity](docs/activity.png) |

| Light theme | Dark theme |
| --- | --- |
| ![Overview in the light theme](docs/overview.png) | ![Overview in the dark theme](docs/overview_dark.png) |

![Profile](docs/profile.png)

## Tech Stack

| Part | Used |
| --- | --- |
| Language | Python 3.10 or newer (tested on Python 3.11.9) |
| User interface | PyQt6 6.12.2 |
| Storage | SQLite through the built-in `sqlite3` module |
| Tests | `unittest` from the Python standard library |

The banking logic has no PyQt6 imports, so it can be tested without opening a window or a database server.

## Getting Started

### Prerequisites

- Python 3.10 or newer
- A desktop session where PyQt6 windows can open (Windows, macOS, or Linux)
- No database server is needed

My Bank is developed and tested on Windows with Python 3.11.9. The commands for macOS and Linux are included, but those systems are not tested yet.

### Install and run

**Windows (PowerShell or Git Bash):**

```powershell
git clone https://github.com/mariusvalentin189/Bank-App.git
cd Bank-App
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py
```

**macOS / Linux:**

```bash
git clone https://github.com/mariusvalentin189/Bank-App.git
cd Bank-App
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

On the first start, the app creates `Databases/bank.db` from `Databases/users_database.sql`. The file is ignored by Git.

- **Reset all data:** close the app and delete `Databases/bank.db`.
- **No demo users are included:** create your first account from the **Create an account** link on the login page.

## Usage

1. **Create an account** - fill in first name, last name, CNP (13 digits), phone number (`07xxxxxxxx`), email, password, and confirm password. After registration you are logged in and your Current account is ready. On the login page, **Forgot password?** opens the recovery-code reset dialog.
2. **Overview** - see your total balance, available money, money in term deposits (all in RON), and the latest transactions. The four buttons open a deposit, a withdrawal, a transfer, or a new term deposit.
3. **Accounts** - pick a currency, then open a new Current or Savings account. Use **Deposit**, **Withdraw**, or **Transfer** on any account card. The amount field shows the currency of the selected account.
4. **Send money** - pick the source account, type the receiver's 16-digit account number (or click one of your own accounts), enter the amount and an optional note, then send. If the target currency is different, the page shows the exchange rate and the receiver gets the converted amount. To plan a transfer, fill in the **Schedule for later** date (`YYYY-MM-DD`, a future date). Scheduled transfers appear below the form and can be cancelled while they are pending.
5. **Term deposits** - choose the source account, the term, and the amount. The page previews the payout at maturity in the account currency. Open the deposit, or close an active one early.
6. **Activity** - review every transaction, filter by account, and click **Export CSV** to save the list as a file.
7. **Profile** - check your details, see today's spending against the daily limit, change the limit, and change your password.
8. **Log out** - returns to the login page.

Use **Dark mode** / **Light mode** (on the login page, the register page, or at the bottom of the sidebar) to change the look. The choice is saved in the database.

Amounts can be typed with a dot or a comma as the decimal separator, for example `250.50` or `250,50`. Each account keeps its own currency (RON, EUR, or USD). One operation can be at most 1,000,000.00 in the account currency.

## Term Deposits

| Term | Interest per year | Minimum |
| --- | --- | --- |
| 1 month | 1.50% | 100.00 |
| 3 months | 2.75% | 100.00 |
| 6 months | 3.75% | 100.00 |
| 9 months | 4.25% | 100.00 |
| 12 months | 5.00% | 100.00 |
| 18 months | 5.25% | 500.00 |
| 24 months | 5.50% | 1,000.00 |

- **Currency:** the deposit and its payout use the currency of the account that opened it. Minimums above are in that currency (for example 100.00 EUR on a EUR account).
- **Interest formula:** `principal * rate * months / 12`, rounded to the nearest cent. For example, 1,000.00 RON for 12 months at 5.00% pays 1,050.00 RON at maturity.
- **Maturity:** when the maturity date is reached, the principal plus interest is paid automatically into the account that opened the deposit (checked at login and page refresh).
- **Early close:** you can close an active deposit early. You get the principal back, without interest.
- **Limits:** up to 10 active term deposits per user.

## Project Structure

```text
Bank-App/
├── main.py                          # Entry point (python main.py)
├── requirements.txt                 # PyQt6==6.12.2
├── ROADMAP.md                       # What is done and what is next
├── App/                             # PyQt6 interface
│   ├── user_application.py          # Main window: login pages <-> signed-in shell
│   ├── auth_pages.py                # Login, registration, password-reset dialog
│   ├── shell.py                     # Sidebar, all pages, deposit/withdraw dialog
│   ├── theme.py                     # Light and dark colour palettes, stylesheet loader
│   └── widgets.py                   # Cards, banners, fields, buttons, badges
├── Core/                            # Banking logic (no PyQt6 imports)
│   ├── bank_service.py              # Accounts, transfers, deposits, limits, recovery, CSV
│   ├── models.py                    # Read-only data classes
│   ├── money.py                     # Integer cents, amount parsing, formatting
│   ├── validators.py                # Input validation
│   ├── security.py                  # Password and recovery-code hashing, account numbers
│   ├── products.py                  # Term deposit terms, rates, minimums
│   └── errors.py                    # Expected errors shown to the user
├── Databases/
│   ├── database_manager.py          # SQLite connection, schema setup, migrations
│   └── users_database.sql           # Database schema and demo exchange rates
├── Custom/
│   └── custom_classes.py            # DigitOnlyLineEdit for CNP and phone fields
├── Style/
│   └── app_style.css                # CSS template with colour tokens for both themes
├── docs/                            # Screenshots used in this README
└── tests/
    ├── test_core.py                 # Money, validators, hashing, products
    ├── test_bank_service.py         # Full banking operations
    ├── test_theme.py                # Theme palettes and stylesheet tokens
    └── test_ui.py                   # Offscreen Qt tests that click the buttons
```

How the code is split:

- **`Core/`** holds all rules and has no PyQt6 imports. It checks inputs, keeps money in integer cents to avoid rounding errors, and runs every money operation in one SQLite transaction.
- **`App/`** only draws the interface and calls `Core`. Pages rebuild their content when you navigate or after an action.
- **`Databases/`** creates the schema and gives `Core` safe transactions. If an operation fails, nothing changes.

## Testing

Run the test suite from the project folder (install `requirements.txt` first, because the interface tests use PyQt6). It opens no window: the interface tests use Qt's offscreen mode. All tests use a temporary database, so your real data is never touched.

**Windows:**

```powershell
.venv\Scripts\python -m unittest discover -s tests -v
```

**macOS / Linux:**

```bash
.venv/bin/python -m unittest discover -s tests -v
```

103 tests cover:

- **Money and validation** - cent conversion, amount parsing and limits, currency formatting, names, CNP, phone, email, password rules, notes, account numbers.
- **Security** - password hashing, random salts, malformed hashes, recovery-code hashing, account number generation.
- **Banking operations** - registration, duplicate email/CNP, login, password change, opening accounts, deposits, withdrawals, insufficient funds, transfers between own accounts and to another user, failed transfers leaving balances unchanged, activity order and filters, term deposit creation, early close, maturity payout, and limits.
- **Currencies** - opening accounts in RON, EUR, or USD, exchange rates, cross-currency transfers (including rounding and transfers to another user), term deposits that keep the account currency, and transaction text that shows the right currency.
- **Daily spending limits** - limits on withdrawals and transfers, spending in EUR counted at its RON value, failed operations that do not use the limit, lowering the limit, a zero limit, and the stored spending shown on the user record.
- **Scheduled transfers** - creation checks (date, target, balance, amount), execution on or after the date, currency conversion, cancellation, failed transfers (no money, daily limit, missing account) that leave balances and the limit unchanged.
- **Recovery codes** - only a hash is stored, reset with a code, single use, expired or broken dates, new code replaces the old one, unknown email returns nothing, and a password change clears the code.
- **CSV export** - header, currency column, dot decimals, filter by account, and text cells that cannot start a formula.
- **Theme** (`tests/test_theme.py`) - every colour token is filled in for both themes, the light and dark stylesheets differ, an unknown theme falls back to light, and the toggle button text is correct.
- **Interface buttons** (`tests/test_ui.py`) - clicks the real buttons: login/register links (including the register-to-login link), Forgot password link and reset dialog, register, log in and log out, sidebar tabs, Overview quick actions, open an account, send a transfer, currency preview, scheduled transfer and cancel, automatic execution on refresh, open and close a term deposit, CSV export, the deposit dialog with its currency label, daily limit update, Overview RON totals, password change, and theme switching with the remembered choice.

## Security Notes

This is a demo. Still, the project follows good basic habits:

- Passwords are stored as salted **PBKDF2-SHA256** hashes (200,000 iterations) and compared in constant time. No password is stored as text.
- A failed login always shows the same message: `Email or password is incorrect.` It does not reveal if an email exists.
- All SQL uses query parameters, never string formatting.
- Recovery codes are single-use, valid for 24 hours, and stored only as SHA-256 hashes. The code is random and long, so a simple hash is enough.
- An unknown email gives the same recovery message, so the reset dialog does not confirm which emails exist. This demo sends no email, so a generated code is shown on screen; a real bank would send it by email or SMS.
- CSV text cells that start with `=`, `+`, `-`, or `@` get a leading apostrophe, so spreadsheet apps do not run them as formulas.
- Every money change (including cross-currency conversion) runs in one SQLite transaction, and every operation checks that the account belongs to the logged-in user. A failure rolls everything back.
- The CNP is masked in the Profile page.
- The phone format is Romanian (`07` plus 8 digits). The CNP is checked for exactly 13 digits; the real CNP checksum is not checked.

Do not enter real personal data or real bank details into this demo.

## Limitations and Roadmap

Current limits:

- One local database file and no sync with a real bank.
- Exchange rates are fixed demo values stored in the `exchange_rates` table. The app does not fetch live rates.
- Scheduled transfers do not reserve the money. If the balance is too low on the scheduled date, the transfer is marked as failed.
- No two-factor login, no account lockout after failed attempts, and no audit log.
- Current and Savings accounts do not earn interest automatically; only term deposits do.
- A sent transfer cannot be cancelled from the interface. Scheduled transfers can be cancelled while they are pending.
- The CSV export contains the 500 most recent transactions (the same limit as the activity table).

Not implemented yet:

- Keyboard shortcuts.
- Live exchange rates and email delivery for recovery codes.

Possible next steps:

- Interest on Current and Savings accounts.
- Scheduled transfers that reserve funds.
- More reporting options (CSV import, monthly summaries).

See [ROADMAP.md](ROADMAP.md) for a short list of what is done and what is next.

## License

Released under the [MIT License](LICENSE). You can use, change, and share this code for any purpose, as long as you keep the copyright notice and license text.
