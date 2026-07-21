PRAGMA foreign_keys = ON;

CREATE TABLE centers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    tz TEXT NOT NULL,
    opens TEXT NOT NULL,
    closes TEXT NOT NULL,
    late_fee_cents_per_min INTEGER NOT NULL
);

CREATE TABLE classrooms (
    id TEXT PRIMARY KEY,
    center_id TEXT NOT NULL REFERENCES centers(id),
    name TEXT NOT NULL,
    ages TEXT NOT NULL,
    capacity INTEGER NOT NULL
);

CREATE TABLE staff (
    id TEXT PRIMARY KEY,
    center_id TEXT NOT NULL REFERENCES centers(id),
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('director', 'front_desk', 'teacher', 'billing')),
    classroom_id TEXT REFERENCES classrooms(id)
);

CREATE TABLE families (
    id TEXT PRIMARY KEY,
    center_id TEXT NOT NULL REFERENCES centers(id),
    name TEXT NOT NULL,
    address TEXT NOT NULL,
    monthly_cents INTEGER NOT NULL
);

CREATE TABLE guardians (
    id TEXT PRIMARY KEY,
    family_id TEXT NOT NULL REFERENCES families(id),
    name TEXT NOT NULL,
    relation TEXT NOT NULL,
    phone TEXT NOT NULL,
    email TEXT NOT NULL,
    contact_ok INTEGER NOT NULL
);

CREATE TABLE children (
    id TEXT PRIMARY KEY,
    family_id TEXT NOT NULL REFERENCES families(id),
    center_id TEXT NOT NULL REFERENCES centers(id),
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    dob TEXT NOT NULL,
    classroom_id TEXT NOT NULL REFERENCES classrooms(id),
    schedule TEXT NOT NULL CHECK (schedule IN ('full_time', 'mwf', 'tth')),
    status TEXT NOT NULL CHECK (status IN ('enrolled', 'withdrawn')),
    start_date TEXT NOT NULL,
    end_date TEXT
);

CREATE TABLE pickups (
    id TEXT PRIMARY KEY,
    child_id TEXT NOT NULL REFERENCES children(id),
    name TEXT NOT NULL,
    relation TEXT NOT NULL,
    phone TEXT NOT NULL,
    active INTEGER NOT NULL
);

CREATE TABLE attendance (
    child_id TEXT NOT NULL REFERENCES children(id),
    date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('present', 'absent')),
    check_in TEXT,
    check_out TEXT,
    picked_up_by TEXT,
    note TEXT,
    PRIMARY KEY (child_id, date)
);

-- Amounts the family owes are positive (tuition, late_fee, refund); amounts
-- that reduce the balance are payment and credit.
CREATE TABLE ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    family_id TEXT NOT NULL REFERENCES families(id),
    kind TEXT NOT NULL CHECK (kind IN ('tuition', 'late_fee', 'payment', 'credit', 'refund')),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    date TEXT NOT NULL,
    memo TEXT NOT NULL
);

CREATE TABLE outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE,
    guardian_id TEXT NOT NULL REFERENCES guardians(id),
    child_id TEXT REFERENCES children(id),
    body TEXT NOT NULL,
    sent_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- What the delivery worker handed to the sender; unique per outbox key, so a
-- redelivered row is never sent twice.
CREATE TABLE deliveries (
    outbox_key TEXT PRIMARY KEY,
    delivered_at TEXT NOT NULL
);

CREATE TABLE approvals (
    id TEXT PRIMARY KEY,
    center_id TEXT NOT NULL REFERENCES centers(id),
    requested_by TEXT NOT NULL REFERENCES staff(id),
    tool TEXT NOT NULL,
    op TEXT NOT NULL,
    args_json TEXT NOT NULL,
    args_hash TEXT NOT NULL,
    summary TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'denied', 'used')),
    decided_by TEXT REFERENCES staff(id),
    requested_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    -- The conversation waiting on this decision, if it came from the assistant.
    thread_id TEXT
);

CREATE TABLE idempotency (
    key TEXT PRIMARY KEY,
    request_hash TEXT NOT NULL,
    response_json TEXT NOT NULL
);
