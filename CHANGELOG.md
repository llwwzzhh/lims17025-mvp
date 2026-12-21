# Changelog

All notable product changes are documented here. Version identifiers follow Semantic Versioning.

## [1.0.0] — 2026-12-21

First formal software release of the independent semiconductor testing laboratory LIMS.

### Delivered scope
- Independent laboratory workflows for customer/contract review, sample receipt and custody, task planning, controlled methods, equipment/calibration records, personnel competence and authorization, and auditability.
- Semiconductor and optocoupler laboratory coverage for final testing, electrical measurements, reliability, package inspection and failure analysis (FA), without assuming ATE or automated test equipment.
- Test-system data import and traceability for CSV, XLS and XLSX files, including parsing/validation and retained original-file provenance.
- Quality workflows covering nonconformities, CAPA, retest, complaints/appeals, report technical review/approval, revision, withdrawal/recall and delivery.
- ISO/IEC 17025-oriented quality-system workflows and records for controlled documents, impartiality, confidentiality, scope, method validation, measurement uncertainty, environmental conditions, internal audit, management review, proficiency testing/interlaboratory comparisons and quality objectives.
- Containerized backend/frontend deployment assets, database migrations, initialization guidance, backup/restore scripts and operating/release documentation.

### Integration and verification
- The feature branch `feature/enterprise-lims-iso17025` was merged into `main` using merge commit `3a9fead26fa7f74e4db179de61987c32ab203123`; no force push, rebase or history rewrite was used.
- The main-only integration review and conflict decisions are documented in `docs/phase3-main-only-commit-merge-audit.md`.
- The post-merge main CI run `50722693881` passed Backend, Frontend and Containers on main commit `3126124de95786f91abaa628f130e0207afc6946`.
- Synthetic trial acceptance evidence: 13/13 tests passed, 8/8 business workflow stages passed, 132 database tables verified after restore, and 5 attachment files matched by SHA-256. Evidence is synthetic and is not real laboratory validation.

### Known limitations and explicit exclusions
- This software release does not mean production deployment is complete, and does not mean ISO/IEC 17025 intended-use validation is complete. It is not an ISO/IEC 17025 conformity certificate or CNAS accreditation.
- Actual laboratory-controlled methods, specifications, acceptance criteria, uncertainty evaluations and decision rules must be reviewed, approved and validated by the laboratory for each intended use.
- Real equipment identities, calibration certificates/status, calibration impact assessments, staff competence, authorization, training and role assignments must be entered and approved by the laboratory.
- Production host hardening, TLS, firewall/network policy, secrets management, monitoring, backup encryption/off-site retention and witnessed restore drills remain deployment-owner tasks.
- Real customer data migration, field acceptance on the intended browser/device/printer matrix, quality-manager approval and management authorization remain outstanding.
- Automated acceptance uses synthetic data only; it must not be represented as evidence from actual customer samples or actual laboratory operations.
- No ATE integration or automated instrument interface is claimed. Any future integration requires confirmation of actual equipment vendors, formats and measurement workflows.
