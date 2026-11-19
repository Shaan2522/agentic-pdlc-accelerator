# Business Requirements Document: Digital KYC Document Upload

| Field | Value |
|---|---|
| Document | KYC_BRD_v1 |
| Version | 1.0 |
| Owner | Retail Onboarding Product Team |
| Status | Approved for build |

> Synthetic document for the HVE Assurance proof of concept. It contains no real customer,
> PAN, Aadhaar, bank-account or employee data.

## 1. Purpose

This document describes the business requirements for allowing retail customers to submit
Know Your Customer (KYC) documents through the online banking portal instead of visiting a
branch. Regulators may revise document thresholds in future; any such revision will be raised
as a formal change request.

## 2. Glossary

- **KYC document**: a proof-of-identity or proof-of-address file submitted by a customer.
- **MB**: one mebibyte, i.e. 1,048,576 bytes.

## 3. Scope

In scope: customer document upload, validation, malware scanning, secure storage, audit and
notification. Out of scope: manual back-office verification and video KYC.

## 4. Functional Requirements

### 4.1 Access Control

**REQ-010**: The customer must be authenticated with an active online-banking session before
the upload page is shown.

Acceptance criteria:

- **AC-010-01**: An authenticated customer can open the upload page.
- **AC-010-02**: An unauthenticated request to the upload endpoint returns HTTP 401.

### 4.2 Document Category

**REQ-011**: The customer shall select a document category, either Proof of Identity or Proof
of Address, before uploading a file.

Acceptance criteria:

- **AC-011-01**: An upload request without a document category is rejected with HTTP 400.

### 4.3 Document Upload

**REQ-014**: The customer shall upload KYC documents in PDF format with a maximum file size of
5 MB per file.

Acceptance criteria:

- **AC-014-01**: A valid PDF smaller than or equal to 5 MB is accepted.
- **AC-014-02**: A PDF larger than 5 MB is rejected.
- **AC-014-03**: A non-PDF document is rejected.
- **AC-014-04**: A rejected upload returns a clear validation message stating the reason.

### 4.4 Malware Scanning

**REQ-015**: Every uploaded document must be scanned for malware before it is written to
document storage.

Acceptance criteria:

- **AC-015-01**: A clean document is stored after a successful scan.
- **AC-015-02**: An infected document is rejected and is never written to storage.

### 4.5 Secure Storage

**REQ-016**: Stored KYC documents must be encrypted at rest using AES-256.

Acceptance criteria:

- **AC-016-01**: Every stored document object has AES-256 server-side encryption enabled.

### 4.6 Upload Performance

**REQ-017**: The system should upload documents quickly so that customers do not abandon the
journey.

### 4.7 Notification

**REQ-018**: The customer shall receive an email notification confirming receipt of each
successfully uploaded document within 5 minutes.

Acceptance criteria:

- **AC-018-01**: A confirmation email is queued for every successful upload.
- **AC-018-02**: The confirmation email is sent within 5 minutes of the upload completing.

### 4.8 Audit Trail

**REQ-019**: The system shall record an audit event for every upload attempt, including the
customer reference, timestamp, file hash and validation outcome.

Acceptance criteria:

- **AC-019-01**: Each accepted or rejected upload attempt produces exactly one audit event.

### 4.9 Data Retention

Uploaded KYC documents must be retained for seven years after account closure and then
securely deleted.

### 4.10 Accessibility

The upload page must be fully operable using only a keyboard.

## 5. Assumptions

- Customers use a supported desktop or mobile browser.
- The existing online-banking session service is reused for authentication.
