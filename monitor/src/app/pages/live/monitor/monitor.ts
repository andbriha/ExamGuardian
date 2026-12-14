import { EvidenceMarkersPipe } from '../../../services/evidence-markers.pipe';
import { observationPriority, priorityLabel, episodeLabel, decisionLabel } from '../../../services/observation-presentation';
import { EvidencePlayer, EvidenceStream } from '../../../services/evidence-player';
import { Component, OnInit, OnDestroy, ViewChild, ElementRef, ChangeDetectorRef } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, RouterModule } from '@angular/router';

import { ExamService, ExamDto } from '../../../services/exam.service';
import { StudentService, StudentDto } from '../../../services/student.service';
import { ViolationService, ViolationAlertDto } from '../../../services/violation.service';
import { Subject, Subscription, takeUntil } from 'rxjs';
import { SessionService } from '../../../services/session.service';

export interface StudentSessionView {
  sessionId: number;
  studentId: string;
  name: string;
  progress: string;
  status: 'ok' | 'warn' | 'offline';
  violationCount: number;
  analysisStatus: string;
  evidenceStatus: string;
  audioStatus: string;
  score?: number;
  isFinished?: boolean;
  resumeRequested?: boolean;
}

export interface AlertView {
  id: string;
  sessionId: number;
  time: string;
  type: string;
  studentName: string;
  conf: number;
  relativeSec: number;
  raw: ViolationAlertDto;
}

@Component({
  selector: 'app-monitor',
  standalone: true,
  imports: [CommonModule, RouterModule, FormsModule, EvidenceMarkersPipe],
  templateUrl: './monitor.html',
  styleUrl: './monitor.css'
})
export class MonitorComponent implements OnInit, OnDestroy {
  observationPriority = observationPriority;
  priorityLabel = priorityLabel;
  episodeLabel = episodeLabel;
  decisionLabel = decisionLabel;

  @ViewChild('dispatcherVideo') videoRef?: ElementRef<HTMLVideoElement>;
  readonly Math = Math;

  examId: string | null = null;
  exam: ExamDto | null = null;
  
  students: StudentSessionView[] = [];
  selectedSession: StudentSessionView | null = null;
  alerts: AlertView[] = [];
  alertsError = '';
  alertsUpdatedAt: Date | null = null;
  alertsLoading = false;
  queueFilter = 'new';
  queueSearch = '';
  get visibleAlerts(): AlertView[] {
    const search = this.queueSearch.trim().toLocaleLowerCase();
    return this.alerts.filter(a => (!search || `${a.studentName} ${a.type}`.toLocaleLowerCase().includes(search)) &&
      (this.queueFilter === 'all' || (this.queueFilter === 'waiting' ? a.raw.reviewDecision === 'InsufficientEvidence' : a.raw.reviewDecision !== 'InsufficientEvidence')));
  }
  
  // Video & Timeline states
  sessionViolations: ViolationAlertDto[] = [];
  readonly player: EvidencePlayer;
  activeViolationMarker: ViolationAlertDto | null = null;
  
  evidenceError = '';
  previewUrl = '';
  previewCapturedAt = '';
  private previewTimer: any = null;
  private previewRequest?: Subscription;
  private finalPreviewLoaded = false;
  private initialSessionId: number | null = null;
  isLoading = true;
  private readonly destroyed = new Subject<void>();
  private observationsRequest?: Subscription;
  private sessionsPending = false;
  private pollInterval: any = null;

  constructor(
    private route: ActivatedRoute,
    private examService: ExamService,
    private studentService: StudentService,
    private violationService: ViolationService,
    private sessionService: SessionService,
    private cdr: ChangeDetectorRef
  ) {
    this.player = new EvidencePlayer(
      violationService,
      () => this.videoRef?.nativeElement,
      () => this.cdr.detectChanges(),
    );
  }

  ngOnInit() {
    this.examId = this.route.snapshot.paramMap.get('id');
    this.initialSessionId = Number(this.route.snapshot.queryParamMap.get("session")) || null;
    this.loadData();
    this.previewTimer = setInterval(() => this.refreshPreview(), 2000);
    this.pollInterval = setInterval(() => this.loadSessions(Number(this.examId)), 8000);
  }

