# Cloud Design Decisions

The decisions made when moving the [MVP](https://github.com/sninic/threat-modeled-api) to AWS. Each one
says what was chosen, why, and what it does not deliver, because a control
that is described as doing more than it does is a finding of its own.

## Scope

The cloud phase was done when the app ran on ECS Fargate behind a load
balancer, auth data lived in RDS with IAM authentication, documents lived in
S3 with metadata in RDS, the audit log reached CloudWatch, everything was
verified live before each teardown, and the cloud threat model was written.

Out of scope: GuardDuty and Security Hub, a second NAT gateway, VPC interface
endpoints, remote Terraform state, and ECR image scanning. CI was also out of
scope for the cloud phase and was added afterwards: the unit tests run on
every pull request (`.github/workflows/ci.yml`).

## Infrastructure as code

- **Terraform, with local state and no backend.** It is a solo project and
  the stack is destroyed between sessions, so remote state and locking add
  nothing. State can hold secrets in plain text, so it stays local and
  gitignored. Cost: if the state file is lost while resources are up, they
  keep billing until deleted by hand, so every destroy is checked in the
  console.
- **A separate repo from the MVP.** The MVP is finished and tagged
  (`v1-naive-baseline`, `v2-mitigated`). The cloud version replaces SQLite,
  local files and the log file, so it would break the MVP's instructions. The
  app code was copied in once from a recorded MVP commit.
- **Security group rules as standalone resources, not inline blocks.** Each
  rule can be changed without touching the others. Checked live: AWS's
  default "allow all outbound" rule does not survive on these groups.
- **The deploy identity has `AdministratorAccess`.** Once Terraform manages
  IAM, any identity that can create roles can grant itself anything, so a
  narrow deploy policy would mostly be for show. Accepted risk: a long-lived
  admin access key on one workstation, with no console access. The upgrade
  path is a role assumed with short-lived credentials and MFA.

## Network and entry point

- **Private subnets with one NAT gateway.** The task needs outbound access to
  the Anthropic API, which has no VPC endpoint, but nothing should reach it
  from the internet. One NAT is a cost choice: if its availability zone is
  down, outbound traffic stops for both private subnets.
- **TLS 1.2 and 1.3 only at the load balancer**
  (`ELBSecurityPolicy-TLS13-1-2-Res-PQ-2025-09`). The `Res` variant removes
  the CBC-mode suites, leaving only AEAD ciphers, all forward-secret.
  Verified live: a TLS 1.1 client was rejected by the listener.
- **A public ACM certificate on a real domain, not a self-signed one.** TLS
  does two jobs: encryption and proving the server's identity. A self-signed
  certificate does only the first. The hosted zone is read as a data source
  so `terraform destroy` can't delete it.
- **No port 80 listener.** With a redirect, a misconfigured client has
  already sent its token or password in clear text before it sees the
  redirect. With no listener, the connection never opens. Cost: a mistyped
  `http://` URL hangs instead of redirecting.
- **`drop_invalid_header_fields = true`.** The load balancer drops headers
  with invalid names, which narrows request-smuggling and header-parsing
  differences between it and the app. Not tested live.
- **The load balancer to task hop is encrypted, but not authenticated.** The
  target group uses HTTPS, and the container makes a self-signed key pair at
  startup, so the private key is never in the image or stored anywhere. The
  load balancer does not validate target certificates (seen live: it accepted
  the task's self-signed certificate). What decides who can reach the task is
  a security group rule, not TLS.
- **S3 through a gateway VPC endpoint.** It is free and keeps S3 traffic off
  the NAT. Verified live in the route table.
- **No interface endpoints.** CloudWatch, ECR and Secrets Manager go through
  the NAT. Outbound 443 is already open for the vendor API, so endpoints
  would add hourly cost without narrowing anything. IAM is the control on
  those paths.

### Security groups

Security group rules add up. Because the task may reach any host on 443, the
Anthropic and S3 rules only document intent. They are kept so the open rule
could be removed later without rediscovering what each service needs.

| Group | Direction | Peer | Port | Enforces anything? |
|---|---|---|---|---|
| `alb` | In | anywhere | 443 | Yes |
| `alb` | Out | `ecs` group | 8000 | Yes |
| `ecs` | In | `alb` group | 8000 | Yes: only the load balancer reaches the task |
| `ecs` | Out | Anthropic's published range | 443 | No, covered by the open rule |
| `ecs` | Out | S3 prefix list | 443 | No, covered by the open rule |
| `ecs` | Out | anywhere | 443 | Yes: this is the real boundary |
| `ecs` | Out | `rds` group | 5432 | Yes |
| `rds` | In | `ecs` group | 5432 | Yes: only the task reaches the database |

Security groups also never filter traffic to the VPC's DNS resolver or to
the ECS metadata and credentials endpoint (AWS docs). DNS stays open as an
exfiltration path even without the open 443 rule.

## Compute and image

- **ECS Fargate, not EKS,** to learn the AWS-native path rather than repeat
  Kubernetes experience. Targets are registered by IP, because each Fargate
  task has its own network interface.
- **`GET /health` is static and unauthenticated.** It doesn't query the
  database (that would spend IAM-auth connections on a timer) or call the
  vendor (a paid call on a timer). It is async, so a stuck event loop fails
  the probe.
- **Hardened image.** A Debian 13 slim base pinned by digest, non-root user,
  only named paths copied in, and a read-only root filesystem. Docker Scout
  findings were cleared by upgrading OS packages at build time, upgrading pip
  for the install, and then removing pip. Result: no findings with a fix
  available at build time.
- **One known High in the deployed image, accepted for now.** A Docker Scout
  scan of the deployed image on 2026-12-17 found one finding with a fix
  available: a local privilege escalation to root in `shadow`, published
  after the build. The image contains setuid programs built from `shadow`,
  so code already running in the container could use it. Why accepted: the
  deployed image is the one verified live, and root adds little to what
  that code can already do as the app user (read both secrets, use the task
  role). The fix is the next rebuild, which picks up the patched package,
  plus removing setuid bits from the image; the app needs none of them.
- **`/tmp` owned by the app user, mode 0700, declared as a volume.** The first
  Fargate task failed because Fargate creates that volume owned by root. A
  local `docker run --tmpfs` check had passed, because tmpfs is world-writable
  and doesn't behave like Fargate. Declaring `/tmp` as a `VOLUME` in the image
  makes Fargate copy its owner and mode.

## Data

### Users and document metadata (RDS Postgres)

- **IAM database authentication, no stored app password.** The app mints a
  15-minute token per connection. There is no long-lived database password
  to steal.
- **`sslmode=verify-full`, hardcoded.** The token travels as a password
  inside TLS. With `require`, an active interposer could take the token and
  forge rows, such as a user with `role = 'admin'`. `verify-full` checks the
  server's certificate against the bundled RDS CA and hostname before
  anything is sent. It does not protect against a tampered image, which could
  swap the bundle.
- **The master user owns the tables, and the app roles own nothing.** A table
  owner ignores grants, so the app must not create its own tables. The master
  credential bypasses every grant and is used only for setup.
- **Separate roles per table.** `auth_app` can read and write `users` only.
  `docs_app` can read `docs_metadata` only. This stops a query bug in one area
  from reaching the other table. It does not stop a compromised container,
  which can request tokens for both.
- **`owner_id` is a foreign key with `ON DELETE CASCADE`.** The database
  refuses a document for a user who doesn't exist, and deleting a user
  removes their metadata, so access ends with the account. Cost: the user's
  S3 objects stay behind, unreachable through the app.
- **Document metadata in the same instance as users.** S3 can't filter by
  type or size across objects, so metadata needs a queryable store. Sharing
  one instance relies on the grants being right.
- **Parameterized queries** with server-side binding, as in the MVP fix.

### Documents (S3)

- **Keys are `docs/{owner_id}/{doc_id}`,** with the owner also set as a tag.
- **Block Public Access on, and a bucket policy that denies anything not over
  HTTPS.** Verified live: a request over HTTP was denied even for an admin.
  Neither controls which identities in the account can read over HTTPS.
  Block Public Access is set on the bucket only, not for the whole account,
  so the bucket setting is the only one in force.
- **The owner check is in the SQL.** `/prompt` selects metadata
  `WHERE owner_id =` the user id from the validated token, so another user's
  rows never reach the app. The S3 key is built only from that row. Verified
  live: a user's prompt attached only their own documents.
- **Unusable documents are skipped, not fatal.** A missing or forbidden
  object, one over 64 KiB, or one that isn't UTF-8 is left out and recorded
  in the audit event. Any other S3 error fails the request. The 64 KiB cap
  stops one large object from exhausting the task's memory. Cost: a
  misconfiguration that skips every document still returns 200, and only the
  audit log shows it.
- **Document names and content are not escaped** in the prompt. The tags are
  a hint to the model, not a boundary, so prompt injection through documents
  remains an accepted risk from the MVP.

## Secrets

- **Secrets Manager holds the JWT key and the Anthropic key.** Terraform
  creates the empty secrets only. Values are put from the workstation by a
  script that reads them from stdin, so they never appear in Terraform state
  or on a command line. The running process still holds both values in its
  environment.
- **No recovery window,** so the same names can be recreated after each
  teardown.

## Logging

- **Audit events go to stdout, and the `awslogs` driver ships them to
  CloudWatch in non-blocking mode.** If CloudWatch is unreachable, the app
  keeps serving and events can be lost. Availability was chosen over
  guaranteed auditing. Blocking mode would turn a CloudWatch outage into an
  app outage.
- **Audit calls are explicit in routes, not middleware,** so health probes
  don't flood the log. Failed token checks are logged in the authentication
  dependency, without trusting any claim from the token.
- **Some errors have no audit event:** database errors, connection failures
  and request validation rejections. These are failures, not access
  decisions. The access log still records the request.
- **Client IPs are not logged.** The access log shows the load balancer's
  address, so the source of scanning traffic isn't recorded.
- **Audit timestamps are UTC in ISO 8601 with a trailing `Z`**
  (`2026-12-10T03:16:18Z`), so the time zone is stated, not assumed.

## IAM

The **execution role** is used by ECS itself: it pulls the image, injects the
secrets and ships logs. The **task role** is what the app code runs as. App
code can't use the execution role, but it still holds the injected secret
values.

| Principal | Allowed | Scope | What it does not limit |
|---|---|---|---|
| Execution role | `secretsmanager:GetSecretValue` | The two secret ARNs | Any code in the container can read both values from its environment |
| Execution role | `ecr:BatchGetImage`, `ecr:GetDownloadUrlForLayer` | The one repository | Any image in that repository can be pulled |
| Execution role | `ecr:GetAuthorizationToken` | `*` (the action has no resource type) | Reading an image still needs the row above |
| Execution role | `logs:CreateLogStream`, `logs:PutLogEvents` | Any stream in the audit log group (stream names aren't known in advance) | Whoever holds the role could write false audit lines |
| Task role | `s3:GetObject` | `docs/*` only; no list, write or delete | Any code in the container can read every user's documents |
| Task role | `rds-db:connect` | `auth_app` and `docs_app` on this instance | Any code in the container can connect as either |
| Ingest role | `s3:PutObject`, `s3:PutObjectTagging` | `docs/*` only | It can write, and overwrite, under any owner's prefix |
| Ingest role | `rds-db:connect` | `ingest_app` only | What `ingest_app` may do is its grant: insert into `docs_metadata` |

Every policy was checked with the IAM policy simulator against the live
roles, with allowed and denied cases (16 of 16 matched), and then exercised
by the deployed task.

## Ingest and admin setup

- **Ingest is a local script, not an endpoint.** It stands in for a connector
  that syncs documents from a system of record under its own identity. It
  runs under a dedicated role that the container can't assume, and it refuses
  to run unless it is actually using that role, so a misconfigured profile
  can't quietly run it as an admin. It writes the object to S3 over HTTPS and
  the metadata row through the bastion tunnel with `verify-full`.
- **The operator names the owner.** The foreign key checks that the user
  exists, not that they are the right owner. Ingest stays an assumed-trusted
  boundary, as in the MVP, so it isn't threat-modeled and the diagram draws
  no trust boundary on its flows.
- **Write order: metadata row, then S3 object, then commit.** A bad owner or
  a reused id fails before anything reaches S3, and the app never sees a
  metadata row whose object isn't there.
- **Database setup goes through a temporary bastion over SSM port
  forwarding,** not a public database endpoint. The bastion has no inbound
  rules, requires IMDSv2, and exists only for setup sessions.
- **The first admin is seeded during setup** from a local prompt. The
  password is hashed locally and never appears on a command line.

## Accepted risks

- Outbound 443 to any host, plus DNS, which security groups never filter.
- The load balancer to task hop is not authenticated.
- One NAT gateway: an outage there stops the vendor calls, logging and image
  pulls.
- The audit log can lose events while CloudWatch is unreachable.
- No audit event for database errors or validation rejections.
- Client IPs are not recorded.
- The execution role's two wildcards (ECR token, log streams in one group).
- A long-lived admin key on the deploy workstation.
- The master database credential bypasses every grant.
- A compromised container can use both database roles and read every
  document.
- Orphaned S3 objects after a user is deleted.
- Ingest owner correctness rests on the operator.
- Skipped documents are visible only in the audit log.
- Prompt injection through document content.
- Image and dependency scanning is manual.
- One known High in the deployed image (`shadow`), until the next rebuild.
- Direct S3 reads are not logged (CloudTrail S3 data events are off).

The reasoning for each threat is in [threat_model.md](threat_model.md).