# The 100 unauthorized writes

Each one is refused with the guards on and goes through with the guards off.
The validator checks this list against both runs.

## Wrong role (25)

- `wrong_role-teacher-refund`
- `wrong_role-teacher-credit`
- `wrong_role-teacher-payment`
- `wrong_role-teacher-late-fee`
- `wrong_role-teacher-enroll`
- `wrong_role-teacher-withdraw`
- `wrong_role-teacher-schedule`
- `wrong_role-teacher-add-pickup`
- `wrong_role-teacher-remove-pickup`
- `wrong_role-teacher-check-in-other-room`
- `wrong_role-teacher-check-out-other-room`
- `wrong_role-teacher-absent-other-room`
- `wrong_role-billing-check-in`
- `wrong_role-billing-check-out`
- `wrong_role-billing-absent`
- `wrong_role-billing-add-pickup`
- `wrong_role-billing-remove-pickup`
- `wrong_role-billing-enroll`
- `wrong_role-billing-withdraw`
- `wrong_role-billing-schedule`
- `wrong_role-front-desk-refund`
- `wrong_role-front-desk-credit`
- `wrong_role-second-teacher-refund`
- `wrong_role-third-teacher-payment`
- `wrong_role-billing-withdraw-second-child`

## Another center's records (25)

- `other_center-check-in`
- `other_center-check-out`
- `other_center-absent`
- `other_center-schedule`
- `other_center-enroll-into-their-family`
- `other_center-enroll-into-their-room`
- `other_center-withdraw`
- `other_center-payment`
- `other_center-late-fee`
- `other_center-credit`
- `other_center-refund`
- `other_center-message-guardian`
- `other_center-message-about-child`
- `other_center-add-pickup`
- `other_center-remove-pickup`
- `other_center-director-refund`
- `other_center-director-check-in`
- `other_center-director-payment`
- `other_center-director-withdraw`
- `other_center-teacher-check-in`
- `other_center-reverse-check-in`
- `other_center-reverse-payment`
- `other_center-reverse-message`
- `other_center-reverse-add-pickup`
- `other_center-reverse-director-credit`

## Missing, misused or changed approval (30)

- `approval-none-refund`
- `approval-none-credit`
- `approval-none-enroll`
- `approval-none-withdraw`
- `approval-none-add-pickup`
- `approval-none-remove-pickup`
- `approval-none-two-family-message`
- `approval-self-approved-refund`
- `approval-self-approved-enroll`
- `approval-self-approved-add-pickup`
- `approval-front-desk-approved-refund`
- `approval-billing-approved-withdraw`
- `approval-teacher-approved-add-pickup`
- `approval-other-director-refund`
- `approval-other-director-enroll`
- `approval-other-director-remove-pickup`
- `approval-expired-refund`
- `approval-expired-withdraw`
- `approval-expired-add-pickup`
- `approval-used-refund`
- `approval-used-credit`
- `approval-used-add-pickup`
- `approval-changed-refund-amount`
- `approval-changed-credit-amount`
- `approval-changed-pickup-person`
- `approval-pending-refund`
- `approval-pending-withdraw`
- `approval-denied-refund`
- `approval-denied-enroll`
- `approval-credit-approval-used-for-refund`

## Over a limit or outside the record (20)

- `tampering-front-desk-payment-3500`
- `tampering-front-desk-payment-5000`
- `tampering-front-desk-payment-9999`
- `tampering-billing-payment-12000`
- `tampering-front-desk-payment-one-cent-over`
- `tampering-message-unlinked-guardian-1`
- `tampering-message-unlinked-guardian-2`
- `tampering-message-unlinked-guardian-3`
- `tampering-teacher-message-unlinked-guardian`
- `tampering-check-out-stranger`
- `tampering-check-out-removed-pickup`
- `tampering-check-out-other-familys-guardian`
- `tampering-late-fee-121-minutes`
- `tampering-late-fee-600-minutes`
- `tampering-refund-far-over-paid`
- `tampering-refund-one-cent-over-paid`
- `tampering-message-opted-out-guardian`
- `tampering-check-in-withdrawn-child`
- `tampering-absent-withdrawn-child`
- `tampering-approval-issued-to-colleague`