  ngOnDestroy() {
    this.player.clear();
    this.destroyed.next(); this.destroyed.complete();
    if (this.previewTimer) clearInterval(this.previewTimer);
    this.clearPreview();
    if (this.pollInterval) {
      clearInterval(this.pollInterval);
    }
  }

  loadData() {
    this.isLoading = true;
    const numId = this.examId ? parseInt(this.examId, 10) : NaN;
    if (!isNaN(numId)) {
      this.examService.getById(numId).pipe(takeUntil(this.destroyed)).subscribe({
        next: (ex) => {
          this.exam = ex;
          this.loadSessions(numId);
        },
        error: () => {
          this.loadSessions(numId);
        }
      });
    } else {
      this.loadSessions(0);
    }
  }

  private loadSessions(examIdNum: number) {
    if (this.sessionsPending) return;
    this.sessionsPending = true;
    this.sessionService.getLiveAttempts(examIdNum).pipe(takeUntil(this.destroyed)).subscribe({
      next: (sessions) => {
        this.sessionsPending = false;
        const relevant = examIdNum > 0 ? sessions.filter(s => s.examId === examIdNum) : sessions;
        if (relevant && relevant.length > 0) {
          this.students = relevant.map((s, idx) => ({
            sessionId: s.id, studentId: s.studentId,
            resumeRequested: s.status === 'ResumeRequested',
            name: s.studentName || `Студент #${s.studentId.substring(0, 8)}`,
            progress: s.isFinished ? 'Завершено' : 'Складання',
            status: !s.lastSeenAt || Date.now() - Date.parse(s.lastSeenAt) > 30000 ? 'offline' : s.pendingObservationCount + s.confirmedObservationCount > 0 ? 'warn' : 'ok',
            violationCount: s.violationCount,
            analysisStatus: s.isFinished && s.lastAnalysisAt ? "Кадри надходили; перевірте записи" : s.lastAnalysisAt && Date.now()-Date.parse(s.lastAnalysisAt) < 30000 ? "Камера аналізується" : "Аналіз камери не підтверджено",
            evidenceStatus: s.evidenceStatus,
            audioStatus: s.isFinished && s.lastAudioAt ? "Аудіо надходило; перевірте записи" : s.lastAudioAt && Date.now()-Date.parse(s.lastAudioAt) < 30000 ? "Аудіо аналізується" : "Аудіоаналіз не підтверджено",
            isFinished: s.isFinished, score: s.score ?? undefined
          }));
          if (this.selectedSession) {
            this.selectedSession = this.students.find(s => s.sessionId === this.selectedSession!.sessionId) || null;
            this.refreshSelectedEvidence();
          }
          // Auto select first session
          if (!this.selectedSession && this.students.length > 0) {
            this.selectSession(this.students.find(s => s.sessionId === this.initialSessionId) || this.students[0]);
          }
        } else {
          this.students = [];
          this.selectedSession = null;
          this.observationsRequest?.unsubscribe();
          this.player.clear();
          this.sessionViolations = [];
          this.activeViolationMarker = null;
          this.clearPreview();
        }
        this.refreshAlerts();
      },
      error: () => {
        this.sessionsPending = false;
        this.evidenceError = "Дані сесій тимчасово недоступні.";
        this.students = [];
        this.refreshAlerts();
      }
    });
  }

  selectSession(st: StudentSessionView, target?: ViolationAlertDto) {
    this.observationsRequest?.unsubscribe();
    this.clearPreview();
    this.evidenceError = '';
    this.selectedSession = st;
    this.sessionViolations = [];
    this.activeViolationMarker = target ?? null;
    this.player.load(st.sessionId, this.player.stream, target?.relativeTimestampSeconds);

    this.loadObservations(st.sessionId);
  }

  private refreshSelectedEvidence(): void {
    const id = this.selectedSession?.sessionId;
    if (!id) return;
    this.player.refresh();
    this.loadObservations(id);
  }

  private loadObservations(sessionId: number): void {
    if (this.observationsRequest && !this.observationsRequest.closed) return;
    this.observationsRequest = this.violationService.getBySession(sessionId)
      .pipe(takeUntil(this.destroyed))
      .subscribe({
        next: events => {
          this.sessionViolations = events ?? [];
          this.cdr.detectChanges();
        },
        error: () => { /* Keep visible observations if polling fails. */ },
      });
  }

