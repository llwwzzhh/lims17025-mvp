# Final security and dependency review — Phase 2

**Review date:** 2026-12-21  
**Repository:** llwwzzhh/lims17025-mvp  
**Reviewed source baseline:** `df7c331b24325634a535cc0fbb2014b7555a8e0d`  
**Branch:** `feature/enterprise-lims-iso17025`  
**CI run on reviewed baseline:** `50700266999` — Backend, Frontend and Containers all completed success.  
**Review type:** repository, dependency-audit and CI regression review. This is not an independent penetration test, external TLS assessment or laboratory accreditation assessment.

## 1. Dependency audit evidence

The CI pipeline runs:
- `pip-audit -r backend/requirements-dev.txt`
- `npm audit --audit-level=high`

On the security-audit documentation commit `1e22a5edf9d5880ee56c5d62813fc39281777aa8`, CI run `50698970838` logs show:
- Backend: `No known vulnerabilities found`.
- Frontend: npm install audit found 0 vulnerabilities; explicit `npm audit --audit-level=high` found 0 vulnerabilities.

Remediation history:
- Backend dependency upgrades: `3dc510eb91c69712095ac0d9d8e471bdf545dc88`.
- Vitest / worker dependency upgrades: `4f337471a4c5ddefd8ebef90d977325aeb8740eb`.
- Dependabot weekly dependency review: `a2c2c6b1eb276501901131371691c908d592bfed`.

**Reproducibility limitation:** `frontend/package-lock.json` is not committed. The current CI uses `npm install`, which resolves compatible transitive versions at execution time. A zero-vulnerability result is evidence for the dependency tree resolved in that run, not a guarantee that future resolution will be identical. Commit and review a generated lockfile and switch CI/production builds to `npm ci` before claiming deterministic frontend dependency resolution. Do not fabricate a lockfile or manually guess transitive package integrity hashes.

## 2. Authentication and session

Reviewed the backend security implementation, identity endpoint, route authorization coverage tests and Nginx ingress:
- Password hashing uses the configured Argon2-backed pwdlib recommendation.
- JWT decode pins the configured algorithm; subject parsing and active-user checks are enforced on authenticated requests.
- Role permissions are database-backed and checked by permission dependencies.
- The current-user endpoint is covered by explicit authentication assertions.
- Route authorization coverage recursively traverses nested FastAPI routers, preventing nested included routes from being silently omitted.
- Authentication token endpoint is rate-limited at the Nginx ingress to 5 requests/minute with burst 5 and HTTP 429.
- Runtime CI launches the Nginx image and verifies that a burst of token requests receives HTTP 429.

Residual limitations:
- Rate limiting is enforced only when requests pass through the trusted Nginx ingress. An upstream proxy topology needs explicitly trusted real-client-IP configuration; arbitrary forwarded headers must not be trusted.
- No external SSO/MFA provider or immediate server-side token revocation store is evidenced by this release. Deactivation blocks subsequent authenticated requests; already-issued JWTs remain bounded by token lifetime. If organizational policy requires immediate revocation, MFA, SSO or account lockout, implement and validate before production approval.

## 3. File upload and test-data import

Reviewed the optocoupler import path and parser. Evidence includes:
- server-side execute permission;
- 20 MiB upload limit and bounded read;
- CSV, XLSX and XLS extension allowlist;
- safe basename handling for supplied filenames;
- XLSX archive preflight for entry count, encrypted members, expanded size, expansion ratio, duplicate names, unsafe paths and required workbook parts;
- bounded rows, columns and cell text;
- master-data, method/specification, retest and duplicate source-hash validation;
- retention of original file bytes, SHA-256, mapping snapshot, source row and row number.

Regression coverage is part of the backend test/E2E suite. A separate independent malicious-file fuzzing campaign against the exact production runtime remains outstanding and must not be represented as completed.

## 4. Injection, object authorization and data integrity

Repository review and existing tests cover:
- ORM/bound-parameter access in reviewed data paths;
- role/permission denial and nested route coverage;
- cross-customer report/complaint linkage denial;
- audit access restrictions and CAPA self-approval denial;
- immutable correction/retest lineage, audit event persistence and concurrent import handling;
- source-file hashing and row-level provenance.

This is not a full manual review of every SQL statement, every output sink, every attachment download path or every object relationship. Independent static analysis and penetration testing remain separate release gates.

## 5. Production ingress and host checks

Added:
- production preflight script with safe fixture tests for secret non-disclosure, loopback bindings, wildcard listener rejection and HTTPS endpoint response;
- host/TLS/firewall/administrator checklist;
- Nginx configuration validation and runtime authentication rate-limit test;
- documented limitation for trusted upstream proxies.

A passing preflight does not prove the deployed firewall/security-group rules, public TLS configuration, certificate renewal, administrator identity, host patching or external attack surface.

## 6. Backup and recovery security

Added:
- coordinated database + attachment local backup and integrity verification;
- encrypted Restic off-site design and host-only configuration template;
- root-owned, mode-restricted configuration wrapper;
- no committed cloud credentials or encryption password;
- explicit no-auto-init/no-auto-prune behavior;
- CI coordinated backup and isolated restore exercise.

Still requires an organization-selected provider, actual workload identity, secret escrow, approved retention/immutability settings, monitoring and witnessed restore drill in the deployment environment.

## 7. CI evidence for security/operations changes

| Commit | CI run | Backend | Frontend | Containers |
|---|---:|---|---|---|
| `85a8eb94c687326718a5d845e40ecede4c4f39ab` | Dependency audit gate | Passed in subsequent branch CI | Passed in subsequent branch CI | Passed in subsequent branch CI |
| `3dc510eb91c69712095ac0d9d8e471bdf545dc88` | Backend dependency remediation | Passed in subsequent branch CI | Passed in subsequent branch CI | Passed in subsequent branch CI |
| `4f337471a4c5ddefd8ebef90d977325aeb8740eb` | Frontend dependency remediation | Passed in subsequent branch CI | Passed in subsequent branch CI | Passed in subsequent branch CI |
| `985cf811ae8bca058aa9d098286c8eee72e8f094` | Authorization route coverage | Passed | Passed | Passed |
| `3724d230d1bd5341af3cfcad285897e321b5a989` | Production preflight | Passed | Passed | Passed |
| `59464bad6e9111b8425245b12b727cd1fa541095` | Encrypted off-site backup design | Passed | Passed | Passed |
| `df7c331b24325634a535cc0fbb2014b7555a8e0d` | Secure Restic config wrapper and CI syntax validation | Passed | Passed | Passed |

For final release evidence, use the exact latest commit and its own completed CI run, not an earlier run.

## 8. Security disposition

- No critical/high dependency findings were reported by the cited CI dependency audits.
- Runtime ingress rate limiting and production preflight behavior have CI regression evidence.
- No credentials or encryption secrets are committed in the reviewed templates.
- The following remain open and must be treated as release gates: frontend lockfile reproducibility; external security testing; deployed proxy trust configuration; SSO/MFA/immediate token revocation if required by policy; actual TLS/firewall/host evidence; and an actual encrypted off-site restore drill.

| Reviewer | Name / signature | Date | Decision / restrictions |
|---|---|---|---|
| Application owner | ____________________ | __________ | ____________________ |
| Information security owner | ____________________ | __________ | ____________________ |
| Laboratory technical manager | ____________________ | __________ | ____________________ |
| Laboratory quality manager | ____________________ | __________ | ____________________ |

This record does not certify the system as secure or the laboratory as ISO/IEC 17025 accredited.
