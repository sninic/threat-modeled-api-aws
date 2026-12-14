#!/usr/bin/env bash
# Session B: simulate the IAM statements written 2026-12-13 (plus negative checks)
# against the live roles. Run from the repo root after the first apply.
# One resource per call (top-level decision is an aggregate otherwise).
# Expected values come from the IAM matrix in cloud_design_decisions.md.
# The simulator evaluates identity policies only, not the bucket policy.
set -euo pipefail
export MSYS_NO_PATHCONV=1   # keep Git Bash from rewriting ARNs that contain '/'

REGION=us-east-1
ACCT=$(aws sts get-caller-identity --query Account --output text)
EXEC_ROLE="arn:aws:iam::${ACCT}:role/ecs_task_execution"
TASK_ROLE="arn:aws:iam::${ACCT}:role/ecs_task_runtime"

REPO_URL=$(terraform -chdir=infra output -raw ecr_repository_url)
REPO_ARN="arn:aws:ecr:${REGION}:${ACCT}:repository/${REPO_URL#*/}"
OTHER_REPO_ARN="arn:aws:ecr:${REGION}:${ACCT}:repository/not-ai-proxy"

STREAM_ARN="arn:aws:logs:${REGION}:${ACCT}:log-group:/ai-proxy/audit:log-stream:app/app/sim"
OTHER_STREAM_ARN="arn:aws:logs:${REGION}:${ACCT}:log-group:/other:log-stream:x"

BUCKET=$(terraform -chdir=infra output -raw docs_bucket)

N_DB=$(aws rds describe-db-instances --query 'length(DBInstances)' --output text)
[ "$N_DB" = "1" ] || { echo "expected 1 RDS instance, found $N_DB"; exit 1; }
DBI=$(aws rds describe-db-instances --query 'DBInstances[0].DbiResourceId' --output text)
DBUSER="arn:aws:rds-db:${REGION}:${ACCT}:dbuser:${DBI}"

JWT_ARN=$(aws secretsmanager describe-secret --secret-id ai_proxy/jwt_signing_key --query ARN --output text)

fails=0
sim() { # role action resource expected
  local got
  got=$(aws iam simulate-principal-policy --policy-source-arn "$1" \
    --action-names "$2" --resource-arns "$3" \
    --query 'EvaluationResults[0].EvalDecision' --output text)
  if [ "$got" = "$4" ]; then r=PASS; else r=FAIL; fails=$((fails+1)); fi
  printf '%-4s %-13s %-34s %s\n' "$r" "$got" "$2" "$3"
}

echo "== ecs_task_execution =="
sim "$EXEC_ROLE" ecr:GetAuthorizationToken      "*"               allowed
sim "$EXEC_ROLE" ecr:BatchGetImage              "$REPO_ARN"       allowed
sim "$EXEC_ROLE" ecr:GetDownloadUrlForLayer     "$REPO_ARN"       allowed
sim "$EXEC_ROLE" ecr:BatchGetImage              "$OTHER_REPO_ARN" implicitDeny
sim "$EXEC_ROLE" ecr:BatchCheckLayerAvailability "$REPO_ARN"      implicitDeny  # not granted; the real pull decides if it's needed
sim "$EXEC_ROLE" logs:CreateLogStream           "$STREAM_ARN"     allowed
sim "$EXEC_ROLE" logs:PutLogEvents              "$STREAM_ARN"     allowed
sim "$EXEC_ROLE" logs:PutLogEvents              "$OTHER_STREAM_ARN" implicitDeny
sim "$EXEC_ROLE" secretsmanager:GetSecretValue  "$JWT_ARN"        allowed       # matrix: JWT ARN never simulated

echo "== ecs_task_runtime =="
sim "$TASK_ROLE" rds-db:connect "${DBUSER}/auth_app"               allowed
sim "$TASK_ROLE" rds-db:connect "${DBUSER}/docs_app"               allowed
sim "$TASK_ROLE" rds-db:connect "${DBUSER}/ingest_app"             implicitDeny
sim "$TASK_ROLE" rds-db:connect "arn:aws:rds-db:${REGION}:${ACCT}:dbuser:db-OTHER/auth_app" implicitDeny
sim "$TASK_ROLE" s3:GetObject   "arn:aws:s3:::${BUCKET}/docs/x"    allowed
sim "$TASK_ROLE" s3:GetObject   "arn:aws:s3:::${BUCKET}/other/x"   implicitDeny
sim "$TASK_ROLE" logs:PutLogEvents             "$STREAM_ARN"       implicitDeny  # task role has no logs permission
sim "$TASK_ROLE" secretsmanager:GetSecretValue "$JWT_ARN"          implicitDeny  # task role has no Secrets Manager permission

echo "fails: $fails"
[ "$fails" -eq 0 ]