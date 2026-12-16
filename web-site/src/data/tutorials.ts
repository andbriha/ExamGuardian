export type Tutorial = {
  tab?: string
  height: number
  title: string
  description: string
  image: string
  alt: string
  guide: string
  youtubeId?: string
}

export const tutorials: Tutorial[] = [
  {
    tab: 'Groups',
    height: 900,
    title: 'Prepare a class',
    description: 'Import a class list, check group membership and distribute individual logins before exam day.',
    image: '/guides/group-members.png',
    alt: 'Student accounts in the English B2 group',
    guide: '/guide#1-prepare-participants',
  },
  {
    tab: 'Exams',
    height: 850,
    title: 'Schedule an exam',
    description: 'Choose the class, set the deadline and add questions. Use audio clips for listening tasks or let students write a longer response.',
    image: '/guides/exam-list.png',
    alt: 'Exam schedule with status filters and links to student sessions',
    guide: '/guide#2-configure-the-exam',
  },
  {
    tab: 'Monitoring',
    height: 850,
    title: 'Monitor a session',
    description: 'Find a student, check the latest camera update and review signals alongside the screen and camera recordings.',
    image: '/guides/live-monitor.png',
    alt: 'Session list, recording player awaiting the first clip and review queue',
    guide: '/guide#4-monitor-the-attempt',
  },
  {
    tab: 'Grading',
    height: 900,
    title: 'Grade written answers',
    description: 'Read each response, assign points and check the total. Record a separate decision about exam integrity.',
    image: '/guides/written-marks.png',
    alt: 'Examiner grading two written answers with separate point limits',
    guide: '/guide#written-responses-and-instructor-grading',
  },
]

for (const lesson of tutorials) {
  if (lesson.youtubeId !== undefined && !/^[a-zA-Z0-9_-]{11}$/.test(lesson.youtubeId)) {
    throw new Error('Invalid YouTube video ID for ' + lesson.title)
  }
}
