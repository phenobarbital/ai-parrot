-- Administrative example only. The agent never executes this file.
-- Provision a separate readonly role with SELECT on these two tables; credentials stay outside Git.
CREATE SCHEMA IF NOT EXISTS company_demo;

CREATE TABLE IF NOT EXISTS company_demo.finance_actuals (
    tenant_id text NOT NULL,
    period_start date NOT NULL,
    account text NOT NULL,
    category text NOT NULL,
    amount numeric(18,2) NOT NULL,
    currency text NOT NULL
);

CREATE TABLE IF NOT EXISTS company_demo.finance_budget (
    tenant_id text NOT NULL,
    period_start date NOT NULL,
    account text NOT NULL,
    category text NOT NULL,
    amount numeric(18,2) NOT NULL,
    currency text NOT NULL
);

INSERT INTO company_demo.finance_actuals
    (tenant_id, period_start, account, category, amount, currency)
VALUES
    ('demo-company', '2026-01-01', 'sales', 'revenue', 1000.00, 'EUR'),
    ('demo-company', '2026-01-01', 'operations', 'expense', 400.00, 'EUR'),
    ('demo-company', '2026-01-01', 'sales', 'revenue', 800.00, 'USD'),
    ('demo-company', '2026-01-01', 'operations', 'expense', 300.00, 'USD'),
    ('demo-company', '2026-02-01', 'sales', 'revenue', 1200.00, 'EUR'),
    ('demo-company', '2026-02-01', 'operations', 'expense', 400.00, 'EUR'),
    ('demo-company', '2026-02-01', 'sales', 'revenue', 900.00, 'USD'),
    ('demo-company', '2026-02-01', 'operations', 'expense', 350.00, 'USD');

INSERT INTO company_demo.finance_budget
    (tenant_id, period_start, account, category, amount, currency)
VALUES
    ('demo-company', '2026-01-01', 'sales', 'revenue', 1100.00, 'EUR'),
    ('demo-company', '2026-01-01', 'operations', 'expense', 450.00, 'EUR'),
    ('demo-company', '2026-01-01', 'sales', 'revenue', 850.00, 'USD'),
    ('demo-company', '2026-01-01', 'operations', 'expense', 320.00, 'USD'),
    ('demo-company', '2026-02-01', 'sales', 'revenue', 1250.00, 'EUR'),
    ('demo-company', '2026-02-01', 'operations', 'expense', 420.00, 'EUR'),
    ('demo-company', '2026-02-01', 'sales', 'revenue', 950.00, 'USD'),
    ('demo-company', '2026-02-01', 'operations', 'expense', 360.00, 'USD');
