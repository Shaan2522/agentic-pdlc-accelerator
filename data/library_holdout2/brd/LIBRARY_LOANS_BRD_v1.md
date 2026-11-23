# Lending Services: Online Borrowing and Holds — Business Requirements

| Field | Value |
|---|---|
| Document | LIBRARY_LOANS_BRD_v1 |
| Version | 1.0 |
| Owner | Lending Services Working Group, Riverbend Public Library (fictional) |
| Status | Signed off for delivery |

> Synthetic document. The library, its branches and every member referenced here are invented.
> Contact addresses use the example.invalid domain.

## 1. Background

Riverbend Public Library runs five branches and a self-service kiosk at each. Members currently
phone or visit a branch to renew items or join a waiting list. This release moves borrowing
rules, renewals, holds and member notices into the new circulation service so that the same rules
apply at the desk, at the kiosk and in the online account. Members should return items in the
condition in which they borrowed them.

## 2. Terms

- **Member**: a person holding a valid library card.
- **Item**: a single physical copy with its own barcode.
- **Loan**: one item checked out to one member.
- **Hold**: a member's place in the waiting list for a title.
- **Opening day**: a calendar day on which the member's pickup branch is open.

## 3. Out of Scope

Inter-library loans, e-book lending and payment of fines by card are delivered by other
projects.

## 4. Requirements

### 4.1 Signing In

**REQ-201**: A member must sign in with their library card number and PIN before they can borrow,
renew or place a hold online.

- **AC-201-01**: A member who enters a valid card number and matching PIN is signed in.
- **AC-201-02**: After 5 consecutive incorrect PIN entries the card is locked for online use for
  30 minutes.

### 4.2 Loan Limit

**REQ-202**: A member may have no more than 8 items on loan at any one time.

- **AC-202-01**: A member with 7 items on loan can check out one more item.
- **AC-202-02**: A member with 8 items on loan is refused a further checkout.
- **AC-202-03**: The refusal tells the member the maximum number of items allowed.

### 4.3 Loan Period

**REQ-203**: The standard loan period is 21 days. If the due date falls on a day the branch is
closed, the item is due on the next opening day.

- **AC-203-01**: An item checked out today is due 21 days later.
- **AC-203-02**: A due date that falls on a closure day moves to the next opening day.

### 4.4 Renewals

**REQ-204**: A member may renew an item up to 2 times. Each renewal extends the due date by 21
days from the current due date. An item on which another member has placed a hold cannot be
renewed.

- **AC-204-01**: A renewal moves the due date 21 days past the current due date.
- **AC-204-02**: A third renewal of the same loan is refused.
- **AC-204-03**: A renewal is refused while another member holds the title.

### 4.5 Overdue Fines

**REQ-205**: An overdue item accrues a fine of 0.25 per day, up to a maximum of 10.00 per item.

- **AC-205-01**: An item returned 4 days late carries a fine of 1.00.
- **AC-205-02**: The fine on a single item never exceeds 10.00, however late it is.

### 4.6 Borrowing Block

**REQ-206**: A member whose unpaid fines exceed 15.00 cannot check out or renew items until the
balance is reduced to 15.00 or less.

- **AC-206-01**: A member owing 15.01 is refused a checkout.
- **AC-206-02**: A member owing exactly 15.00 can check out.

### 4.7 Holds Queue

**REQ-207**: Holds on a title are served in the order they were placed. A returned item is kept
at the pickup desk for the first member in the queue for 7 days.

- **AC-207-01**: When an item with holds is returned it is assigned to the earliest hold.
- **AC-207-02**: A hold not collected within 7 days lapses and the item passes to the next
  member in the queue.

### 4.8 Member Notices

**REQ-208**: The service shall email the member when a held item is ready for pickup and shall
send a courtesy reminder 3 days before each loan's due date.

- **AC-208-01**: An email is queued when an item is assigned to a member's hold.
- **AC-208-02**: A courtesy reminder is queued exactly 3 days before the due date.

### 4.9 Catalogue Search

**REQ-209**: Catalogue search should feel fast and be easy for members of all ages to use.

### 4.10 Reading History

Loan history must be deleted 30 days after an item is returned unless the member has opted in to
keeping their reading history.

### 4.11 Kiosk Receipts

Self-service kiosks must offer a printed or emailed receipt that lists the due date of every item
checked out in the session.

## 5. Assumptions

- The existing member database remains the source of card numbers and PINs.
- Branch closure days are maintained by branch staff in the circulation calendar.
