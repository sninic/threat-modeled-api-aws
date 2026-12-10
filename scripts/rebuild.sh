#!/usr/bin/env bash
# Rebuild step. Run AFTER `terraform apply tfplan` (applied with -var bastion_enabled=true),
# from the repo root's venv (scripts/admin_seed_input.py imports app.auth.hashing -> bcrypt).
#   0. Prompts for the first admin's username and password (hidden, entered twice) and
#      bcrypt-hashes the password locally, before any AWS call.
#   1. Puts values into both app secrets (destroy deletes them: recovery_window_in_days = 0).
#   2. Waits for the bastion to be Online in SSM and opens the port-forward tunnel.
#   3. Runs db/bootstrap.sql + db/seed_admin.sql as master in ONE transaction through the
#      tunnel (destroy deletes the DB); any error rolls back both. Connects with verify-full
#      against the committed RDS CA bundle (host=RDS hostname, hostaddr=127.0.0.1).
# No secret is ever passed as a command-line argument: the JWT key is generated and piped,
# the Anthropic key is read at a hidden prompt and piped, the admin password is hashed
# locally and only the hash is piped to psql, and psql prompts for the master password.
# Secrets are put with boto3 reading stdin, not `aws ... file:///dev/stdin`: the Windows
# AWS CLI is a native program and cannot open Git Bash's /dev/stdin.

# usage: <producer> | put_secret <secret-id>
# Reads the value from stdin; never on argv, never on disk.
put_secret() {
  python -c '
import sys, boto3
v = sys.stdin.read().rstrip("\r\n")
if not v:
    sys.exit("put_secret: empty value, nothing written")
boto3.client("secretsmanager").put_secret_value(SecretId=sys.argv[1], SecretString=v)
' "$1"
}

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

CA_BUNDLE="certs/rds-global-bundle.pem"
LOCAL_PORT=15432
MASTER_USER="ai_proxy_admin"
JWT_SECRET_ID="ai_proxy/jwt_signing_key"
ANTHROPIC_SECRET_ID="ai_proxy/anthropic_api_key"

for cmd in aws terraform psql python session-manager-plugin; do
  command -v "$cmd" >/dev/null || { echo "missing required tool: $cmd" >&2; exit 1; }
done

for f in "$CA_BUNDLE" db/bootstrap.sql db/seed_admin.sql; do
  [[ -f "$f" ]] || { echo "missing required file: $f" >&2; exit 1; }
done

tf_out() { terraform -chdir=infra output -raw "$1"; }

BASTION_ID="$(tf_out bastion_instance_id)" \
  || { echo "no bastion_instance_id output; was the stack applied with -var bastion_enabled=true?" >&2; exit 1; }
RDS_HOST="$(tf_out rds_address)"
RDS_MASTER_SECRET_ARN="$(tf_out rds_master_secret_arn)"

# ---------------------------------------------------------------- 0. first admin
echo "==> First admin account (password hidden, entered twice, hashed locally)"
ADMIN_SET="$(PYTHONPATH="$REPO_ROOT" python scripts/admin_seed_input.py)"

# ---------------------------------------------------------------- 1. app secrets
echo "==> JWT signing key: generating locally and putting it (value is never displayed)"
python -c 'import secrets, sys; sys.stdout.write(secrets.token_hex(32))' \
  | put_secret "$JWT_SECRET_ID"

echo "==> Anthropic API key"
read -rsp "Paste the Anthropic API key (input hidden): " ANTHROPIC_KEY
echo
[[ -n "$ANTHROPIC_KEY" ]] || { echo "empty key, aborting" >&2; exit 1; }
printf '%s' "$ANTHROPIC_KEY" | put_secret "$ANTHROPIC_SECRET_ID"
unset ANTHROPIC_KEY
echo "    both secrets have an AWSCURRENT value"

# ---------------------------------------------------------------- 2. bastion online
echo "==> Waiting for bastion $BASTION_ID to report Online in SSM"
for _ in $(seq 1 60); do
  status="$(aws ssm describe-instance-information \
    --filters "Key=InstanceIds,Values=$BASTION_ID" \
    --query 'InstanceInformationList[0].PingStatus' --output text 2>/dev/null || true)"
  [[ "$status" == "Online" ]] && break
  sleep 5
done
[[ "$status" == "Online" ]] || { echo "bastion never reported Online (last: $status)" >&2; exit 1; }

# ---------------------------------------------------------------- 3. tunnel
echo "==> Opening port-forward: localhost:$LOCAL_PORT -> $RDS_HOST:5432"
aws ssm start-session \
  --target "$BASTION_ID" \
  --document-name AWS-StartPortForwardingSessionToRemoteHost \
  --parameters "host=$RDS_HOST,portNumber=5432,localPortNumber=$LOCAL_PORT" \
  >/dev/null 2>&1 &
TUNNEL_PID=$!

cleanup() {
  # session-manager-plugin runs as a child of the aws process; stop both.
  # On Git Bash, pkill may be absent and kill may not reach the Windows plugin process;
  # check with `tasklist | grep -i session-manager` after the script exits.
  pkill -P "$TUNNEL_PID" 2>/dev/null || true
  kill "$TUNNEL_PID" 2>/dev/null || true
}
trap cleanup EXIT

for _ in $(seq 1 30); do
  (exec 3<>"/dev/tcp/127.0.0.1/$LOCAL_PORT") 2>/dev/null && break
  sleep 1
done
(exec 3<>"/dev/tcp/127.0.0.1/$LOCAL_PORT") 2>/dev/null \
  || { echo "tunnel never opened on localhost:$LOCAL_PORT" >&2; exit 1; }

# ---------------------------------------------------------------- 4. bootstrap
echo "==> Running db/bootstrap.sql as $MASTER_USER"
echo "    Master password lives in the RDS-managed secret (single-quote the ARN in bash):"
echo "    '$RDS_MASTER_SECRET_ARN'"
echo "    Paste it at the psql prompt below."
unset PGPASSWORD
{ cat db/bootstrap.sql; printf '%s\n' "$ADMIN_SET"; cat db/seed_admin.sql; } \
  | psql "host=$RDS_HOST hostaddr=127.0.0.1 port=$LOCAL_PORT dbname=postgres user=$MASTER_USER sslmode=verify-full sslrootcert=$CA_BUNDLE" \
      -v ON_ERROR_STOP=1 --single-transaction -f -
unset ADMIN_SET

echo "==> Done. Tunnel closes on exit."