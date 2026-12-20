# Field acceptance protocol: Android, browsers, printers and PDF

**Document status:** execution template. No device, browser, printer or PDF result is pre-recorded. Complete this protocol against the approved release candidate in the intended deployment environment. Attach screenshots, exported files and printer evidence under the organization's controlled evidence repository; do not upload confidential evidence to public issues or source control.

## 1. Test identity and environment

| Field | Actual value (complete during execution) |
|---|---|
| Test protocol revision | __________ |
| LIMS release / commit SHA | __________ |
| Environment URL / environment ID | __________ |
| Database migration head | __________ |
| Test date/time and timezone | __________ |
| Tester / role | __________ |
| Independent reviewer | __________ |
| Test data set and authorization reference | __________ |

### Device and software inventory

| Item | Manufacturer / model / version | OS / firmware / build | Asset ID / configuration | Result |
|---|---|---|---|---|
| Android phone A | __________ | __________ | __________ | Not executed |
| Android phone B (if supported) | __________ | __________ | __________ | Not executed |
| Desktop browser A | __________ | __________ | __________ | Not executed |
| Desktop browser B | __________ | __________ | __________ | Not executed |
| PDF viewer | __________ | __________ | __________ | Not executed |
| Printer | __________ | __________ | __________ | Not executed |
| Scanner / label printer (if used) | __________ | __________ | __________ | Not executed |

Record exact browser versions and Android security patch level. The laboratory must define its supported device/browser matrix before execution.

## 2. Entry criteria

- Approved release candidate and CI evidence for Backend, Frontend and Containers are available.
- Intended-use validation plan, approved test methods, role matrix and test data are authorized.
- A non-production validation environment is available and isolated from production records.
- Test accounts exist for operator, technical reviewer, quality manager and administrator; users are distinct where separation of duties applies.
- Sample labels, report templates, acceptance limits and expected outputs are approved.
- Test evidence storage has access control, retention and backup.

Do not use real customer data unless the laboratory has approved the data use and confidentiality controls.

## 3. Android phone acceptance

For each Android device in the supported matrix, record actual outcome and evidence for every case.

| ID | Test | Acceptance criteria | Actual result / evidence |
|---|---|---|---|
| AND-01 | Open the HTTPS LIMS URL in the supported browser | Valid certificate; no mixed-content or certificate warning; correct host. | __________ |
| AND-02 | Sign in and sign out | Correct user identity; session ends on sign-out; protected pages cannot be reopened using stale state. | __________ |
| AND-03 | Navigate all required laboratory modules | Navigation remains usable at portrait width; no clipped controls or inaccessible menus. | __________ |
| AND-04 | Search and view sample, test task and report | Key identifiers and status remain readable; records are not truncated in a way that changes interpretation. | __________ |
| AND-05 | Enter a test observation using the on-screen keyboard | Labels remain associated with fields; keyboard does not hide required controls; validation errors are readable. | __________ |
| AND-06 | Rotate screen and return to portrait | No lost or duplicated saved records; layout recovers without horizontal page overflow. | __________ |
| AND-07 | Upload approved CSV/XLSX test file | File picker works; unsupported type and oversize file are rejected with clear feedback; source traceability is retained. | __________ |
| AND-08 | Open/download approved report PDF | PDF opens, text is legible, pages render and file corresponds to approved report version. | __________ |
| AND-09 | Test timeout, refresh and network interruption | No duplicate submissions or silent loss; recovery and re-authentication behavior is safe. | __________ |
| AND-10 | Directly attempt a forbidden action using a lower-privilege account | Server rejects unauthorized operation; no state mutation occurs. | __________ |

Capture screenshots without exposing passwords, tokens, customer-confidential data or personal information. If a screenshot is evidence, include device/browser details and timestamp in the controlled evidence index.

## 4. Desktop browser acceptance

Repeat for each supported browser and version.

