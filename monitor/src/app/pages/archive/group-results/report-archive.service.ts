import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { EMPTY, expand, map, reduce } from 'rxjs';
import { environment } from '../../../../environments/environment';
import { ExamDto } from '../../../services/exam.service';
import { ExamSessionDto } from '../../../services/session.service';
import { StudentDto } from '../../../services/student.service';
import { buildQueue, Lane, reviewItem, ReviewItem } from '../reports-hub/review-queue';
import { GroupResultRow, groupResults } from './group-results.model';

export interface ArchiveCatalog {
  groups: string[];
  exams: Pick<ExamDto, 'id' | 'title' | 'allowedGroup' | 'scheduledStartTime'>[];
  history: {examId: number; group: string}[];
}

interface ArchivePage {
  students: StudentDto[];
  sessions: ExamSessionDto[];
  total: number;
  matched: number;
  accepted: number;
  finished: number;
}

@Injectable({providedIn: 'root'})
export class ReportArchiveService {
  private http = inject(HttpClient);
  private url = environment.apiUrl + '/report-archive';

  catalog() {
    return this.http.get<ArchiveCatalog>(this.url + '/catalog');
  }

  page(group: string, examId: number, page: number, search = '', pendingOnly = false, pageSize = 50) {
    return this.http.get<ArchivePage>(this.url, {params: {group, examId, page, search, pendingOnly, pageSize}})
      .pipe(map(data => ({
        rows: groupResults(data.students, data.sessions, group, examId),
        total: data.total, matched: data.matched, finished: data.finished, accepted: data.accepted
      })));
  }

  queue(group: string, examId: number, lane: Lane, search: string, pendingOnly: boolean) {
    const fetch = (page: number) => this.page(group, examId, page, search, pendingOnly, 100);
    return fetch(1).pipe(
      expand((data, index) => (index + 1) * 100 < data.matched ? fetch(index + 2) : EMPTY),
      reduce((items, data) => {
        for (const row of data.rows) {
          const item = reviewItem(row);
          if (item) items.push(item);
        }
        return items;
      }, [] as ReviewItem[]),
      map(items => buildQueue(items, lane))
    );
  }

  // Export ignores the current page and search. Retain only the CSV cells between requests.
  exportRows(group: string, examId: number, cells: (row: GroupResultRow) => string[]) {
    const fetch = (page: number) => this.page(group, examId, page, '', false, 100);
    return fetch(1).pipe(
      expand((data, index) => (index + 1) * 100 < data.total ? fetch(index + 2) : EMPTY),
      reduce((rows, data) => {
        rows.push(...data.rows.map(cells));
        return rows;
      }, [] as string[][])
    );
  }
}
