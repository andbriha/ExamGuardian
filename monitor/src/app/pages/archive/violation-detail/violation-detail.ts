import { EvidenceMarkersPipe } from '../../../services/evidence-markers.pipe';
import { observationPriority, priorityLabel, episodeLabel, decisionLabel } from '../../../services/observation-presentation';
import { EvidencePlayer, EvidenceStream } from '../../../services/evidence-player';
import { Component, OnInit, ViewChild, ElementRef, ChangeDetectorRef, OnDestroy } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule, Location } from '@angular/common';
import { ActivatedRoute, RouterModule } from '@angular/router';

import { ViolationService, ViolationAlertDto } from '../../../services/violation.service';
import { SessionService, ExamSessionDto } from '../../../services/session.service';
import { Subject, Subscription, takeUntil } from 'rxjs';
import { ExamService } from '../../../services/exam.service';

@Component({
  selector: 'app-violation-detail',
  standalone: true,
  imports: [CommonModule, RouterModule, FormsModule, EvidenceMarkersPipe],
  templateUrl: './violation-detail.html',
  styleUrls: ['./violation-detail.css']
})
export class ViolationDetailComponent implements OnInit, OnDestroy {
  observationPriority = observationPriority;
  priorityLabel = priorityLabel;
  episodeLabel = episodeLabel;
  decisionLabel = decisionLabel;

  @ViewChild('videoPlayer') videoRef?: ElementRef<HTMLVideoElement>;
  readonly Math = Math;

  private readonly destroyed=new Subject<void>();
  evidenceImageUrl = "";
  evidenceError = "";
  violationId: string = '';
  currentViolation: ViolationAlertDto | null = null;
  get speechTranscript(): string {
    try {
      const metadata = JSON.parse(this.currentViolation?.metadata || '{}');
      return typeof metadata?.transcript === 'string' ? metadata.transcript : '';
    } catch { return ''; }
  }
  sessionViolations: ViolationAlertDto[] = [];
  readonly player: EvidencePlayer;
  activeMarker: ViolationAlertDto | null = null;

  studentInfo = {
    name: 'Завантаження...',
    initials: 'СІ',
    login: 'student',
    examName: 'Іспит',
    group: 'Групу не вказано'
  };

  constructor(
    private route: ActivatedRoute,
    private location: Location,
    private violationService: ViolationService,
    private sessionService: SessionService,
    private examService: ExamService,
    private cdr: ChangeDetectorRef
  ) {
    this.player = new EvidencePlayer(
      violationService,
      () => this.videoRef?.nativeElement,
      () => this.cdr.detectChanges(),
    );
  }

  ngOnInit(): void {
    this.violationId = this.route.snapshot.paramMap.get('id') || '';
    this.loadData();
  }

  ngOnDestroy(): void {
    this.player.clear();
    this.destroyed.next();
    this.destroyed.complete();
    if (this.evidenceImageUrl) URL.revokeObjectURL(this.evidenceImageUrl);
  }

  loadData(): void {
    const numId = parseInt(this.violationId, 10);
    if (isNaN(numId)) return;

    this.violationService.getById(numId).pipe(takeUntil(this.destroyed)).subscribe({
      next: (vio) => {
        this.selectObservation(vio);
        this.loadSessionData(vio.examSessionId, vio);
      },
      error: (err) => {
        this.reviewError = 'Не вдалося завантажити спостереження. Оновіть сторінку.'; this.cdr.detectChanges();
      }
    });
  }

  private loadSessionData(sessionId: number, targetViolation: ViolationAlertDto): void {
    // 1. Load all violations for this session to populate timeline markers
    this.violationService.getBySession(sessionId).pipe(takeUntil(this.destroyed)).subscribe({
      next: (violations) => {
        this.sessionViolations = violations || [];
        this.cdr.detectChanges();
      },
      error: () => {
        this.sessionViolations = [targetViolation];
      }
    });

    // 2. Load session info to get student name and exam title
    this.sessionService.getById(sessionId).pipe(takeUntil(this.destroyed)).subscribe({
      next: (session: ExamSessionDto) => {
        this.sessionExamId = session.examId;
        const studentName = session.studentName || `Студент #${session.studentId.substring(0, 8)}`;
        const initials = studentName.split(' ').map(w => w[0]).join('').substring(0, 2).toUpperCase() || 'СТ';
        this.studentInfo = {
          name: studentName,
          initials,
          login: session.studentId,
          examName: session.examTitle || `Іспит #${session.examId}`,
          group: 'Групу не вказано'
        };
        this.cdr.detectChanges();
      },
      error: () => {
        this.studentInfo = {
          name: `Сесія #${sessionId}`,
          initials: 'СЕ',
          login: `session_${sessionId}`,
          examName: `Іспит сесії #${sessionId}`,
          group: 'Групу не вказано'
        };
      }
    });

    // 3. Load video chunks for this session
    this.player.load(sessionId, this.player.stream, targetViolation.relativeTimestampSeconds);
  }

  changeStream(stream: EvidenceStream): void {
    if (this.currentViolation) {
      this.player.load(this.currentViolation.examSessionId, stream, this.player.captureTime);
    }
  }

