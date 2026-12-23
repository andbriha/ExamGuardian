export type TutorialRole = 'teacher' | 'student' | 'admin'

export type Tutorial = {
  tab?: string
  role: TutorialRole
  duration: string
  height: number
  title: string
  description: string
  steps: string[]
  image: string
  alt: string
  guide: string
  youtubeId?: string
}

export const tutorials: Tutorial[] = [
  {
    tab: 'Groups',
    role: 'teacher',
    duration: '10 min',
    height: 900,
    title: 'Prepare a class and first exam',
    description: 'Import a class list, enroll reference photos, pick safe exam defaults and verify the flow on your own laptop before exam day.',
    steps: [
      'Import student names (and LMS usernames if exporting grades) and download the Group credentials PDF.',
      'Enroll a clear frontal JPEG reference photo for each student.',
      'Create a 3-question practice exam with Balanced reconnection policy and run through it once as a student.',
    ],
    image: '/guides/group-members.png',
    alt: 'Student accounts in the English B2 group',
    guide: '/guide#1-prepare-participants',
  },
  {
    tab: 'Exams',
    role: 'teacher',
    duration: '6 min',
    height: 1600,
    title: 'Configure rules, shuffling and reconnection policy',
    description: 'Choose the group, deadline, optional per-attempt shuffling and whether Wi-Fi drops near the deadline use Strict, Balanced or Lenient rules.',
    steps: [
      'Set scheduled start, waiting room (default 15 minutes) and duration.',
      'Pick Strict (server-only), Balanced (teacher reviews late edits) or Lenient (1–15 min one-time extension).',
      'Enable optional question/option shuffling and approve corrective glasses before saving.',
    ],
    image: '/guides/exam-builder.png',
    alt: 'Exam builder showing waiting room, Balanced reconnection policy, desk camera requirement and question/option shuffling',
    guide: '/guide#2-configure-the-exam',
  },
  {
    tab: 'Reports',
    role: 'teacher',
    duration: '5 min',
    height: 1240,
    title: 'Review completed exams and export grades (no live watching)',
    description: 'Come back after the deadline. Filter to Only pending decisions, approve clean attempts (contextual glances never block acceptance) and download the LMS CSV or group PDF.',
    steps: [
      'Open Reports and select the group and exam — clean attempts with 0 blocking alerts are ready for approval without replaying an hour of footage.',
      'Use Only pending decisions to focus strictly on attempts with Warning/Intervention observations, recording gaps or ungraded written responses.',
      'Export approved grades as an LMS CSV (username,grade) or a shareable group PDF.',
    ],
    image: '/guides/reports-review.png',
    alt: 'Reports archive showing group summary, Accepted and Awaiting decision verdicts, Only pending decisions filter and CSV/PDF export',
    guide: '/guide#5-review-and-record-the-outcome',
  },
  {
    role: 'teacher',
    duration: '6 min',
    height: 1100,
    title: 'Optional live desk: handle Wi-Fi drops, restarts or overrides',
    description: 'Live monitoring is optional in Strict and Balanced modes. Open it when you want to respond to mid-exam restart requests, grant Lenient extra time or issue an Admission override.',
    steps: [
      'Open Live monitoring → Resume & extra time to approve continuation or a Lenient extension with a reason.',
      'Expand Device status for camera, audio and periodic frontal identity re-check telemetry, and check Admission overrides when needed.',
      'Compare gaps across Face, Desk and Screen tracks; review late Balanced edits or accept a documented recording gap with a written justification.',
    ],
    image: '/guides/live-monitor.png',
    alt: 'Live monitor showing Resume & extra time filter, Late answers badge, Admission overrides, Device status with identity re-checks, and a face-track gap at 0:29',
    guide: '/docs/review-evidence#choose-what-happens-at-the-deadline',
  },
  {
    role: 'teacher',
    duration: '7 min',
    height: 904,
    title: 'Inspect an AI observation without jumping to conclusions',
    description: 'An AI observation is a prompt to replay 15 seconds of surrounding footage — never an automatic verdict.',
    steps: [
      'Open the flagged moment on the Attempt timeline and click Play from 3s earlier.',
      'Check Desk and Screen views alongside the question journal before interpreting a downward glance or voice spike.',
      'Confirm or dismiss the observation with a concise factual note; keep academic grading separate from integrity review.',
    ],
    image: '/guides/attempt-timeline.png',
    alt: 'Attempt timeline showing question visits, local answer edits and server save time',
    guide: '/docs/review-evidence#triage-observations',
  },
  {
    tab: 'Grading',
    role: 'teacher',
    duration: '7 min',
    height: 900,
    title: 'Grade written work and record the final verdict',
    description: 'Read each typed response, enter points once, record a separate integrity verdict and export approved grades to your LMS.',
    steps: [
      'Open Reports → Grade responses and assign whole points for every written answer (including 0 for blank responses).',
      'Review evidence delivery and observations separately, then save a reasoned verdict (Accepted, optionally with the documented-gap flag, Rejected, Inconclusive or Retake).',
      'Download the approved-grade CSV for your LMS or the shareable group PDF.',
    ],
    image: '/guides/written-marks.png',
    alt: 'Teacher grading two written answers with separate point limits',
    guide: '/guide#written-responses-and-instructor-grading',
  },
  {
    role: 'student',
    duration: '5 min',
    height: 760,
    title: 'Check your computer and two cameras a day early',
    description: 'Download your school’s matching installer, verify lighting and camera placement, and resolve any environment check warnings before exam day.',
    steps: [
      'Download ExamGuardian from your school’s /landing/ portal and verify the server address.',
      'Close messaging, remote-access and screen-recording apps; disconnect extra monitors (standard Windows security features stay on).',
      'For paper exams, mount the desk camera on the side opposite your writing hand and test a sample line in Check two cameras.',
    ],
    image: '/story/two-cameras.webp',
    alt: 'Desk prepared a day early with a laptop showing Face and Desk checks passed, blank paper, pencil and a secondary USB camera on a left-side tripod',
    guide: '/docs/07-student-portal#before-exam-day',
  },
  {
    role: 'student',
    duration: '4 min',
    height: 760,
    title: 'What to do if entry is blocked or Wi-Fi drops',
    description: 'Stay calm when a pre-exam check warns you or the connection drops mid-exam: your saved work is protected.',
    steps: [
      'If a program or display check blocks entry, close the app or unplug the extra monitor and click Check again — or ask your teacher for an audited override if it is a hardware quirk.',
      'If Wi-Fi drops during the exam, keep the desktop app open and stay in view so recordings and drafts queue locally.',
      'If the laptop shuts down, sign back in and submit a continuation explanation; even if time expires before approval, server-saved answers are preserved for review.',
    ],
    image: '/diagrams/client-recovery.svg',
    alt: 'Technical diagram of pre-exam user-space environment checks (VBS allowed, VM/RDP blocked, audited overrides) and mid-exam offline queue recovery',
    guide: '/docs/07-student-portal#if-the-computer-check-blocks-entry',
  },
  {
    role: 'admin',
    duration: '15 min',
    height: 760,
    title: 'Run a 15-student rehearsal, backup and restore test',
    description: 'Validate real hardware, TLS certificates, live identity matching and checkpoint recovery before running a graded exam.',
    steps: [
      'Launch production with run.ps1 --production or bash run.sh --production and verify Landing/ packages with Test-ClientRelease.ps1.',
      'Rehearse with real cameras, faces and a deliberate 5-minute Wi-Fi drop to measure live latency and clip recovery.',
      'Create a checkpoint with scripts/backup.sh --production ./backups/prod (or Backup.ps1) and test scripts/restore-checkpoint.sh ./backups/prod ./restore-check 55433 into an isolated target.',
    ],
    image: '/diagrams/deployment-backup.svg',
    alt: 'Self-hosted production architecture diagram showing Nginx TLS, Core API, FastAPI Inference, persistent volumes, backup checkpoint and isolated restore verification',
    guide: '/start#existing-data-backups-and-rollback',
  },
]

for (const lesson of tutorials) {
  if (lesson.youtubeId !== undefined && !/^[a-zA-Z0-9_-]{11}$/.test(lesson.youtubeId)) {
    throw new Error('Invalid YouTube video ID for ' + lesson.title)
  }
}
