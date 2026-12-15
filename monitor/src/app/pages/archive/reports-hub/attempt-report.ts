import { ExamSessionDto } from '../../../services/session.service';

export function verdictLabel(verdict?: string): string { return ({WrittenGraded:'Written responses graded',Resumed:'Attempt reopened',ResumeRequested:'Continuation requested',ResumeApproved:'Continuation approved',AccessClosed:'Access closed',Retake:'Failed · access closed',UnderReview:'Очікує висновку',Accepted:'Перевірено: прийнято',Rejected:'Добросовісність не підтверджено',Inconclusive:'Недостатньо доказів'} as Record<string,string>)[verdict || 'UnderReview'] || 'Очікує висновку'; }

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
    statusText = 'Припинено викладачем';
  } else if (['PendingGrading', 'TimedOutPendingGrading'].includes(s.status)) {
    status = 'unknown';
    statusText = 'Awaiting written marks';
  } else if (s.scoreCalculated === false) {
    status = "unknown"; statusText="Історичний бал потребує перевірки";
  } else if (score >= (s.passingScoreAtStart ?? 60)) {
    status = 'passed';
    statusText = 'Порог бала досягнуто';
  } else {
    status = 'failed';
    statusText = 'Порог бала не досягнуто';
  }

  const report = {
    title: s.examTitle || `Іспит #${s.examId}`,
    date: s.startTime ? new Date(s.startTime).toLocaleDateString('uk-UA') : new Date().toLocaleDateString('uk-UA'),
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
  const student = report.studentName ? `Учасник: ${report.studentName}\n` : '';
  const scoreText = `Бал: ${report.avgScore}/100\n`;
  const violations = `Зафіксовано порушень ШІ: ${report.violationsCount}\n`;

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
        <title>Звіт про спробу ExamGuardian - ${title}</title>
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
        <h1>🛡️ Online Proctoring System &mdash; Протокол сесії іспиту</h1>
        <div class="meta">Згенеровано: ${new Date().toLocaleString('uk-UA')} &bull; Система автоматичного моніторингу</div>
        <div class="card">
          <div class="row"><span class="label">Назва дисципліни / іспиту:</span><span>${title}</span></div>
          <div class="row"><span class="label">Ідентифікатор сесії:</span><span>#OPS-${id}</span></div>
          <div class="row"><span class="label">Студент:</span><span>${escapeHtml(report.studentName || 'Не вказано')}</span></div>
          <div class="row"><span class="label">Дата:</span><span>${report.date || new Date().toLocaleDateString('uk-UA')}</span></div>
          <div class="row"><span class="label">Тривалість сесії:</span><span>${report.durationSec ?? 0} сек</span></div>
          <div class="row"><span class="label">Результат тестування:</span><span><strong>${report.scoreCalculated === false ? "Не розраховано" : (report.avgScore ?? 0) + " / 100"}</strong></span></div>
          <div class="row"><span class="label">Підсумок проходження:</span>
            <span class="badge ${statusBadgeClass}">
              ${escapeHtml(report.statusText || "")}
            </span>
          </div>
          <div class="row"><span class="label">Спостережень для перевірки:</span>
            <span class="badge ${(report.violationsCount ?? 0) > 0 ? 'badge-warn' : 'badge-ok'}">
              ${report.violationsCount ?? 0} зафіксовано
            </span>
          </div>
          <div class="row"><span class="label">Перевірка особи:</span><span>${report.identityVerificationSkipped ? "DEV: пропущено, тестова спроба" : "Звичайний допуск"}</span></div>
          <div class="row"><span class="label">Висновок прокторингу:</span><span>${escapeHtml(verdictLabel(report.integrityVerdict))}</span></div>
          <div class="row"><span class="label">Підстава висновку:</span><span>${escapeHtml(report.integrityNotes || 'Висновок ще не надано')}</span></div>
          <div class="row"><span class="label">Доставка доказів:</span><span>${escapeHtml(report.evidenceStatus || 'Unknown')}</span></div>
          <div class="row"><span class="label">Статус валідації:</span>
            <span>${isAborted ? 'Не зараховано (сесія перервана або не пройдена)' : (report.violationsCount ?? 0) === 0 ? 'Автоматичних сигналів немає. Повнота моніторингу та висновок потребують перевірки' : 'Потребує повторного перегляду екзаменатором'}</span>
          </div>
        </div>
        <button onclick="window.print()" style="padding: 10px 20px; background: #1a56db; color: white; border: none; border-radius: 6px; cursor: pointer; font-size: 14px;">🖨️ Друк / Зберегти як PDF</button>
      </body>
      </html>
    `);
    printWindow.document.close();
  } else {
    alert(`Звіт для ${title}:\n${student}${scoreText}${violations}Статус: ${report.statusText}`);
  }
}
