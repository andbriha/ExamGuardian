import { Component, Input, ChangeDetectorRef, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { StudentDto } from '../../../services/student.service';
import { environment } from '../../../../environments/environment';

@Component({
  selector: 'app-group-credentials', standalone: true, imports: [CommonModule],
  template: `
    <section aria-label="Group credentials">
      <h4>Student credentials</h4>
      <p>PDF contains credentials for the entire group for the teacher. Downloading does not change passwords. If a password was not saved or has been changed, the document will show Unavailable.</p>
      <button class="secondary" (click)="download(false, 'pdf')" [disabled]="busy || !members.length">Download group credentials PDF</button>
      <button class="secondary" (click)="download(false)" [disabled]="busy || !members.length">Download usernames CSV</button>
      <button class="secondary" (click)="prepare()" [disabled]="busy || !members.length">Issue passwords…</button>
      @if (confirmation && confirmedGroup === group) {
        <div class="confirmation">
          <strong>New passwords for {{ confirmed.length }} students in group «{{ group }}»</strong>
          <p>Previous passwords will stop working. System-issued passwords are stored encrypted and can be retrieved again in the PDF. Save it and give each student only their own credentials.</p>
          <button class="secondary" (click)="download(true, 'pdf')" [disabled]="busy">{{ busy ? 'Generating…' : 'Replace passwords and download PDF' }}</button>
          <button class="secondary" (click)="confirmation = false" [disabled]="busy">Cancel</button>
        </div>
      }
      @if (error) { <p role="alert">{{ error }}</p> }
      @if (result) {
        <p role="status">{{ message }} <a [href]="result" [download]="filename">Download file again</a></p>
      }
    </section>`,
  styles: [`
    section { padding: 18px; background: var(--paper); border-radius: 12px; margin: 16px 0; }
    button { margin: 8px 8px 0 0; }
    .confirmation { padding: 14px; margin-top: 12px; background: var(--danger-tint); border-radius: 8px; }
    [role=alert] { color: var(--danger); }
    h4 { margin: 0 0 6px; }
  `]
})
export class GroupCredentialsComponent {
  @Input() group = '';
  @Input() members: StudentDto[] = [];
  busy = false; confirmation = false; confirmedGroup = ''; confirmed: string[] = [];
  error = ''; message = ''; result = ''; filename = '';
  private epoch = 0;
  ngOnChanges(changes: SimpleChanges) {
    if (!changes['group']) return;
    this.epoch++; this.busy=false; this.confirmation=false; this.error=''; this.message='';
    if (this.result) URL.revokeObjectURL(this.result);
    this.result='';
  }
  constructor(private http: HttpClient, private cdr: ChangeDetectorRef) {}
  prepare() { this.confirmedGroup = this.group; this.confirmed = this.members.map(s => s.id); this.confirmation = true; this.error = ''; }
  ngOnDestroy() { if (this.result) URL.revokeObjectURL(this.result); }
  download(reset: boolean, format: 'csv' | 'pdf' = 'csv') {
    if (this.busy || !this.members.length || (reset && (!this.confirmation || this.confirmedGroup !== this.group))) return;
    const group = this.group;
    const epoch = this.epoch;
    this.busy = true; this.error = '';
    const url = `${environment.apiUrl}/groups/credentials?format=${format}`;
    const request = reset ? this.http.post(url, {group, studentIds: this.confirmed}, {responseType: 'blob'}) : this.http.get(url, {params: {group}, responseType: 'blob'});
    request.subscribe({next: blob => {
      if (epoch !== this.epoch) return;
      if (this.result) URL.revokeObjectURL(this.result);
      this.result = URL.createObjectURL(blob); this.filename = `${reset || format === 'pdf' ? 'credentials' : 'logins'}-${group}.${format}`;
      const a = document.createElement('a'); a.href = this.result; a.download = this.filename; a.click();
      this.message = reset ? `New group passwords «${group}» saved. If the download did not start, use the link.` : `Group document «${group}» is ready. Passwords unchanged.`;
      this.busy = false; this.confirmation = false; this.cdr.markForCheck();
    }, error: async err => {
      if (epoch !== this.epoch) return;
      let message = reset ? 'No confirmation received. First download credentials without reissuing: passwords may already have changed.' : 'Could not generate the file. Check your connection and download again.';
      try { message = JSON.parse(await err.error.text()).message || message; } catch {}
      if (epoch !== this.epoch) return;
      this.error = message;
      this.busy = false; this.cdr.markForCheck();
    }});
  }
}
