# Production security and release preflight checklist

This checklist is for a single independent laboratory deployment. It is an operational control aid, not a penetration-test report or an ISO/IEC 17025 accreditation claim. Complete it with the infrastructure/security owner and laboratory quality manager before production use and after material infrastructure changes.

## 1. Automated host preflight

On the deployment host, from the checked-out release directory:

~~~bash
chmod 600 .env
LIMS_PUBLIC_URL=https://lims.example.invalid bash scripts/preflight-production.sh
~~~

Replace the example URL with the actual approved public URL. The script never prints secret values. It checks production mode, secret placeholders and minimum lengths, .env permissions and Git exclusion, loopback Compose bindings, Docker/Compose availability, wildcard listeners on database/API/web ports, and a verified HTTPS request.

A successful script does not prove firewall policy, proxy configuration, administrator identity, TLS quality, vulnerability remediation or organizational approval. It deliberately reports that manual checks remain mandatory.

## 2. Host hardening

| Check | Required control | Actual evidence / owner / date |
|---|---|---|
| Host OS | Supported Linux release; security updates enabled; reboot policy defined; host monitoring where required. | __________ |
| Administrator access | Named individual accounts; MFA for remote administration; SSH keys; no shared root login; sudo access reviewed. | __________ |
| SSH exposure | Restrict source CIDRs/VPN; disable password login and root login where supported; monitor failed logins. | __________ |
| Firewall | Default-deny inbound; permit only approved HTTPS ingress and restricted administration; do not expose PostgreSQL 5432, API 8000 or web 5173 publicly. | __________ |
| Docker | Limit Docker group/socket access; Docker socket access is effectively root; patch Engine/Compose; review images and mounted volumes. | __________ |
| Filesystem | Protect .env, backup directories, attachment volume, secrets and logs; use least privilege and appropriate disk encryption. | __________ |
| Time | Enable trusted NTP/time synchronization; document timezone and timestamp handling. | __________ |
| Monitoring | Alert on disk exhaustion, service health, authentication anomalies, failed backups, missing off-site snapshots and certificate expiry. | __________ |
| Incident response | Define escalation, containment, evidence preservation, credential rotation and recovery responsibilities. | __________ |

Example UFW policy (adapt SSH source restrictions to the organization's network; do not paste blindly into a remote session without an approved recovery path):

~~~bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from <approved-admin-cidr> to any port 22 proto tcp
sudo ufw allow 443/tcp
sudo ufw deny 5432/tcp
sudo ufw deny 8000/tcp
sudo ufw deny 5173/tcp
sudo ufw status verbose
~~~

If the host uses nftables, firewalld or a cloud security group instead, retain the effective ruleset and prove the same ingress restrictions. Do not enable competing firewall managers without an approved design.

## 3. TLS reverse proxy and ingress

- Use a maintained reverse proxy or managed ingress with a certificate for the actual LIMS hostname.
- Require HTTPS; redirect HTTP to HTTPS; use TLS 1.2/1.3 only and approved cipher suites.
- Validate certificate chain, hostname, validity dates, renewal automation and expiry alerts.
- Set HSTS only after HTTPS is stable and subdomain policy is understood.
- Preserve request host and scheme headers; do not trust arbitrary client-supplied forwarded headers.
- Apply request body size/time limits compatible with approved import size and long-running report operations.
- Restrict API documentation and administrative surfaces according to policy.
- Do not publish PostgreSQL or Docker socket. Keep Compose service ports bound to loopback.
- Verify the proxy's API forwarding, client-side route fallback, timeout behavior, error pages and security headers.

Record proxy product/version, configuration revision, certificate issuer/serial/expiry, TLS scan result and approver: ____________________.

## 4. Secrets and identity

- Generate unique random database and JWT secrets for each environment.
- Keep secret values in an approved secrets manager or protected host-only environment file; never in Git, tickets, screenshots or command history.
- Set .env mode 0600 and verify it is not tracked.
- Restrict initial administrator bootstrap to a controlled operator; do not leave bootstrap credentials or shared accounts.
- Use named staff accounts and least-privilege roles; review role grants and privileged accounts periodically.
- Require separation between test operator, technical reviewer and report approver where procedure requires it.
- Define token lifetime, logout/session expiry, password reset, compromised-account disabling and secret rotation procedures.
- Revoke access promptly for leavers and role changes.

## 5. Application and data security

- Review current dependency audit results for backend runtime, backend development/test and frontend dependencies. Resolve critical/high findings or document approved compensating controls and deadlines.
- Verify import/upload limits, extension/content validation, malformed workbook rejection, duplicate file handling, source hash and row provenance.
- Test path traversal, filename/header injection, oversized requests, malformed ZIP/XML workbook structures and unsupported content.
- Test direct API authorization for every role and object family, including cross-customer references, attachments, reports, audit events and administration.
- Verify SQL access uses parameterized ORM statements; review raw SQL and dynamic identifiers separately.
- Verify output escaping and safe file download headers; do not render uploaded filenames or imported cells as trusted HTML.
- Review authentication error behavior, brute-force protections at ingress, token expiry, inactive-user rejection and secret handling.
- Review logs for credential/token leakage and confidential data over-collection.
- Record independent security review, findings, remediation commits and retest evidence.

## 6. Release gate

| Gate | Evidence required | Status / evidence ID |
|---|---|---|
| Exact release commit | Immutable commit SHA and reviewed change record | __________ |
| CI | Backend, Frontend and Containers jobs all completed success on exact SHA | __________ |
| Dependency audit | pip-audit and npm audit reports; no unaccepted critical/high findings | __________ |
| Host preflight | Successful preflight output plus manual checklist | __________ |
| TLS / firewall | External scan and effective firewall/security-group evidence | __________ |
| Backup | Local coordinated database+attachment backup, manifest verification and encrypted off-site snapshot | __________ |
| Restore | Isolated end-to-end restore evidence with hashes and application checks | __________ |
| Intended-use validation | Approved validation protocol, executed evidence and deviation closure | __________ |
| Training | Role-specific training and competency evidence | __________ |
| Quality approval | Signed release approval and limitations | __________ |

## 7. Sign-off

| Role | Name / signature | Date | Decision / restrictions |
|---|---|---|---|
| Infrastructure owner | ____________________ | __________ | ____________________ |
| Information security owner | ____________________ | __________ | ____________________ |
| Laboratory technical manager | ____________________ | __________ | ____________________ |
| Laboratory quality manager | ____________________ | __________ | ____________________ |
| Release authority | ____________________ | __________ | ____________________ |

Do not mark production release approved until actual evidence and signatures are complete.
