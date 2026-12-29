import { ViolationAlertDto } from './violation.service';

export function deviceContext(type: string): string {
  switch (type) {
    case 'remote_session': return 'The client reported a Remote Desktop session. Check the recording and ask about the connection.';
    case 'environment_restored': return 'Input resumed after a clean device check.';
    case 'environment_unavailable': return 'The device check could not complete. This is a technical issue.';
    case 'device_report_limit': return 'Further device reports were grouped. Ask support to check this attempt.';
    case 'multiple_monitors': return 'More than one display was reported. Check the surrounding recording.';
    case 'camera_off_center': return 'The camera is off-center. Check placement before interpreting head turns.';
    case 'virtual_camera': return 'The selected video source may be virtual.';
    case 'vm_runtime': return 'A guest runtime was reported. This does not establish how it was used.';
    case 'virtual_machine':
    case 'vm_detected':
      return 'The device check can also flag host virtualization, a container or an incomplete check. Ask support to verify the cause.';
    case 'app_switched':
      return 'Focus changed. Check the recording for what was visible at that time.';
    case 'prohibited_app':
    case 'spoofed_process':
      return 'A background process was reported. The check cannot show whether it was used.';
    case 'recording_gap':
      return 'A video or screen recording stream was interrupted. The exam continued while the client retried automatically.';
    case 'recording_resumed':
      return 'An interrupted recording stream resumed automatically.';
    default: return '';
  }
}

export function observationPriority(v: ViolationAlertDto): 'Observation' | 'Warning' | 'Intervention' {
  if (v.priority) return v.priority;
  if (['identity_uncertain', 'analysis_unavailable', 'device_report_limit', 'remote_session'].includes(v.violationType)) return 'Intervention';
  return ['cell_phone', 'book', 'laptop', 'multiple_faces', 'extra_person', 'face_missing', 'prohibited_app', 'voice_activity', 'recording_gap',
    'virtual_machine', 'vm_detected', 'vm_runtime', 'virtual_camera', 'multiple_monitors', 'environment_unavailable'].includes(v.violationType) ? 'Warning' : 'Observation';
}
export function priorityLabel(v: ViolationAlertDto): string {
  return {Observation: 'Observation', Warning: 'Review recommended', Intervention: 'Teacher attention required'}[observationPriority(v)];
}
export function decisionLabel(decision: string): string {
  return ({Pending: 'Pending review', Confirmed: 'Confirmed violation', Dismissed: 'False detection', NoViolation: 'No violation', InsufficientEvidence: 'Insufficient evidence', LegacyReviewed: 'Decision needs clarification'} as Record<string,string>)[decision] || decision;
}
export function episodeLabel(v: ViolationAlertDto): string {
  try {
    const e = JSON.parse(v.metadata || '{}').episode;
    if (!e || !Number.isFinite(e.start) || !Number.isFinite(e.last_observed)) return '';
    const status = e.status === 'ended' ? 'ended' : e.status === 'coverage_gap' ? 'interrupted by a coverage gap' : 'last confirmed';
    return `Episode ${e.start.toFixed(1)}–${e.last_observed.toFixed(1)} s from start · ${e.samples} samples · ${status}. The interval does not confirm continuous activity between frames.`;
  } catch { return ''; }
}

export function isClientReported(v: ViolationAlertDto): boolean {
  if (v.source === 'client' || !!deviceContext(v.violationType)) return true;
  if (!v.metadata) return false;
  try {
    return JSON.parse(v.metadata)?.source === 'client';
  } catch {
    return false;
  }
}

export function confidenceLabel(v: ViolationAlertDto): string {
  if (isClientReported(v)) return 'Reported by student client (unverified)';
  return ['cell_phone', 'book', 'laptop'].includes(v.violationType)
    ? `Object detector score: ${Math.round(v.confidence * 100)}%`
    : 'Context review required';
}
export function getViolationLabel(type: string): string {
  const map: Record<string, string> = {
    'identity_uncertain': 'Identity needs to be rechecked',
    'cell_phone': 'Object resembling a phone',
    'book': 'Object resembling a book',
    'laptop': 'Object resembling a laptop',
    'extra_person': 'Possible additional person in the frame',
    'analysis_unavailable': 'Prolonged insufficient frame quality',
    'micro_earpiece': 'Micro-earpiece in ear',
    'earphone_detected': 'Headphones detected',
    'looking_away_left': 'Head turned left',
    'looking_away_right': 'Head turned right',
    'looking_down': 'Head tilted down',
    'looking_away': 'Looking away',
    'camera_off_center': 'Camera mounted off-center (head-turn paused)',
    'multiple_faces': 'Multiple faces detected: check the context',
    'face_missing': 'Face not recognized in the frame',
    'voice_detected': 'Speech activity',
    'voice_activity': 'Speech activity',
    'background_noise': 'Background noise',
    'app_switched': 'Exam window lost focus',
    'prohibited_app': 'Restricted app reported',
    'discord_detected': 'Discord in the background',
    'telegram_detected': 'Telegram in the background',
    'remote_control': 'Remote access (AnyDesk/TeamViewer)',
    'remote_session': 'Remote Desktop session reported',
    'vm_runtime': 'Virtual machine runtime reported',
    'environment_restored': 'Exam input resumed',
    'environment_unavailable': 'Device check unavailable',
    'device_report_limit': 'Device report limit reached',
    'virtual_machine': 'Virtualization check needs review',
    'vm_detected': 'Virtualization check needs review',
    'spoofed_process': 'Process identity mismatch',
    'virtual_camera': 'Virtual camera reported',
    'multiple_monitors': 'Multiple monitors connected',
    'recording_gap': 'Recording interrupted',
    'recording_resumed': 'Recording resumed'
  };
  return map[type] || type;
}

export function getViolationDetail(v: ViolationAlertDto | null): string {
  if (!v?.metadata) return '';
  try {
    const meta = JSON.parse(v.metadata);
    if (meta.desc) return meta.desc;
    if (meta.app) return `Program: ${meta.app}`;
    if (meta.details) return `Details: ${meta.details}`;
    if (meta.direction && meta.yaw !== undefined) return `Turn: ${meta.direction} (yaw: ${meta.yaw}, pitch: ${meta.pitch})`;
    if (meta.earpiece_type) return `Earpiece: ${meta.earpiece_type} (${meta.side || 'ear'})`;
    if (meta.speech_seconds) return `Speech duration: ${meta.speech_seconds} s`;
  } catch {}
  return '';
}
