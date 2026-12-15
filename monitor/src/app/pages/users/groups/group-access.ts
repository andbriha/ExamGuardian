import { Component, Input, OnChanges, ChangeDetectorRef } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient } from '@angular/common/http';
import { environment } from '../../../../environments/environment';
interface TeacherAccess {
  id: string;
  fullName: string;
  administrator: boolean;
  assigned: boolean;
}
@Component({
  selector: 'app-group-access',
  standalone: true,
  imports: [CommonModule],
  template: ` <button type="button" (click)="load()" [disabled]="busy || !group">
      {{ busy ? 'Updating…' : opened ? 'Refresh teacher list' : 'Show teachers' }}
    </button>
    <p *ngIf="error" role="alert">{{ error }}</p>
    <section *ngIf="opened" aria-label="Group access">
      <p>Assignment grants access to students, photos and credentials in this group.</p>
      <ul>
        <li *ngFor="let teacher of teachers">
          {{ teacher.fullName }}
          <span *ngIf="teacher.administrator"> · Administrator</span>
          <button
            *ngIf="!teacher.administrator"
            type="button"
            [disabled]="busy"
            (click)="change(teacher)"
          >
            {{ teacher.assigned ? 'Revoke access' : 'Grant access' }}
          </button>
        </li>
      </ul>
    </section>`,
  styles: [
    `
      :host {
        display: block;
        margin-top: 12px;
      }
      button {
        background: white;
        padding: 8px 12px;
        font-weight: 600;
        border-radius: 8px;
        color: var(--accent);
        border: 1px solid #bed1db;
      }
      p {
        margin: 10px 0;
        color: var(--muted);
      }
      ul {
        list-style: none;
        margin: 0;
        padding: 0;
      }
      li {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        padding: 10px 0;
        border-top: 1px solid var(--line);
      }
    `,
  ],
})
export class GroupAccessComponent implements OnChanges {
  @Input() group = '';
  teachers: TeacherAccess[] = [];
  opened = false;
  busy = false;
  error = '';
  private epoch = 0;
  constructor(
    private http: HttpClient,
    private cdr: ChangeDetectorRef,
  ) {}
  ngOnChanges() {
    ++this.epoch;
    this.opened = false;
    this.busy = false;
    this.error = '';
    this.teachers = [];
  }
  private url() {
    return `${environment.apiUrl}/groups/${encodeURIComponent(this.group)}`;
  }
  load() {
    if (this.busy || !this.group) return;
    const epoch = this.epoch;
    this.busy = true;
    this.error = '';
    this.http.get<TeacherAccess[]>(this.url() + '/access').subscribe({
      next: (rows) => {
        if (epoch !== this.epoch) return;
        this.teachers = rows;
        this.opened = true;
        this.busy = false;
        this.cdr.markForCheck();
      },
      error: (e) => {
        if (epoch !== this.epoch) return;
        this.busy = false;
        this.error =
          e.status === 403
            ? 'Assignments are managed by the school administrator.'
            : 'Could not load access. Try again.';
        this.cdr.markForCheck();
      },
    });
  }
  change(teacher: TeacherAccess) {
    if (this.busy) return;
    const epoch = this.epoch;
    this.busy = true;
    this.error = '';
    const url = this.url() + '/examiners/' + teacher.id;
    (teacher.assigned ? this.http.delete(url) : this.http.put(url, {})).subscribe({
      next: () => {
        if (epoch !== this.epoch) return;
        teacher.assigned = !teacher.assigned;
        this.busy = false;
        this.cdr.markForCheck();
      },
      error: () => {
        if (epoch !== this.epoch) return;
        this.busy = false;
        this.error = 'Access unchanged. Refresh the list and try again.';
        this.cdr.markForCheck();
      },
    });
  }
}
