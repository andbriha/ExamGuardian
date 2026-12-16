import { ExamSessionDto } from '../../../services/session.service';

export function verdictLabel(verdict?: string): string { return ({WrittenGraded:'Written responses graded',Resumed:'Attempt reopened',ResumeRequested:'Continuation requested',ResumeApproved:'Continuation approved',AccessClosed:'Access closed',Retake:'Failed · access closed',UnderReview:'Awaiting verdict',Accepted:'Reviewed: accepted',Rejected:'Integrity not confirmed',Inconclusive:'Insufficient evidence'} as Record<string,string>)[verdict || 'UnderReview'] || 'Awaiting verdict'; }

export function printAttempt(s: ExamSessionDto): void {
  if (!s.isFinished) return;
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
    identityVerificationSkipped: s.identityVerificationSkipped,
    integrityVerdict: s.integrityVerdict,
    integrityNotes: s.integrityNotes,
    evidenceStatus: s.evidenceStatus,
  };

  const escapeHtml = (v: string) => v.replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]!));
  const title = escapeHtml(report.title);
  const student = report.studentName ? `Participant: ${report.studentName}\n` : '';
  const scoreText = `Score: ${report.avgScore}/100\n`;
  const violations = `AI violations recorded: ${report.violationsCount}\n`;

  // Generate a printable window
  const printWindow = window.open('', '_blank');
  if (printWindow) {
    const isPassed = report.status === 'passed';
    const isAborted = report.status === 'aborted';
    const statusBadgeClass = isPassed ? 'badge-ok' : 'badge-warn';

    printWindow.document.write(`
      <!DOCTYPE html>
      <html>
      <head>
        <title>ExamGuardian attempt report - ${title}</title>
        <style>
          body { font-family: 'Segoe UI', Arial, sans-serif; padding: 40px; color: #1e293b; }
          h1 { color: #1a56db; margin-bottom: 8px; }
          .meta { color: #64748b; margin-bottom: 24px; font-size: 14px; }
          .card { border: 1px solid #e2e8f0; border-radius: 8px; padding: 20px; margin-bottom: 20px; }
          .row { display: flex; justify-content: space-between; padding: 10px 0; border-bottom: 1px solid #f1f5f9; }
          .row:last-child { border-bottom: none; }
          .label { font-weight: 600; color: #475569; }
          .badge { display: inline-block; padding: 4px 12px; border-radius: 999px; font-size: 12px; font-weight: 600; }
          .badge-ok { background: #dcfce7; color: #166534; }
          .badge-warn { background: #fee2e2; color: #991b1b; }
          .badge-abort { background: #f1f5f9; color: #475569; }
          @media print { button { display: none; } }
        </style>
      </head>
      <body>
        <h1>🛡️ Online Proctoring System &mdash; Exam session record</h1>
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
          <div class="row"><span class="label">Identity verification:</span><span>${report.identityVerificationSkipped ? "DEV: skipped, test attempt" : "Standard admission"}</span></div>
          <div class="row"><span class="label">Proctoring verdict:</span><span>${escapeHtml(verdictLabel(report.integrityVerdict))}</span></div>
          <div class="row"><span class="label">Verdict rationale:</span><span>${escapeHtml(report.integrityNotes || 'No verdict provided yet')}</span></div>
          <div class="row"><span class="label">Evidence delivery:</span><span>${escapeHtml(report.evidenceStatus || 'Unknown')}</span></div>
          <div class="row"><span class="label">Validation status:</span>
            <span>${isAborted ? 'Not credited (session interrupted or not passed)' : (report.violationsCount ?? 0) === 0 ? 'No automated signals. Monitoring completeness and verdict require review' : 'Requires another examiner review'}</span>
          </div>
        </div>
        <button onclick="window.print()" style="padding: 10px 20px; background: #1a56db; color: white; border: none; border-radius: 6px; cursor: pointer; font-size: 14px;">🖨️ Print / Save as PDF</button>
      </body>
      </html>
    `);
    printWindow.document.close();
  } else {
    alert(`Report for ${title}:\n${student}${scoreText}${violations}Status: ${report.statusText}`);
  }
}
