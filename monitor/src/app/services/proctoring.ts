export type Profile = 'Light' | 'Standard' | 'Verified';

export interface ProctoringPolicy {
  version: 1;
  profile: Profile;
  checkIn: 'AccountOnly' | 'VerifiedProfile' | 'ManualOnly';
  identity: 'Off' | 'VerifiedProfile';
  faceCamera: 'Off' | 'RecordOnly' | 'RecordAndAnalyze';
  microphone: 'Off' | 'RecordOnly' | 'RecordAndFlagSpeech';
  deskCamera: 'Off' | 'RecordOnly' | 'RecordAndAnalyzePaper';
  recordScreen: boolean;
  recordQuestionActivity: boolean;
  verifySpeech: boolean;
  manualFallback: boolean;
  checkEnvironment: boolean;
  lockdown: boolean;
  allowPaper: boolean;
  allowGlasses: boolean;
}

export function preset(profile: Profile): ProctoringPolicy {
  const verified = profile === 'Verified';
  return {
    version: 1, profile,
    checkIn: verified ? 'VerifiedProfile' : 'AccountOnly',
    identity: verified ? 'VerifiedProfile' : 'Off',
    faceCamera: profile === 'Light' ? 'Off' : 'RecordAndAnalyze',
    microphone: verified ? 'RecordAndFlagSpeech' : 'Off',
    deskCamera: 'Off', recordScreen: verified, recordQuestionActivity: true,
    verifySpeech: verified, manualFallback: verified, checkEnvironment: verified,
    lockdown: verified, allowPaper: false, allowGlasses: !verified,
  };
}

export function requirements(p: ProctoringPolicy): string {
  const camera = p.faceCamera === 'Off' ? 'No camera' : p.deskCamera === 'Off' ? '1 webcam' : '2 cameras';
  const photo = p.checkIn !== 'VerifiedProfile' ? 'no profile photo'
    : p.manualFallback ? 'photo or examiner approval' : 'profile photo required';
  return [camera, p.microphone === 'Off' ? 'no microphone' : 'microphone', photo].join(' · ');
}

export function recordingSummary(p: ProctoringPolicy): string {
  return ['Answers', p.recordQuestionActivity && 'question activity',
    p.faceCamera !== 'Off' && (p.microphone === 'Off' ? 'silent video' : 'video with sound'),
    p.faceCamera === 'RecordAndAnalyze' && 'face presence and objects',
    p.microphone === 'RecordAndFlagSpeech' && 'speech observations',
    p.deskCamera === 'RecordOnly' && 'desk video', p.deskCamera === 'RecordAndAnalyzePaper' && 'desk video and paper changes',
    p.recordScreen && 'screen'].filter(Boolean).join(', ');
}

export function entrySummary(p: ProctoringPolicy): string {
  if (p.checkIn === 'AccountOnly') return 'Account sign-in only · no face matching';
  if (p.checkIn === 'ManualOnly') return 'Examiner approval · no automated face match';
  return p.identity === 'Off' ? 'Photo check at entry only' : 'Photo check at entry and periodic face matches';
}
