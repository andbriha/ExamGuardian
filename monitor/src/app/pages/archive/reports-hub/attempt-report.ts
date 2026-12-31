import { ExamSessionDto } from '../../../services/session.service';

export function verdictLabel(verdict?: string): string { return ({ManualCheckInApproved:'Manual check-in approved',GroupTimeExtended:'Group time extended',WrittenGraded:'Written responses graded',Resumed:'Attempt reopened',ResumeRequested:'Continuation requested',ResumeApproved:'Continuation approved',InterruptionUnresolved:'Interruption unresolved at deadline',EnvironmentOverrideActive:'Environment override active at start',EnvironmentOverrideGranted:'Environment override granted',EnvironmentOverrideRevoked:'Environment override revoked',LateEvidenceReceived:'Late evidence received after verdict',AccessClosed:'Access closed',Retake:'Failed · access closed',UnderReview:'Awaiting verdict',Accepted:'Reviewed: accepted',Rejected:'Integrity not confirmed',Inconclusive:'Insufficient evidence'} as Record<string,string>)[verdict || 'UnderReview'] || 'Awaiting verdict'; }

export function checkInLabel(s: Pick<ExamSessionDto, 'checkInMethod' | 'identityVerificationSkipped'>): string {
  if (s.identityVerificationSkipped || s.checkInMethod === 'Development') return 'DEV: skipped, test attempt';
  if (s.checkInMethod === 'AccountOnly') return 'Account sign-in (no biometric check)';
  if (s.checkInMethod === 'ManualExaminerReview') return 'Manual examiner review';
  if (s.checkInMethod === 'Automatic') return 'Automatic identity check';
  return 'Check-in method unavailable';
}

export function printAttempt(s: ExamSessionDto): boolean {
  if (!s.isFinished) return false;
  const id = s.id;
  let durationSec = 0;
  if (s.startTime && s.endTime) {
    durationSec = Math.round((new Date(s.endTime).getTime() - new Date(s.startTime).getTime()) / 1000);
  }

  const score = s.score ?? 0;

  let status: 'passed' | 'failed' | 'aborted' | 'unknown';
  let statusText: string;
  if (s.status === "TerminatedByProctor") {
    status = 'aborted';
    statusText = 'Stopped by teacher';
  } else if (['PendingGrading', 'TimedOutPendingGrading'].includes(s.status)) {
    status = 'unknown';
    statusText = 'Awaiting written marks';
  } else if (s.scoreCalculated === false) {
    status = "unknown"; statusText="Historical score requires review";
  } else if (score >= (s.passingScoreAtStart ?? 60)) {
    status = 'passed';
    statusText = 'Score threshold reached';
  } else {
    status = 'failed';
    statusText = 'Score threshold not reached';
  }

  const report = {
    title: s.examTitle || `Exam #${s.examId}`,
    date: s.startTime ? new Date(s.startTime).toLocaleDateString('en-GB') : new Date().toLocaleDateString('en-GB'),
    violationsCount: s.violationCount,
    avgScore: score, scoreCalculated: s.scoreCalculated,
    studentName: s.studentName,
    status,
    statusText,
    durationSec,
    checkIn: checkInLabel(s),
    integrityVerdict: s.integrityVerdict,
    acceptedWithGap: s.acceptedWithGap,
    integrityNotes: s.integrityNotes,
    evidenceStatus: s.evidenceStatus,
  };

  const escapeHtml = (v: string) => v.replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]!));
  const title = escapeHtml(report.title);
  // Generate a printable window
  const printWindow = window.open('', '_blank');
  if (printWindow) {
    const isPassed = report.status === 'passed';
    const isAborted = report.status === 'aborted';
    const statusBadgeClass = isPassed ? 'badge-ok' : 'badge-warn';

    printWindow.document.write(`
      <!DOCTYPE html>
      <html lang="en">
      <head>
        <title>ExamGuardian attempt report - ${title}</title>
        <style>
          body { max-width: 760px; margin: auto; padding: 5vw; color: #102b43; font: 14px/1.5 "Segoe UI", sans-serif; overflow-wrap: anywhere; }
          h1 { margin: 8px 0; font-size: 26px; }
          .brand { color: #08766d; font-weight: bold; }
          .meta { color: #566c80; margin-bottom: 24px; }
          .card { border: 1px solid #dce5ed; border-radius: 14px; margin-bottom: 20px; }
          .row { display: grid; grid-template-columns: 38% 1fr; gap: 12px; padding: 12px 16px; break-inside: avoid; }
          .row:nth-child(even) { background: #f4f7fa; }
          .label { font-weight: 600; }
          .badge-ok { color: #08766d; }
          .badge-warn { color: #92400e; }
          button { padding: 12px 18px; background: #08766d; color: white; border: none; border-radius: 8px; cursor: pointer; font: inherit; }
          @media print { button { display: none; } }
        </style>
      </head>
      <body>
        <div class="brand">ExamGuardian</div><h1>Exam session record</h1>
        <div class="meta">Generated: ${new Date().toLocaleString('en-GB')} &bull; Automated monitoring system</div>
        <div class="card">
          <div class="row"><span class="label">Subject / exam title:</span><span>${title}</span></div>
          <div class="row"><span class="label">Session identifier:</span><span>#OPS-${id}</span></div>
          <div class="row"><span class="label">Student:</span><span>${escapeHtml(report.studentName || 'Not specified')}</span></div>
          <div class="row"><span class="label">Date:</span><span>${report.date || new Date().toLocaleDateString('en-GB')}</span></div>
          <div class="row"><span class="label">Session duration:</span><span>${report.durationSec ?? 0} s</span></div>
          <div class="row"><span class="label">Test result:</span><span><strong>${report.scoreCalculated === false ? "Not calculated" : (report.avgScore ?? 0) + " / 100"}</strong></span></div>
          <div class="row"><span class="label">Completion summary:</span>
            <span class="badge ${statusBadgeClass}">
              ${escapeHtml(report.statusText || "")}
            </span>
          </div>
          <div class="row"><span class="label">Observations for review:</span>
            <span class="badge ${(report.violationsCount ?? 0) > 0 ? 'badge-warn' : 'badge-ok'}">
              ${report.violationsCount ?? 0} recorded
            </span>
          </div>
          <div class="row"><span class="label">Identity verification:</span><span>${report.checkIn}</span></div>
          <div class="row"><span class="label">Proctoring verdict:</span><span>${escapeHtml(report.integrityVerdict === 'Accepted' && (report.acceptedWithGap || !['Delivered', 'Expired', 'NotRequired'].includes(report.evidenceStatus)) ? 'Reviewed: accepted (recording gap documented)' : verdictLabel(report.integrityVerdict))}</span></div>
          <div class="row"><span class="label">Verdict rationale:</span><span>${escapeHtml(report.integrityNotes || 'No verdict provided yet')}</span></div>
          <div class="row"><span class="label">Evidence delivery:</span><span>${escapeHtml(report.evidenceStatus === 'NotRequired' ? 'No recording required' : report.evidenceStatus || 'Unknown')}</span></div>
          <div class="row"><span class="label">Validation status:</span>
            <span>${isAborted ? 'Not credited (session interrupted or not passed)' : (report.violationsCount ?? 0) === 0 ? 'No automated signals. Monitoring completeness and verdict require review' : 'Requires another examiner review'}</span>
          </div>
        </div>
        <button id="eg-print-btn" type="button">Print or save as PDF</button>
      </body>
      </html>
    `);
    printWindow.document.close();
    printWindow.document.getElementById?.('eg-print-btn')?.addEventListener('click', () => printWindow.print());
    return true;
  }
  return false;
}
