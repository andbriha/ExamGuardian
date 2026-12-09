# ExamGuardian

ExamGuardian helps educational institutions run remote exams, check who is taking them and review whether the exam rules were followed. It brings student groups, questions, identity checks, recordings and results into one system.

Students take exams in a desktop application. Teachers prepare and review them in a web panel. The institution can host the system on its own servers and manage access to exam materials.

## What it solves

A test score shows how many answers were correct, but says little about who completed the work or whether they received outside help. Watching a whole group over a video call also makes it difficult to follow each participant and find relevant moments afterwards.

ExamGuardian combines identity checks, checks for prohibited software, and camera and audio analysis. It keeps observations alongside recordings of the camera and screen, helping teachers understand what happened during each attempt. Saved answers and recordings can be sent again after a temporary connection loss, within the exam's time limits and recording delivery period.

## What the system consists of

The student application and teacher panel connect to shared services hosted by the institution. Each part has a clear role:

```mermaid
flowchart LR
    Student["Student application<br/>Equipment checks, questions and answers<br/>Camera, microphone and screen recording"]
    Teacher["Teacher web panel<br/>Groups and exam preparation<br/>Review and reports"]

    subgraph Institution["Institution's servers"]
        Exams["Exam management<br/>Schedules, rules and saved answers<br/>Scores and teacher decisions"]
        Analysis["AI analysis<br/>Identity checks<br/>Image and audio analysis"]
        Storage[("Data and recordings<br/>Student records and exam attempts<br/>Photos, recordings and results")]
    end

    Student <-->|"Questions, answers and recordings"| Exams
    Student -->|"Images and audio"| Analysis
    Analysis -->|"Identity check results"| Student
    Analysis -->|"Observations for review"| Exams
    Teacher <-->|"Exam setup, review and results"| Exams
    Exams <-->|"Save and retrieve"| Storage
```

AI analysis highlights moments that may need attention. Exam management keeps them with the student's attempt, and the teacher uses the panel to review the recordings and make a decision.

## An exam from start to finish

1. **Prepare the group.** The teacher adds or imports a student list, registers reference photos and provides students with their login details.
2. **Set the exam.** The teacher creates or imports supported questions, sets the schedule and decides which materials and activities are allowed.
3. **Check readiness.** Students install the application, check their camera and microphone, and complete short identity checks before starting.
4. **Complete the work.** The application saves answers and records the exam. The teacher can follow progress, while automated analysis highlights moments for review.
5. **Review and share results.** The teacher examines relevant recordings, explains their decision and prepares a group report or exports approved grades for import into Moodle.

An automated flag asks the teacher to look more closely. The teacher decides whether a rule was broken. The score for answers stays separate from that decision, and missing recordings are shown as incomplete information.

## Using ExamGuardian in an institution

The institution arranges hosting and support, chooses its exam rules, and decides who may access recordings and how long to keep them. Teachers then organise exams through the web panel; students receive the application and preparation instructions.

A practical introduction starts with a small trial group. Students check their equipment and practise the admission steps, while teachers become familiar with reviewing recordings and producing results.

ExamGuardian is a working pilot under active development. Recognition quality, device compatibility and performance with larger groups still need practical evaluation before wider adoption.

See the [teacher guide](web-site/src/pages/guide/index.mdx) for the exam workflow and the [documentation](web-site/README.md) for setup and technical details.
