# Cloud Threat Model

This covers only what the AWS deployment adds or changes. The local design's
STRIDE model is in the [MVP repo](https://github.com/sninic/threat-modeled-api) and is not repeated here.

Each row has three parts: what an attacker can do, what specifically stops
them, and what is left over. "Live" means observed in a deployed session.
"AWS docs" means documented by AWS but not tested here.

## Threats

| # | Threat | STRIDE | What an attacker can do | What stops them | What remains | OWASP API |
|---|---|---|---|---|---|---|
| 1 | Dependency RCE in the container | Tampering | A malicious or compromised Python package runs as the app user, reads the JWT signing key and Anthropic key from the environment, and uses the task role to reach the database as `auth_app` and `docs_app` and to read every object under `docs/*`. | Nothing here stops the code from running (dependency and image scans are manual), but the task role limits it to `s3:GetObject` on `docs/*` and those two database roles (live 2026-12-14), so it can't change or delete documents in S3, insert metadata rows, or use the execution or ingest roles. | It can still read every user's documents and password hashes, forge a token for any user until the JWT key is rotated, delete users and by cascade their metadata rows, and send data out, because 443 is open to any host and security groups don't filter DNS to the VPC resolver (AWS docs). | N/A |
| 2 | SSRF and the network layer | Tampering | An attacker who can make the app request a URL of their choosing sends data to their own host on 443, or, if they also learn the per-task credential path from the container's environment (AWS docs), fetches the task role's temporary credentials from the ECS endpoint (`169.254.170.2`). | The only control is in the application: no route builds an outbound URL from request input, because the vendor SDK uses its fixed base URL and the S3 bucket and RDS host come from startup config. | The network would not stop a later feature that fetches by URL, because the 443 rule allows any host and security groups don't filter the ECS endpoint, and stolen credentials could read `docs/*` from outside the VPC until they expire because the bucket policy has no VPC condition. | API7:2023 (SSRF) |
| 3a | ALB → task hop: reading traffic | Information Disclosure | An attacker who can change the VPC's networking through IAM access to the account, or who has compromised AWS's side (passive sniffing of another interface's traffic isn't possible in a VPC), gets onto the ALB → task path and reads bearer tokens, refresh cookies, prompts, and document content in responses. | The target group's `protocol = "HTTPS"` has the ALB re-encrypt each request to a self-signed certificate the container generates at startup, which gives confidentiality and integrity against a passive observer but no authentication of the task (leg carried live traffic 2026-12-14). | Because the ALB doesn't validate the target's certificate, an attacker who can actively interpose can present their own certificate and read or alter the traffic, limited only by IAM on the account and the accepted AWS platform-level trust. | API8:2023 (Misconfig) |
| 3b | ALB → task hop: bypassing the ALB | Spoofing | An attacker with a foothold in the VPC sends requests straight to the task on port 8000, posing as the ALB to skip the protections the ALB applies. | The `ecs` SG's only inbound rule allows port 8000 from sources carrying the `alb` SG, so only network interfaces in that group can reach the task (rule verified 2026-09-19; the ALB reached the task through it 2026-12-14; refusal of any other source not tested). | The rule trusts SG membership, not the ALB itself, so anyone with `ec2:ModifyNetworkInterfaceAttribute`, `ec2:RunInstances`, or `ec2:AuthorizeSecurityGroupIngress` can put an interface in the `alb` group or widen the rule, though every route except `/health`, `/login`, and `/refresh` (which authenticates with the refresh cookie) still requires a valid JWT and the bypass costs only `drop_invalid_header_fields`. | API8:2023 (Misconfig) |
| 4 | S3 misconfiguration bypasses the owner check | Information Disclosure | Anyone who gains `s3:GetObject` on the bucket, through a loosened bucket policy or an over-broad IAM policy, reads documents straight from S3 and never meets the `owner_id` check, which exists only in the app's `/prompt` query. | Block Public Access (all four settings, live 2026-09-20) rejects public bucket policies and public ACLs, the bucket policy contains no Allow, and the task role is the only workload role granted read, on `docs/*` only. | Block Public Access doesn't stop a bucket policy that names a specific outside account or an IAM policy inside this account, nothing detects that drift, and a direct read would be missing from the app's audit log and, by default, from CloudTrail (AWS docs). | API8:2023 (Misconfig) |

Rows 1 and 2 update the MVP's dependency-RCE and SSRF rows for the cloud.
Rows 3a, 3b and 4 are new.

## Checks behind the rows (2026-12-17)

- **Row 1:** the deployed image has one known local privilege escalation
  (`shadow`, found by a Docker Scout scan, accepted until the next rebuild;
  see the design decisions, Compute and image). It needs code already
  running in the container, which is this row's starting point, and root
  adds little to what that code can already do.
- **Row 2:** in the code, the vendor client sets no base URL, and
  `ANTHROPIC_BASE_URL` (which the SDK reads if set) is set nowhere in the
  app, the Terraform, the Dockerfile or the entrypoint.
- **Row 4:** in the account, no CloudTrail trail or event data store records
  S3 data events, so direct reads are not logged at all. Block Public Access
  is set on the bucket only, not for the account.

## How local controls map to the cloud

| Local control | Cloud equivalent | Evidence |
|---|---|---|
| `.env` file with restricted permissions holding the JWT key and vendor key | Secrets Manager + IAM; the values are still in the process environment once injected | Execution role can read both secrets and the task role can't (policy simulator); values injected at task start |
| Append-only local log file | CloudWatch Logs via stdout and the `awslogs` driver (non-blocking, fails open); only the execution role can write the log group | Audit events read back from CloudWatch; task role denied (policy simulator) |
| SQLite file permissions | RDS security group, IAM database authentication and per-table grants; S3 bucket policy and a task role scoped to `docs/*` | Grants checked live; the task connected as both database roles and read S3 |

## Hardening not done

Each of these was considered and deferred. Each would need another deploy
to verify.

- A bucket policy that refuses the task role's reads unless they come through
  the S3 VPC endpoint (row 2's stolen-credentials path).
- Route 53 Resolver DNS Firewall plus an egress allowlist (row 1's
  exfiltration paths).
- CloudTrail S3 data events on the docs bucket (row 4's unlogged reads).
- Before any feature that fetches a URL: allow https only to listed hosts,
  refuse private, loopback and link-local addresses after resolving the name,
  and handle redirects. A security group can't block the ECS credentials
  endpoint, so this check has to be in the app.