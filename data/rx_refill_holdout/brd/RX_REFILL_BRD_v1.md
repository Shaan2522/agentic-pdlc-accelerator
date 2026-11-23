# Online Prescription Refills — Business Requirements

| Field | Value |
|---|---|
| Document | RX_REFILL_BRD_v1 |
| Version | 1.0 |
| Owner | Community Pharmacy Digital Services |
| Status | Baselined |

> All names, prescription numbers and dates in this document are synthetic. It describes a
> fictional pharmacy chain and contains no patient data.

## 1. Background

Patients of the pharmacy currently re-order repeat medication by phone or at the counter. This
project lets them request a refill of an existing prescription from the patient portal and collect
it from their chosen branch. Under most dispensing agreements the pharmacy must absorb the cost of
any refill it dispenses before the payer's permitted date, which is why the timing rules below
matter to the business.

## 2. Terms

- **Supply end date**: the date of the last fill plus the days' supply dispensed at that fill.
- **Controlled medication**: a medicine flagged as controlled on the prescription record.
- **Day**: a calendar day in the dispensing branch's local time.

## 3. Out of scope

New prescriptions, home delivery, and payment are handled by other teams.

## 4. Requirements

### 4.1 Patient identity

**REQ-101**: Before a refill request is accepted, the patient must confirm a date of birth that
matches the prescription record.

- **AC-101-01**: A refill request whose date of birth matches the prescription record is accepted for further checks.
- **AC-101-02**: A refill request whose date of birth does not match is refused with the reason "identity-mismatch".

### 4.2 Remaining refills

**REQ-102**: The system shall refuse a refill when the prescription has no refills remaining and
shall decrease the remaining count each time a refill is accepted.

- **AC-102-01**: A request against a prescription with zero refills remaining is refused.
- **AC-102-02**: An accepted request reduces the prescription's refills remaining by exactly one.

### 4.3 Early-refill window

**REQ-103**: A patient may request a refill no earlier than 7 days before the current supply end
date.

- **AC-103-01**: A request made exactly 7 days before the supply end date is accepted.
- **AC-103-02**: A request made 8 or more days before the supply end date is refused as too early.
- **AC-103-03**: A too-early refusal tells the patient the earliest date on which the refill can be requested.

### 4.4 Controlled medications

**REQ-104**: Every refill of a controlled medication shall be reviewed by a pharmacist before it
can be prepared for pickup.

- **AC-104-01**: An accepted refill of a controlled medication is placed in the pharmacist review queue rather than sent straight to preparation.
- **AC-104-02**: A controlled-medication order cannot be marked ready for pickup until a pharmacist has signed it off.

### 4.5 Ready-for-pickup notification

**REQ-105**: When an order is ready for pickup, the patient shall be notified on their preferred
channel (SMS or email).

- **AC-105-01**: When an order becomes ready, one notification is queued on the patient's preferred channel.
- **AC-105-02**: No notification is queued for a patient who has opted out of pickup messages.

### 4.6 Pickup hold

**REQ-106**: A ready order shall be held at the branch for 10 days. An order not collected by then
is returned to stock and the refill is given back to the prescription.

- **AC-106-01**: An order on the 10th day after it became ready is still held for the patient.
- **AC-106-02**: An order still uncollected after its 10th day is returned to stock and the prescription's refills remaining goes up by one.

### 4.7 Decision audit

**REQ-107**: The system shall keep an audit entry for every refill decision, holding the
prescription number, the deciding actor (system or pharmacist), the time and the outcome.

- **AC-107-01**: Each accepted or refused refill request produces exactly one audit entry.

### 4.8 Ease of use

**REQ-108**: The refill journey should be simple enough for older patients to complete without
help.

### 4.9 Prescription expiry

**REQ-109**: A refill shall not be accepted against a prescription that has expired.

- **AC-109-01**: A request made after the prescription's expiry date is refused.
- **AC-109-02**: A request made on the expiry date itself is accepted.

### 4.10 Notification privacy

Pickup notifications must not reveal the name of the medication.

### 4.11 Service hours

The patient portal must accept refill requests at any hour, including weekends and public
holidays.

## 5. Approvals

Signed off by the Digital Services product owner and the Superintendent Pharmacist's office.
