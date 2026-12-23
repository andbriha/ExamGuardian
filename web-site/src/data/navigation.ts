export const sections = [
  {
    title: 'How it works',
    description: 'Understand the design principle, what recordings can and cannot prove, and how student data is handled.',
    items: [
      { title: 'Why & limits', href: '/why' },
      { title: 'One exam, two perspectives', href: '/docs/one-exam' },
      { title: 'Review an answer', href: '/docs/review-evidence' },
      { title: 'Data and privacy', href: '/docs/privacy' },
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
      { title: 'Capacity and test results', href: '/docs/performance' },
    ]
  },
  {
    title: 'Architecture',
    description: 'Follow an attempt across services. See where data lives, what we deliberately omit, and which component makes each decision.',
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
    title: 'Code reference',
    description: 'Find the entry point, classes and tests for a change. Trace a recording from the camera to the reviewer.',
    items: [
      { title: 'Start contributing', href: '/docs/code' },
      { title: 'Qt client', href: '/docs/03-qt-client' },
      { title: 'Core API and database', href: '/docs/04-core-api' },
      { title: 'Python inference', href: '/docs/05-ai-engine' },
      { title: 'Angular monitor', href: '/docs/06-angular-monitor' },
      { title: 'Trace a recording', href: '/docs/recording-trace' },
      { title: 'Contracts and limits', href: '/docs/11-current-contract' },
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
