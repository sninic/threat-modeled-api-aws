# Threat-Modeled AI Proxy on AWS

A multi-user FastAPI service that puts authentication, per-user document access, redaction and audit logging in front of an LLM API, deployed to AWS with Terraform.

This is the cloud phase of [threat-modeled-api](https://github.com/sninic/threat-modeled-api), where the app was built with 10 deliberate security gaps and then hardened against a STRIDE threat model. This repo covers what changed when SQLite, local files and a `.env` became RDS, S3 and Secrets Manager.

The stack is destroyed between sessions, so there is no live endpoint. Results below come from live sessions between 2026-09-19 and 2026-12-14.

## Architecture

![Cloud data flow diagram](docs/ai_proxy_cloud_dfd.png)

Red dashed lines are trust boundaries. Local ingest stands in for a privileged connector sync job and is treated as trusted, as in the MVP, so no boundary is drawn on its flows. Diagram source: [`docs/ai_proxy_cloud_dfd.excalidraw`](docs/ai_proxy_cloud_dfd.excalidraw)

| Concern | Local MVP | AWS |
|---|---|---|
| Entry point | uvicorn | Application Load Balancer, TLS 1.2/1.3 only, public ACM certificate |
| Compute | local process | ECS Fargate in private subnets, non-root, read-only root filesystem |
| Users and document metadata | SQLite | RDS Postgres, IAM authentication, separate database roles with per-table grants |
| Document content | SQLite | S3, reached from the task through a gateway endpoint |
| Document ingest | local script writing to SQLite | local script under its own IAM role: object to S3 over HTTPS, metadata row to RDS through an SSM tunnel with `verify-full` |
| Secrets | `.env` | Secrets Manager; values never pass through Terraform |
| Audit log | local file | CloudWatch Logs |

## Security decisions

- **The owner check is in the SQL.** `/prompt` selects documents `WHERE owner_id =` the user id from the validated token, so another user's rows never reach the app. S3 does not enforce ownership.
- **No stored database password for the app.** It connects with short-lived IAM tokens over `sslmode=verify-full`, so it checks the server's identity before sending a token.
- **Separate roles for separate jobs.** The execution role pulls the image, injects secrets and ships logs. The task role can only read `docs/*` in S3 and connect as two database roles. Ingest has its own role, which the container can't use.
- **ALB to task traffic is encrypted but not authenticated.** The ALB doesn't validate the task's self-signed certificate. A security group rule, not TLS, decides who can reach the task.
- **Audit logging fails open.** If CloudWatch is unreachable the app keeps serving, and events can be lost.

Every decision, with its reason and cost: [`docs/design_decisions.md`](docs/design_decisions.md)

## Cloud threat model

Only the rows the deployment adds or changes. Full table: [`docs/threat_model.md`](docs/threat_model.md)

| Threat | What limits it | What remains |
|---|---|---|
| Malicious dependency runs in the container | Task-role scope and per-table database grants | It can read all documents and password hashes, forge tokens, and send data out over 443 or DNS |
| SSRF | No outbound URL is built from request input | No network control backs this up |
| Reading ALB to task traffic | TLS on that leg | An active interposer could present its own certificate |
| Bypassing the ALB | Security group allows only the ALB's group | Anyone who can edit security groups or interfaces in the account |
| S3 misconfiguration skips the owner check | Block Public Access, no Allow in the bucket policy | A policy naming a specific outside account isn't blocked, and direct reads aren't logged (CloudTrail S3 data events are off) |

## What was verified live

| Check | Result |
|---|---|
| IAM policy simulator, allowed and denied cases | 16 of 16 as expected |
| Authorization checks through the ALB | 24 of 24 passed |
| A user's prompt attaches only their own documents | Confirmed in the CloudWatch audit events |
| Missing S3 object under the task role | Skipped and recorded as `AccessDenied` |
| TLS 1.1 client | Rejected by the listener |
| Destroy | Confirmed empty after each session |

Not exercised against AWS: account lockout, refresh, logout, role change, and the ALB's invalid-header filtering.

One failure worth knowing about: the first Fargate task crashed because `/tmp` was owned by root, although the same image had passed a local `docker run --tmpfs` check. The fix and the reason are in the design decisions, under Container image.

## Deploying

Requires Terraform, Docker, the AWS CLI with the Session Manager plugin, `psql`, and a Route 53 hosted zone for your domain. The NAT gateway, load balancer and database bill by the hour.

```bash
# 1. Infrastructure, with no task running yet
terraform -chdir=infra init
terraform -chdir=infra plan -out=tfplan \
  -var domain_name=<your-domain> -var bastion_enabled=true -var image_tag=<git-sha>
terraform -chdir=infra apply tfplan

# 2. Secret values, database schema and first admin (prompts for input)
scripts/rebuild.sh

# 3. Build and push the image
REPO=$(terraform -chdir=infra output -raw ecr_repository_url)
aws ecr get-login-password | docker login --username AWS --password-stdin "${REPO%%/*}"
docker build --platform linux/amd64 -t "$REPO:<git-sha>" .
docker push "$REPO:<git-sha>"

# 4. Start the task: same variables, plus the desired count
terraform -chdir=infra plan -out=tfplan \
  -var domain_name=<your-domain> -var bastion_enabled=true -var image_tag=<git-sha> \
  -var app_desired_count=1
terraform -chdir=infra apply tfplan

# 5. Tear down
terraform -chdir=infra destroy \
  -var domain_name=<your-domain> -var bastion_enabled=true -var image_tag=<git-sha>
```

## Known limits

- One NAT gateway and one task: no high availability.
- Dependency and image scanning are manual. A Docker Scout scan of the deployed image on 2026-12-17 found one High with a fix available (a local privilege escalation in `shadow`, published after the build); it is accepted for now and fixed by the next rebuild.
- Prompt injection through document content is an accepted risk.
- Terraform runs with an administrator access key from one workstation.

## How this was built

I made the security and design decisions, reviewed the authentication, authorization, secrets and IAM code, and ran everything that touched AWS. Claude wrote most of the code and drafted the cloud threat-model rows, which I edited and approved.