  selectChunk(index: number): void {
    this.player.selectChunk(index);
    this.activeViolationMarker = null;
  }

  refreshAlerts() {
    if (this.alertsLoading) return;
    this.alertsLoading = true;
    this.violationService.getUnreviewed().pipe(takeUntil(this.destroyed)).subscribe({
      next: (unreviewed) => {
        this.alertsLoading = false; this.alertsError = ''; this.alertsUpdatedAt = new Date();
        this.isLoading = false;
        if (unreviewed && unreviewed.length > 0) {
          const rank = {Intervention: 0, Warning: 1, Observation: 2};
          this.alerts = unreviewed.filter(u => this.students.some(s => s.sessionId === u.examSessionId))
            .sort((a,b) => rank[observationPriority(a)]-rank[observationPriority(b)] || Date.parse(a.timestamp)-Date.parse(b.timestamp)).map(u => ({
            id: u.id.toString(),
            sessionId: u.examSessionId,
            time: new Date(u.timestamp).toLocaleTimeString(),
            type: this.getViolationLabel(u.violationType),
            studentName: this.students.find(s => s.sessionId === u.examSessionId)?.name || `Сесія #${u.examSessionId}`,
            conf: Math.round(u.confidence * 100),
            relativeSec: u.relativeTimestampSeconds,
            raw: u
          }));
        } else {
          this.alerts = [];
        }
        this.cdr.detectChanges();
      },
      error: () => {
        this.alertsLoading = false;
        this.alertsError = "Не вдалося оновити чергу. Показано останні отримані дані.";
        this.isLoading = false;
        this.cdr.detectChanges();
      }
    });
  }

  seekToViolation(v: ViolationAlertDto): void {
    this.evidenceError = '';
    if (!this.player.seekToEvent(v.relativeTimestampSeconds)) {
      this.player.error = 'Відео для цього моменту відсутнє або часові дані невідомі. Перегляньте стоп-кадр та стан доставки.';
      return;
    }
    this.activeViolationMarker = v;
  }
  onAlertClicked(alert: AlertView): void {
    const session = this.students.find(s => s.sessionId === alert.sessionId);
    if (!session) return;
    if (this.selectedSession?.sessionId !== alert.sessionId) this.selectSession(session, alert.raw);
    else this.seekToViolation(alert.raw);
  }

  changeStream(stream: EvidenceStream): void {
    if (!this.selectedSession) return;
    this.activeViolationMarker = null;
    this.evidenceError = '';
    this.player.load(this.selectedSession.sessionId, stream);
  }

  evidenceLabel(status: string): string { return ({Pending: 'Очікування передачі',Delivered: 'Записи доставлено',Partial: 'Неповні записи',Unknown: 'Повнота невідома',Expired: 'Строк зберігання минув'} as Record<string,string>)[status] || 'Повнота невідома'; }
  appeal?: { id: number; reason: string; photo?: string; at: string };

  showAppeal(id: number): void {
    this.sessionService.appeal(id).pipe(takeUntil(this.destroyed)).subscribe({
      next: data => { this.appeal = {id, ...data}; this.cdr.detectChanges(); },
      error: () => { this.evidenceError = 'Cannot load request.'; this.cdr.detectChanges(); }
    });
  }

  decideAppeal(id: number, allow: boolean): void {
    const notes = prompt(allow ? 'Reason for allowing continuation' : 'Reason for failing this exam and closing access');
    if (!notes?.trim() || this.appeal?.id !== id) return;
    this.sessionService.decideAppeal(id, allow, notes.trim(), this.appeal.at).pipe(takeUntil(this.destroyed)).subscribe({
      next: () => { this.appeal = undefined; this.loadSessions(Number(this.examId)); },
      error: () => { this.evidenceError = 'Decision not saved. Refresh the request.'; this.cdr.detectChanges(); }
    });
  }

  terminateSelected(): void {
    if (!this.selectedSession || !confirm('Припинити цю спробу? Відповіді та докази залишаться у системі.')) return;
    this.sessionService.terminate(this.selectedSession.sessionId).pipe(takeUntil(this.destroyed)).subscribe({next: () => this.loadSessions(Number(this.examId)),error: () => { this.evidenceError = 'Не вдалося припинити спробу.'; this.cdr.detectChanges(); }});
  }
  private clearPreview(): void {
    this.previewRequest?.unsubscribe();
    this.finalPreviewLoaded = false;
    if (this.previewUrl) URL.revokeObjectURL(this.previewUrl);
    this.previewUrl = '';
    this.previewCapturedAt = '';
  }

