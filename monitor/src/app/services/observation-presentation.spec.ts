import { observationPriority, episodeLabel, decisionLabel, isClientReported, confidenceLabel } from './observation-presentation';
import { ViolationAlertDto } from './violation.service';

describe('Observation presentation', () => {
  it('does not turn high detector confidence into an urgent alert', () => {
    expect(observationPriority({violationType:'cell_phone',confidence:1} as ViolationAlertDto)).toBe('Warning');
    expect(observationPriority({violationType:'looking_down',confidence:1} as ViolationAlertDto)).toBe('Observation');
    expect(observationPriority({violationType:'analysis_unavailable',confidence:0} as ViolationAlertDto)).toBe('Intervention');
  });
  it('distinguishes an innocent real event from a model error', () => {
    expect(decisionLabel('NoViolation')).not.toBe(decisionLabel('Dismissed'));
    expect(decisionLabel('InsufficientEvidence')).toBe('Insufficient evidence');
  });
  it('describes coverage gaps without claiming continuous visibility', () => {
    const metadata=JSON.stringify({episode:{start:1,last_observed:9,samples:3,status:'coverage_gap'}});
    expect(episodeLabel({metadata} as ViolationAlertDto)).toContain('coverage gap');
    expect(episodeLabel({metadata:'bad json'} as ViolationAlertDto)).toBe('');
  });
  it('classifies recording gap and recovery observations', () => {
    expect(observationPriority({violationType:'recording_gap',confidence:1} as ViolationAlertDto)).toBe('Warning');
    expect(observationPriority({violationType:'recording_resumed',confidence:1} as ViolationAlertDto)).toBe('Observation');
    expect(observationPriority({violationType:'virtual_machine',confidence:0} as ViolationAlertDto)).toBe('Warning');
    expect(observationPriority({violationType:'multiple_monitors',confidence:0} as ViolationAlertDto)).toBe('Warning');
  });
  it('labels client-reported observations as unverified instead of a detector score', () => {
    const clientObs = {violationType:'app_switched',source:'client',confidence:0,metadata:'{"source":"client"}'} as ViolationAlertDto;
    const aiObs = {violationType:'cell_phone',source:'ai',confidence:0.87} as ViolationAlertDto;
    expect(isClientReported(clientObs)).toBeTrue();
    expect(confidenceLabel(clientObs)).toBe('Reported by student client (unverified)');
    expect(isClientReported(aiObs)).toBeFalse();
    expect(confidenceLabel(aiObs)).toBe('Object detector score: 87%');
  });
});
