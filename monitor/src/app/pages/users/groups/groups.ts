import { GroupAccessComponent } from './group-access';
import {
  Component,
  ChangeDetectorRef,
  OnInit,
  ElementRef,
  QueryList,
  ViewChildren,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RouterLink, ActivatedRoute } from '@angular/router';
import { forkJoin } from 'rxjs';
import { GroupService } from '../../../services/group.service';
import { GroupCredentialsComponent } from '../group-credentials/group-credentials';
import { StudentService, StudentDto } from '../../../services/student.service';

@Component({
  selector: 'app-groups',
  standalone: true,
  imports: [CommonModule, FormsModule, RouterLink, GroupCredentialsComponent, GroupAccessComponent],
  templateUrl: './groups.html',
  styleUrl: './groups.css',
})
export class GroupsComponent implements OnInit {
  @ViewChildren('tools') tools?: QueryList<ElementRef<HTMLDetailsElement>>;
  groups: string[] = [];
  students: StudentDto[] = [];
  name = '';
  selected = '';
  studentId = '';
  groupSearch = '';
  memberSearch = '';

  get visibleGroups() {
    const query = this.groupSearch.trim().toLowerCase();
    return this.groups.filter((group) => group.toLowerCase().includes(query));
  }

  get visibleMembers() {
    const query = this.memberSearch.trim().toLowerCase();
    return this.members.filter(
      (student) =>
        student.fullName.toLowerCase().includes(query) ||
        student.login.toLowerCase().includes(query),
    );
  }

  loading = true;
  saving = false;
  assigning = false;
  error = '';
  success = '';
  constructor(
    private service: GroupService,
    private studentService: StudentService,
    private cdr: ChangeDetectorRef,
    route: ActivatedRoute,
  ) {
    this.selected = route.snapshot.queryParamMap.get('group') || '';
  }
  ngOnInit() {
    this.load();
  }
  load() {
    this.loading = true;
    this.error = '';
    forkJoin({ groups: this.service.getAll(), students: this.studentService.getAll() }).subscribe({
      next: ({ groups, students }) => {
        this.groups = groups;
        this.students = students;
        if (!groups.includes(this.selected)) this.selected = groups[0] || '';
        this.loading = false;
        this.cdr.markForCheck();
      },
      error: () => {
        this.error = 'Could not load groups. Try again.';
        this.loading = false;
        this.cdr.markForCheck();
      },
    });
  }
  get members() {
    return this.students.filter((s) => s.group === this.selected);
  }
  get candidates() {
    return this.students.filter((s) => s.group !== this.selected);
  }
  count(name: string) {
    return this.students.filter((s) => s.group === name).length;
  }
  select(name: string) {
    this.tools?.forEach((tool) => (tool.nativeElement.open = false));
    this.memberSearch = '';
    this.selected = name;
    this.studentId = '';
    this.success = '';
  }
  create() {
    if (!this.name.trim() || this.saving || this.assigning || this.loading) return;
    this.saving = true;
    this.error = '';
    this.success = '';
    this.service.create(this.name.trim()).subscribe({
      next: ({ name }) => {
        this.groups = [...this.groups, name].sort((a, b) => a.localeCompare(b));
        this.groupSearch = '';
        this.select(name);
        this.name = '';
        this.saving = false;
        this.success = 'Group created. Now add students.';
        this.cdr.markForCheck();
      },
      error: (err) => {
        this.error = err.error?.message || 'Could not create the group.';
        this.saving = false;
        this.cdr.markForCheck();
      },
    });
  }
  assign() {
    if (!this.studentId || !this.selected || this.assigning || this.saving || this.loading) return;
    const id = this.studentId,
      group = this.selected;
    this.assigning = true;
    this.error = '';
    this.success = '';
    this.service.assign(id, group).subscribe({
      next: () => {
        this.students = this.students.map((s) => (s.id === id ? { ...s, group } : s));
        this.memberSearch = '';
        this.studentId = '';
        this.assigning = false;
        this.success = 'Student group updated.';
        this.cdr.markForCheck();
      },
      error: (err) => {
        this.error = err.error?.message || 'Could not change the group.';
        this.assigning = false;
        this.cdr.markForCheck();
      },
    });
  }
}
