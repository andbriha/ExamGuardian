import { examinerGuard } from './auth/examiner.guard';
import { Routes } from '@angular/router';

import { AuthComponent } from './auth/auth.component';

export const routes: Routes = [
  { path: '', redirectTo: 'exams', pathMatch: 'full' },
  { path: 'login', component: AuthComponent, title: 'Вхід | Online Proctoring System' },

  // Users
  {
    path: 'import-students',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/users/student-import/student-import').then(m => m.StudentImportComponent),
    title: 'Імпорт студентів | ExamGuardian',
  },
  {
    path: 'groups',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/users/groups/groups').then(m => m.GroupsComponent),
    title: 'Академічні групи | ExamGuardian',
  },
  {
    path: 'students',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/users/students/students').then(m => m.StudentsComponent),
    title: 'База студентів | Online Proctoring System',
  },
  {
    path: 'add-student',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/users/add-student/add-student').then(m => m.AddStudentComponent),
    title: 'Додати студента | Online Proctoring System',
  },
  {
    path: 'student/:id',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/users/student-detail/student-detail').then(m => m.StudentDetailComponent),
    title: 'Профіль студента | Online Proctoring System',
  },
  // Setup
  {
    path: 'exams',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/setup/exams/exams').then(m => m.ExamsComponent),
    title: 'Керування іспитами | Online Proctoring System',
  },
  {
    path: 'create-exam',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/setup/exam-builder/exam-builder').then(m => m.ExamBuilderComponent),
    title: 'Створення іспиту | Online Proctoring System',
  },

  // Live
  {
    path: 'monitoring',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/live/active-exams-hub/active-exams-hub').then(m => m.ActiveExamsHubComponent),
    title: 'Активні іспити | Online Proctoring System',
  },
  {
    path: 'monitor/:id',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/live/monitor/monitor').then(m => m.MonitorComponent),
    title: 'Live Моніторинг | Online Proctoring System',
  },

  // Archive
  {
    path: 'reports',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/archive/reports-hub/reports-hub').then(m => m.ReportsHubComponent),
    title: 'Звіти | Online Proctoring System',
  },
  {
    path: 'violation/:id',
    canActivate: [examinerGuard],
    loadComponent: () => import('./pages/archive/violation-detail/violation-detail').then(m => m.ViolationDetailComponent),
    title: 'Деталі порушення | Online Proctoring System',
  },

  { path: '**', redirectTo: 'exams' }
];
