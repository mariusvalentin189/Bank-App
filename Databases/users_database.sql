-- Schema for the My Bank database (SQLite).
-- The file is applied automatically on startup by DatabaseManager.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    cnp TEXT NOT NULL UNIQUE,
    phone TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    recovery_code TEXT,
    recovery_code_created_at TEXT,
    daily_spent_cents INTEGER NOT NULL DEFAULT 0 CHECK (daily_spent_cents >= 0),
    daily_spent_date TEXT,
    daily_spend_limit_cents INTEGER NOT NULL DEFAULT 500000 CHECK (daily_spend_limit_cents >= 0)
);
CREATE INDEX IF NOT EXISTS idx_users_recovery_code ON users(recovery_code);

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    account_number TEXT NOT NULL UNIQUE,
    account_type TEXT NOT NULL CHECK (account_type IN ('Current', 'Savings')),
    currency TEXT NOT NULL DEFAULT 'RON' CHECK (currency IN ('RON', 'EUR', 'USD')),
    balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exchange_rates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_currency TEXT NOT NULL,
    to_currency TEXT NOT NULL,
    rate TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(from_currency, to_currency)
);

INSERT OR IGNORE INTO exchange_rates (from_currency, to_currency, rate, updated_at) VALUES
    ('RON', 'EUR', '0.2015', '2026-12-27T00:00:00'),
    ('RON', 'USD', '0.2165', '2026-12-27T00:00:00'),
    ('EUR', 'RON', '4.9636', '2026-12-27T00:00:00'),
    ('USD', 'RON', '4.6180', '2026-12-27T00:00:00'),
    ('EUR', 'USD', '1.0745', '2026-12-27T00:00:00'),
    ('USD', 'EUR', '0.9307', '2026-12-27T00:00:00');

CREATE INDEX IF NOT EXISTS idx_accounts_user ON accounts(user_id);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    description TEXT NOT NULL,
    balance_after_cents INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_transactions_account ON transactions(account_id, id);

CREATE TABLE IF NOT EXISTS term_deposits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    principal_cents INTEGER NOT NULL CHECK (principal_cents > 0),
    term_months INTEGER NOT NULL,
    annual_rate TEXT NOT NULL,
    start_date TEXT NOT NULL,
    maturity_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'matured', 'closed_early')),
    payout_cents INTEGER,
    settled_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_term_deposits_user ON term_deposits(user_id, status);

CREATE TABLE IF NOT EXISTS scheduled_transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    from_account_id INTEGER NOT NULL REFERENCES accounts(id),
    to_account_number TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    note TEXT,
    schedule_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'executed', 'failed', 'cancelled')),
    created_at TEXT NOT NULL,
    executed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_scheduled_transfers_user ON scheduled_transfers(user_id, status, schedule_date);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