| ID | Test | Acceptance criteria | Actual result / evidence |
|---|---|---|---|
| WEB-01 | TLS and certificate chain | Trusted chain, expected hostname, valid dates and approved TLS policy. | __________ |
| WEB-02 | Authentication and session expiry | Login, expiry and logout behave according to the approved session policy. | __________ |
| WEB-03 | Core workflows | Sample intake, custody, task assignment, result entry, technical review and report approval are usable. | __________ |
| WEB-04 | Tables and long identifiers | No hidden decision-critical fields; horizontal scrolling is discoverable where required. | __________ |
| WEB-05 | Validation and error states | Required fields, invalid values and server errors are clearly distinguished; entered data is not silently changed. | __________ |
| WEB-06 | File import | XLS, XLSX and CSV supported cases behave as specified; invalid rows and source file are traceable. | __________ |
| WEB-07 | Report revision | Approved prior version remains accessible; new revision records reason and reviewer. | __________ |
| WEB-08 | Access control | Direct URL/API access to unauthorized resources is denied. | __________ |
| WEB-09 | Browser refresh/back/forward | No duplicate state transition; sensitive data is not exposed after logout. | __________ |
| WEB-10 | Audit evidence | Critical actions show the correct actor, time, target and action details. | __________ |

## 5. PDF rendering and content acceptance

Generate PDFs only from approved validation records and approved report templates.

Check every applicable item:
- report number, revision, status and issue date are correct;
- customer/sample/product identifiers match the source record;
- optocoupler model, test item, method/specification revision and equipment identity are present as required;
- units, significant figures, rounding, limits and conformity statement match the approved decision rule;
- raw data summaries and calculated results agree with independently checked expected values;
- uncertainty statement and scope are included where applicable and not fabricated where unavailable;
- page numbering, headers/footers, table breaks, symbols, Chinese characters, fonts and special characters render correctly;
- approval identities and timestamps match actual workflow records; no blank or unsigned draft is represented as approved;
- corrected/revised report references and superseded status are clear;
- PDF is readable at 100% zoom and in the organization's approved PDF viewers;
- PDF metadata does not expose unintended local paths, tokens or confidential internal details.

| PDF test ID | Report ID/revision | Viewer/version | Page count | Content check | Rendering check | Evidence reference |
|---|---|---|---|---|---|---|
| PDF-01 | __________ | __________ | __________ | Not executed | Not executed | __________ |
| PDF-02 | __________ | __________ | __________ | Not executed | Not executed | __________ |

## 6. Printer and hard-copy acceptance

Record printer model, driver, firmware, paper type/size, tray and duplex settings. Use a non-production validation report.

| ID | Test | Acceptance criteria | Actual result / evidence |
|---|---|---|---|
| PRN-01 | Print one-page report | No clipped margins, missing characters or scaled unreadable text. | __________ |
| PRN-02 | Print multi-page report | Page order, headers, footers and page numbers are correct; no lost table rows. | __________ |
| PRN-03 | Print tables and charts | Lines, symbols, units and values remain legible in grayscale and color modes actually used. | __________ |
| PRN-04 | Duplex and paper-size options (if approved) | Content is not cut off or placed on incorrect page side. | __________ |
| PRN-05 | Compare printed copy with approved PDF | Report ID, revision, result values and approval status match exactly. | __________ |
| PRN-06 | Scan printed report back to PDF (if used) | Scan is legible, complete and correctly linked to the controlled record. | __________ |

## 7. Defects and retest

For each failed case, create a deviation record. Record severity, affected release/workflow/records, containment, root cause, corrective action, regression test, retest result and independent closure. Do not overwrite failed evidence. Retest the failed case and related cases after a fix.

| Defect ID | Failed test ID | Impact / severity | Containment | Fix / commit | Retest evidence | Independent closure |
|---|---|---|---|---|---|---|
| __________ | __________ | __________ | __________ | __________ | __________ | __________ |

## 8. Acceptance and authorization

A device/browser/printer combination is supported only when its applicable tests have been executed and reviewed. Untested combinations must be marked unsupported or pending; do not infer results from a different device.

| Role | Name / signature | Date | Decision / restrictions |
|---|---|---|---|
| Test executor | ____________________ | __________ | ____________________ |
| Technical reviewer | ____________________ | __________ | ____________________ |
| Quality manager | ____________________ | __________ | ____________________ |
| Release authority | ____________________ | __________ | ____________________ |

**Final decision:** ☐ Accepted for listed combinations  ☐ Accepted with documented restrictions  ☐ Rejected / rework required

No field acceptance is implied until the actual test results and signatures above are completed.