  selectChunk(index: number): void {
    this.player.selectChunk(index);
    this.activeMarker = null;
  }

  private evidenceRequest?: Subscription;
  sessionExamId: number | null = null;
  private drafts = new Map<number, string>();
  reviewSuccess = '';
  selectedDecision: 'Confirmed' | 'Dismissed' | 'NoViolation' | 'InsufficientEvidence' | '' = '';
  selectObservation(v: ViolationAlertDto): void {
    if (this.reviewing) return;
    if (this.currentViolation?.id === v.id) return;
    if (this.currentViolation) this.drafts.set(this.currentViolation.id, this.reviewNotes);
    this.evidenceRequest?.unsubscribe();
    this.evidenceError = "";
    this.location.replaceState('/violation/' + v.id);
    this.currentViolation = v; this.violationId = String(v.id); this.activeMarker = v;
    this.reviewNotes = this.drafts.get(v.id) ?? v.reviewNotes ?? '';
    this.selectedDecision = ''; this.reviewError = ''; this.reviewSuccess = '';
    if (this.evidenceImageUrl) URL.revokeObjectURL(this.evidenceImageUrl);
    this.evidenceImageUrl = '';
    if (!v.eventId) return;
    this.evidenceRequest = this.violationService.getEvidence(v.eventId)
      .pipe(takeUntil(this.destroyed))
      .subscribe({
        next: blob => {
          this.evidenceImageUrl = URL.createObjectURL(blob);
          this.cdr.detectChanges();
        },
        error: () => {
          this.evidenceError = 'Кадр спостереження недоступний. Перевірте запис.';
          this.cdr.detectChanges();
        },
      });
  }

  get reviewHistory(): { decision: string; notes: string; at: string; reviewerId: string }[] {
    try { const entries = JSON.parse(this.currentViolation?.reviewHistoryJson || '[]'); return Array.isArray(entries) ? entries.slice().reverse() : []; } catch { return []; }
  }
  reloadObservation(): void {
    const target = this.currentViolation;
    if (!target || this.reviewing) return;
    this.violationService.getById(target.id).pipe(takeUntil(this.destroyed)).subscribe({next: fresh => {
      if (this.currentViolation !== target) return;
      this.drafts.set(target.id, this.reviewNotes); this.currentViolation = null;
      this.seekToViolation(fresh); this.cdr.detectChanges();
    },error: () => { this.reviewError = 'Не вдалося оновити спостереження.'; this.cdr.detectChanges(); }});
  }
  saveSelected(next = false): void { if (this.selectedDecision) this.saveReview(this.selectedDecision, next); }
  seekToViolation(v: ViolationAlertDto): void {
    if (this.reviewing) return;
    this.selectObservation(v);
    this.evidenceError = '';
    if (!this.player.seekToEvent(v.relativeTimestampSeconds)) {
      this.player.error = 'Фрагмент для цього моменту відсутній або час невідомий.';
      return;
    }
    this.activeMarker = v;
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

  formatTime(sec: number): string {
    const total = Math.floor(sec || 0);
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  }

  goBack(): void {
    this.location.back();
  }

  reviewNotes = '';
  reviewError = '';
  reviewing = false;
  confirmViolation(): void { this.saveReview('Confirmed'); }
  rejectViolation(): void { this.saveReview('Dismissed'); }
  noViolation(): void { this.saveReview('NoViolation'); }
  insufficientEvidence(): void { this.saveReview('InsufficientEvidence'); }
  private saveReview(decision: 'Confirmed' | 'Dismissed' | 'NoViolation' | 'InsufficientEvidence', advance = false): void {
    if (!this.currentViolation || this.reviewing) return;
    if (!this.reviewNotes.trim()) { this.reviewError = 'Поясніть рішення після перегляду контексту.'; return; }
    const target = this.currentViolation;
    this.reviewing = true;
    this.reviewError = '';
    this.violationService.markAsReviewed(this.currentViolation.id, decision, this.reviewNotes, this.currentViolation.reviewVersion).pipe(takeUntil(this.destroyed)).subscribe({
      next: () => {
        this.selectedDecision = '';
        this.reviewing = false; target.reviewDecision = decision; target.reviewNotes = this.reviewNotes;
        target.isReviewed = true;
        this.sessionViolations = this.sessionViolations.map(v => v.id === target.id ? target : v);
        this.reviewSuccess = `Рішення для спостереження #${target.id} збережено.`;
        if (advance) {
          const next = this.sessionViolations.find(v => v.id !== target.id && ['Pending','LegacyReviewed'].includes(v.reviewDecision));
          if (next) this.seekToViolation(next);
          else this.reviewSuccess += ' Нових спостережень у цій спробі немає.';
        }
        this.violationService.getById(target.id).pipe(takeUntil(this.destroyed)).subscribe({next: fresh => {
          Object.assign(target, fresh);
          this.cdr.detectChanges();
        }, error: () => {}});
        this.cdr.detectChanges();
      },
      error: error => { this.reviewing = false; this.reviewError = error.error?.message || 'Рішення не збережено. Перевірте з’єднання та спробуйте повторно.'; this.cdr.detectChanges(); }
    });
  }
}
