export const sections = [
  {
    title: 'How it works',
    description: 'Understand the design principle, what recordings can and cannot prove, and how human review works.',
    items: [
      { title: 'Why & limits', href: '/why' },
      { title: 'One exam, two perspectives', href: '/docs/one-exam' },
      { title: 'Review an answer', href: '/docs/review-evidence' },
    ]
  },
  {
    title: 'Setup and operations',
    description: 'Start a local installation, run a practice exam and verify delivery before inviting a class.',
    items: [
      { title: 'First practice exam', href: '/docs/first-run' },
      { title: 'Install and configure', href: '/start' },
      { title: 'Student setup', href: '/docs/07-student-portal' },
      { title: 'Teacher guide', href: '/guide' },
      { title: 'Troubleshoot startup', href: '/docs/diagnostics' },
    ]
  },
  {
    title: 'Privacy & compliance',
    description: 'Inspect collected data categories, GDPR / DSGVO & EU AI Act responsibilities, DSAR exports and erasure.',
    items: [
      { title: 'Data and privacy overview', href: '/docs/privacy' },
      { title: 'GDPR / DSGVO & EU AI Act', href: '/docs/gdpr-compliance' },
    ]
  },
  {
    title: 'Testing & benchmarks',
    description: 'Evaluate temporal AI accuracy on tagged realistic scenarios, author ExamScript (.exam) playbooks, and inspect load benchmarks.',
    items: [
      { title: 'Realistic AI testing', href: '/docs/ai-testing-architecture' },
      { title: 'ExamScript (.exam) guide', href: '/docs/examscript-dsl' },
      { title: 'Capacity and load results', href: '/docs/performance' },
      { title: 'Desk & phone benchmarks', href: '/docs/desk-and-phone-benchmarks' },
    ]
  },
  {
    title: 'Architecture',
    description: 'Follow an attempt across services. See where data lives, what we deliberately omit, and how deployments isolate state.',
    items: [
      { title: 'System overview', href: '/dev' },
      { title: 'People and trust boundaries', href: '/docs/01-system-context' },
      { title: 'Services and connections', href: '/docs/02-container-view' },
      { title: 'Attempt and recovery', href: '/docs/08-runtime-view' },
      { title: 'Deployment and storage', href: '/docs/09-deployment-view' },
      { title: 'What we do not build', href: '/docs/non-goals' },
    ]
  },
  {
    title: 'Code & contracts',
    description: 'Find entry points, classes, subsystem contracts and tests across Qt, Core, Inference and Angular.',
    items: [
      { title: 'Start contributing', href: '/docs/code' },
      { title: 'Qt client', href: '/docs/03-qt-client' },
      { title: 'Core API and database', href: '/docs/04-core-api' },
      { title: 'Live AI pipeline & episodes', href: '/docs/05-ai-engine' },
      { title: 'Post-exam recording review', href: '/docs/recording-review' },
      { title: 'Angular monitor', href: '/docs/06-angular-monitor' },
      { title: 'Trace a recording', href: '/docs/recording-trace' },
      { title: 'Release contract & readiness', href: '/docs/11-current-contract' },
      { title: 'Gaze & question activity', href: '/docs/gaze-and-activity' },
      { title: 'Reports, onboarding & exports', href: '/docs/reporting-and-exports' },
    ]
  }
]

export function pagePath(url: URL) {
  const base = import.meta.env.BASE_URL.replace(/\/$/, '')
  return url.pathname.slice(base.length).replace(/\/$/, '') || '/'
}

export function sectionFor(path: string) {
  return sections.find(section => section.items.some(item => item.href === path))
}
