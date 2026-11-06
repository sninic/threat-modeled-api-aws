-- db/seed_admin.sql
-- First admin account. Run by scripts/rebuild.sh as master, in the same
-- psql session and transaction as db/bootstrap.sql. Expects psql variables
-- admin_user and admin_hash (bcrypt hash computed locally by
-- scripts/admin_seed_input.py); :'var' interpolates each as a quoted literal.
INSERT INTO users (username, password_hash, role)
VALUES (:'admin_user', :'admin_hash', 'admin');