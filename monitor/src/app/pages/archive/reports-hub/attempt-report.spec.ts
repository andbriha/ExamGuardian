import { checkInLabel, verdictLabel } from './attempt-report';

describe('Attempt check-in history', () => {
  it('distinguishes examiner review, automatic checks, missing data and development bypass', () => {
    expect(checkInLabel({checkInMethod:'ManualExaminerReview'})).toBe('Manual examiner review');
    expect(verdictLabel('ManualCheckInApproved')).toBe('Manual check-in approved');
    expect(checkInLabel({checkInMethod:'Automatic'})).toBe('Automatic identity check');
    expect(checkInLabel({identityVerificationSkipped:true})).toContain('DEV');
    expect(checkInLabel({checkInMethod:'AccountOnly'})).toContain('no biometric check');
    expect(checkInLabel({})).toContain('unavailable');
  });
});