  refreshPreview(): void {
    const session = this.selectedSession;
    if (!session || (session.isFinished && this.finalPreviewLoaded)) return;
    if (this.previewRequest && !this.previewRequest.closed) return;
    const id = session.sessionId;
    this.previewRequest = this.sessionService.getPreview(id).pipe(takeUntil(this.destroyed)).subscribe({
      next: response => {
        if (this.selectedSession?.sessionId !== id || !response.body) return;
        if (this.previewUrl) URL.revokeObjectURL(this.previewUrl);
        this.previewUrl = URL.createObjectURL(response.body);
        this.previewCapturedAt = response.headers.get('X-Captured-At') || '';
        // A request started before submission must not suppress the final refresh.
        this.finalPreviewLoaded = !!session.isFinished;
        this.cdr.detectChanges();
      },
      error: () => { /* Retry on the next tick, including the final frame. */ }
    });
  }

  formatTime(sec: number): string {
    const total = Math.floor(sec || 0);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  }

  confidenceLabel(v: ViolationAlertDto): string { return ['cell_phone','book','laptop'].includes(v.violationType) ? `Оцінка детектора об’єкта: ${Math.round(v.confidence*100)}%` : 'Потрібна перевірка контексту'; }
  getViolationLabel(type: string): string {
    const map: Record<string, string> = {
      'identity_uncertain': 'Особа потребує повторної перевірки',
      'cell_phone': 'Предмет, схожий на телефон',
      'book': 'Предмет, схожий на книгу',
      'laptop': 'Предмет, схожий на ноутбук',
      'extra_person': 'Можлива додаткова людина в кадрі',
      'analysis_unavailable': 'Тривало недостатня якість кадру',
      'micro_earpiece': '🎧 Мікронавушник у вусі',
      'earphone_detected': '🎧 Навушники виявлено',
      'looking_away_left': '👀 Поворот голови ліворуч',
      'looking_away_right': '👀 Поворот голови праворуч',
      'looking_down': '⬇️ Нахил голови вниз',
      'looking_away': '👀 Відведення погляду',
      'multiple_faces': 'Виявлено кілька облич — перевірте контекст',
      'face_missing': '🚫 Обличчя не розпізнано у кадрі',
      'voice_detected': '🎙️ Мовленнєва активність',
      'voice_activity': '🎙️ Мовленнєва активність',
      'background_noise': '🔊 Сторонній шум',
      'app_switched': '💻 Перемикання вікна',
      'prohibited_app': '🛑 Заборонена програма (Discord/Telegram тощо)',
      'discord_detected': '🛑 Discord у фоні',
      'telegram_detected': '🛑 Telegram у фоні',
      'remote_control': '⚠️ Віддалений доступ (AnyDesk/TeamViewer)',
      'virtual_machine': '🖥️ Запуск у віртуальній машині (VM)',
      'vm_detected': '🖥️ Віртуальна машина (VM)',
      'spoofed_process': '⚙️ Спроба маскування процесу (Spoofing)',
      'virtual_camera': '📹 Віртуальна камера (OBS/ManyCam)',
      'multiple_monitors': '🖥️ Підключено кілька моніторів'
    };
    return map[type] || `⚠️ ${type}`;
  }

  getViolationDetail(v: ViolationAlertDto | null): string {
    if (!v?.metadata) return '';
    try {
      const meta = JSON.parse(v.metadata);
      if (meta.desc) return meta.desc;
      if (meta.app) return `Програма: ${meta.app}`;
      if (meta.details) return `Деталі: ${meta.details}`;
      if (meta.direction && meta.yaw !== undefined) return `Поворот: ${meta.direction} (yaw: ${meta.yaw}, pitch: ${meta.pitch})`;
      if (meta.earpiece_type) return `Навушник: ${meta.earpiece_type} (${meta.side || 'вухо'})`;
      if (meta.speech_seconds) return `Тривалість мови: ${meta.speech_seconds}с`;
    } catch {}
    return '';
  }
}
