# My Bank

**A desktop banking simulator built with Python, PyQt6, and SQLite.**

My Bank is a local desktop application that simulates everyday online banking. You can create an account, log in, open Current and Savings accounts, deposit and withdraw money, send transfers, open fixed-term deposits that earn interest, and review every transaction in one place.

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

## Features

- **Registration and login** - sign up with your name, CNP (13 digits), Romanian mobile number, email, and password. A new user gets a free Current account with a unique 16-digit account number.
- **Overview** - total balance, money available to spend, money locked in term deposits, quick actions, and recent activity.
- **Accounts** - open up to 6 Current or Savings accounts and deposit or withdraw money from any of them.
- **Transfers** - send money between your own accounts or to another customer by 16-digit account number.
- **Term deposits** - lock money for 3, 6, or 12 months at a fixed interest rate. The page shows the payout at maturity before you confirm.
- **Activity** - a full transaction table with date, account, description, amount, and balance after, with a filter per account.
- **Profile** - view your personal details (the CNP is masked) and change your password.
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

### Install and run

**Windows (PowerShell or Git Bash):**

```powershell
git clone <your-repository-url>
cd Bank-App
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python main.py
```

**macOS / Linux:**

```bash
git clone <your-repository-url>
cd Bank-App
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

On the first start, the app creates `Databases/bank.db` from `Databases/users_database.sql`. The file is ignored by Git.

- **Reset all data:** close the app and delete `Databases/bank.db`.
- **No demo users are included:** create your first account from the **Create an account** link on the login page.

## Usage

1. **Create an account** - fill in first name, last name, CNP (13 digits), phone number (`07xxxxxxxx`), email, password, and confirm password. After registration you are logged in and your Current account is ready.
2. **Overview** - see your total balance, available money, money in term deposits, and the latest transactions. The four buttons open a deposit, a withdrawal, a transfer, or a new term deposit.
3. **Accounts** - open a new Current or Savings account. Use **Deposit**, **Withdraw**, or **Transfer** on any account card.
4. **Send money** - pick the source account, type the receiver's 16-digit account number (or click one of your own accounts), enter the amount and an optional note, then send. Transfers are instant.
5. **Term deposits** - choose the source account, the term, and the amount. The page previews the payout at maturity. Open the deposit, or close an active one early.
6. **Activity** - review every transaction and filter by account.
7. **Profile** - check your details and change your password.
8. **Log out** - returns to the login page.

Amounts can be typed with a dot or a comma as the decimal separator, for example `250.50` or `250,50`. The currency is RON.

## Term Deposits

| Term | Interest per year | Minimum |
| --- | --- | --- |
| 3 months | 2.75% | 100.00 RON |
| 6 months | 3.75% | 100.00 RON |
| 12 months | 5.00% | 100.00 RON |

- **Interest formula:** `principal * rate * months / 12`, rounded to the nearest cent. For example, 1,000.00 RON for 12 months at 5.00% pays 1,050.00 RON at maturity.
- **Maturity:** when the maturity date is reached, the principal plus interest is paid automatically into the account that opened the deposit (checked at login and page refresh).
- **Early close:** you can close an active deposit early. You get the principal back, without interest.
- **Limits:** up to 10 active term deposits per user.

## Project Structure

```text
Bank-App/
├── main.py                          # Entry point (python main.py)
├── requirements.txt                 # PyQt6==6.12.2
├── App/                             # PyQt6 interface
│   ├── user_application.py          # Main window: login pages <-> signed-in shell
│   ├── auth_pages.py                # Login and registration pages
│   ├── shell.py                     # Sidebar and pages + deposit/withdraw dialog
│   └── widgets.py                   # Cards, banners, fields, buttons, badges
├── Core/                            # Banking logic (no PyQt6 imports)
│   ├── bank_service.py              # Registration, login, accounts, transfers, deposits
│   ├── models.py                    # Read-only data classes
│   ├── money.py                     # Integer cents, amount parsing, RON formatting
│   ├── validators.py                # Input validation
│   ├── security.py                  # Password hashing, account number generation
│   ├── products.py                  # Term deposit terms, rates, minimums
│   └── errors.py                    # Expected errors shown to the user
├── Databases/
│   ├── database_manager.py          # SQLite connection, schema setup, transactions
│   └── users_database.sql           # Database schema
├── Custom/
│   └── custom_classes.py            # DigitOnlyLineEdit for CNP and phone fields
├── Style/
│   └── app_style.css                # Application theme
├── docs/                            # Screenshots used in this README
└── tests/
    ├── test_core.py                 # Money, validators, hashing, products
    ├── test_bank_service.py         # Full banking operations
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

54 tests cover:

- **Money and validation** - cent conversion, amount parsing, RON formatting, names, CNP, phone, email, password rules, notes, account numbers.
- **Security** - password hashing, random salts, malformed hashes, account number generation.
- **Banking operations** - registration, duplicate email/CNP, login, password change, opening accounts, deposits, withdrawals, insufficient funds, transfers between own accounts and to another user, failed transfers leaving balances unchanged, activity order and filters, term deposit creation, early close, maturity payout, and limits.
- **Interface buttons** (`tests/test_ui.py`) - clicks the real buttons: login/register links (including the register-to-login link), register, log in and log out, sidebar tabs, Overview quick actions, open an account, send a transfer, open and close a term deposit, the deposit dialog, and password change.

## Security Notes

This is a demo. Still, the project follows good basic habits:

- Passwords are stored as salted **PBKDF2-SHA256** hashes (200,000 iterations) and compared in constant time. No password is stored as text.
- A failed login always shows the same message: `Email or password is incorrect.` It does not reveal if an email exists.
- All SQL uses query parameters, never string formatting.
- Transfers, deposits, withdrawals, and term deposits run in one transaction. A failure rolls everything back.
- Every operation checks that the account belongs to the logged-in user.
- The CNP is masked in the Profile page.
- The phone format is Romanian (`07` plus 8 digits). The CNP is checked for exactly 13 digits; the real CNP checksum is not checked.

Do not enter real personal data or real bank details into this demo.

## Limitations and Roadmap

Current limits:

- Single currency (RON) and one local database file. There is no sync with any real bank.
- No two-factor login, no account lockout after failed attempts, and no audit log.
- Current and Savings accounts do not earn interest automatically; only term deposits do.
- A sent transfer cannot be cancelled from the interface.
- There is no password reset flow; a logged-in user can change the password from Profile.

Possible next steps:

- Daily spending limits and scheduled transfers
- Export activity to CSV
- Password reset with a recovery code
- More term deposit products and interest paid into any chosen account
- Dark theme and keyboard shortcuts
