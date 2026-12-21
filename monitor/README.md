# ExamGuardian teacher panel

Teachers use the Angular 20 panel to manage groups, prepare exams, monitor attempts and review results. Start with the [teacher guide](../web-site/src/pages/guide/index.mdx) for the workflow or the [setup guide](../web-site/src/pages/start/index.mdx) for a working environment.

## Run the panel

For an end-to-end exam, start the stack from the repository root with `./run.ps1` and use the monitor URL printed by the launcher. Nginx routes the panel's relative `/api` requests to Core.

For frontend work, run these commands from `monitor/` with Node.js and npm installed.

```powershell
npm ci
npm start
```

The Angular development server serves the interface. For sign-in and exam data, the same origin must also route `/api` to a running Core instance. The development server alone does not start Core, PostgreSQL or Inference.

## Find a feature

| Task | Start here |
|---|---|
| Change navigation | [Routes](src/app/app.routes.ts) keep sign-in in the initial bundle. The 11 examiner pages load on demand. |
| Follow a participant | [Live roster](src/app/pages/live/monitor/live-roster.ts) computes status. [Alert queue](src/app/pages/live/monitor/alert-queue.ts) limits observations to current sessions. [Attempt decisions](src/app/pages/live/monitor/attempt-decisions.ts) handles interruptions and termination. |
| Review a recording | [Evidence player](src/app/services/evidence-player.ts) and [timeline](src/app/services/evidence-timeline.ts) connect an observation to the correct clip. |
| Trace a question or edit | [Question history](src/app/review/question-history.ts) groups visits. [Attempt tracks](src/app/review/attempt-tracks.ts) and [recording context](src/app/services/recording-context.ts) align those visits, server saves and recordings by time since exam entry. |
| Save an observation decision | [Observation review](src/app/pages/archive/violation-detail/observation-review.ts) keeps drafts by observation and refreshes the version after a save. |
| Change the group table | [Group results](src/app/pages/archive/group-results/group-results.ts) manages filters and pages. [Report archive service](src/app/pages/archive/group-results/report-archive.service.ts) requests only the selected page. |
| Print an individual report | [Attempt report](src/app/pages/archive/reports-hub/attempt-report.ts) prepares a document on demand for a finished attempt. |

## Verify changes

```powershell
npm run build
npm test -- --watch=false --browsers=ChromeHeadless
```

The browser tests require Chrome. [Report tests](src/app/pages/archive/reports-hub/reports-hub.spec.ts) cover cancellation, group totals, export across pages and printable reports. The [Core contracts](../tests/test_core_contract.py) exercise the API against PostgreSQL. See [archive measurements](../web-site/reference/performance.md#archive-queries) for the workload behind the database index.
