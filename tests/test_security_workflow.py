"""Security regression contracts. Only the disposable loopback test deployment is allowed."""
import concurrent.futures
import http.cookies
import json
import os
import subprocess
import unittest
import urllib.request
from uuid import uuid4
from contract_client import AI_KEY, is_disposable_contract_env, request, URL, KEY, jwt_token

@unittest.skipUnless(is_disposable_contract_env(), 'Disposable test API required')
class SecurityWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, body = request('/api/Auth/login','POST',{'login':'admin','password':os.environ['EXAMGUARDIAN_TEST_PASSWORD']})
        cls.admin = body['response']['accessToken']
    def sql(self, command):
        return subprocess.check_output(['docker','exec',os.environ['EXAMGUARDIAN_TEST_DB_CONTAINER'],'psql','-U','tester','-d','examguardian_test','-Atc',command],text=True).strip()
    def account(self, teacher=False, group='Security'):
        login='sec_'+uuid4().hex; password='Security-Test-Password-2026!'
        status, student=request('/api/Students','POST',{'fullName':'Security Contract','login':login,'password':password,'group':group},self.admin)
        self.assertEqual(status,201,student)
        if teacher: self.sql(f"UPDATE \"Users\" SET \"Role\"='Examiner' WHERE \"Id\"='{student['id']}'")
        return student,login,password
    def login(self, login, password):
        req=urllib.request.Request(URL+'/api/Auth/login',json.dumps({'login':login,'password':password}).encode(),{'Content-Type':'application/json'})
        with urllib.request.urlopen(req) as response:
            body=json.load(response); cookie=http.cookies.SimpleCookie(response.headers['Set-Cookie'])
        return body['response']['accessToken'], cookie['refreshToken'].value
    def refresh(self, cookie):
        return request('/api/Auth/refresh','POST',{},extra_headers={'Cookie':'refreshToken='+cookie})
    def test_rotation_reuse_revokes_family_and_access(self):
        _,login,password=self.account(); access,refresh=self.login(login,password)
        self.assertEqual(request('/api/Auth/me',token=access)[0],200)
        self.assertEqual(self.refresh(refresh)[0],200)
        self.assertEqual(self.refresh(refresh)[0],401)
        self.assertEqual(request('/api/Auth/me',token=access)[0],401)
        self.assertNotIn(refresh,self.sql('SELECT "Hash" FROM "RefreshCredentials"'))
    def test_logout_works_without_valid_access_and_revokes_it(self):
        _,login,password=self.account(); access,refresh=self.login(login,password)
        self.assertEqual(request('/api/Auth/logout','POST',{},extra_headers={'Cookie':'refreshToken='+refresh})[0],204)
        self.assertEqual(request('/api/Auth/me',token=access)[0],401)
        self.assertEqual(self.refresh(refresh)[0],401)
    def test_dashboard_shows_only_current_owned_exams(self):
        path = '/api/Exams/active-summary'
        examiner, login, password = self.account(teacher=True)
        teacher, _ = self.login(login, password)
        _, login, password = self.account()
        student, _ = self.login(login, password)
        self.assertEqual(request(path)[0], 401)
        self.assertEqual(request(path, token=student)[0], 403)
        self.assertEqual(request(path, token=teacher), (200, []))
        from exam_fixture import ExamFixture
        fixture = ExamFixture()
        fixture.teacher = self.admin
        fixture.student_count = 1
        fixture.setUp()
        status, attempt = fixture.start()
        self.assertEqual(status, 200)
        other_live = f"/api/Exams/{fixture.exam['id']}/live-attempts"
        status, rows = request(other_live, token=self.admin)
        self.assertEqual(status, 200)
        self.assertEqual([row['id'] for row in rows], [attempt['id']])
        self.assertNotIn('savedAnswers', rows[0])
        self.assertEqual(request(other_live, token=teacher), (200, []))
        journal = f"/api/video/{attempt['id']}/timeline/questions"
        self.assertEqual(request(journal, token=teacher)[0], 404)
        grant = f"/api/groups/Security/examiners/{examiner['id']}"
        self.assertEqual(request(grant, 'PUT', {}, self.admin)[0], 204)
        body = {'title': 'Live test', 'durationMinutes': 60, 'allowedGroup': 'Security',
                'questions': [{'text': 'Choose', 'points': 1, 'correctIndex': 0, 'options': ['A', 'B']}]}
        status, exam = request('/api/Exams', 'POST', body, teacher)
        self.assertEqual(status, 201, exam)
        exam_id = int(exam['id'])
        live = f'/api/Exams/{exam_id}/live-attempts'
        self.assertEqual(request(live, token=student)[0], 403)
        self.assertEqual(request(live, token=teacher), (200, []))
        schedule = request(f'/api/Exams/{exam_id}', token=teacher)[1]
        self.assertEqual(request(path, token=teacher), (200, [{
            'id': exam_id, 'title': body['title'], 'allowedGroup': 'Security', 'durationMinutes': 60,
            'entryWindowMinutes': 0, 'entryClosesUtc': schedule['scheduledEndTime'],
            'activeAttempts': 0, 'totalAttempts': 0, 'lobbyOpen': False, 'lobbyStudents': [],
            'scheduledStartTime': schedule['scheduledStartTime']
        }]))
        status, cards = request(path, token=self.admin)
        self.assertEqual(status, 200)
        self.assertNotIn(exam_id, [card['id'] for card in cards])
        for offset in ('2 hours', '-2 hours'):
            self.sql(f"""UPDATE "Exams" SET "ScheduledStartTime"=NOW()+INTERVAL '{offset}'
                         WHERE "Id"={exam_id}""")
            self.assertEqual(request(path, token=teacher), (200, []))

    def test_parallel_refresh_consumes_once(self):
        _,login,password=self.account(); access,refresh=self.login(login,password)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            responses=list(pool.map(lambda _: self.refresh(refresh),range(2)))
        self.assertEqual(sorted(r[0] for r in responses),[200,401])
    def test_cross_site_cookie_operation_rejected(self):
        self.assertEqual(request('/api/Auth/refresh','POST',{},extra_headers={'Origin':'https://attacker.example','Sec-Fetch-Site':'cross-site'})[0],403)
        self.assertEqual(request('/api/Auth/refresh','POST',{},extra_headers={'Sec-Fetch-Site':'same-site'})[0],403)
        self.assertEqual(request('/api/Auth/refresh','POST',{},extra_headers={'Referer':'https://attacker.example/login'})[0],403)

    def test_admission_replay_blocked_on_resume_and_student_dto_redacts_proctoring_oracle(self):
        from exam_fixture import ExamFixture
        fixture = ExamFixture()
        fixture.teacher = self.admin
        fixture.student_count = 1
        fixture.setUp()
        student_id, student_token, _, _ = fixture.students[0]

        first_admission = fixture.admission(0)
        status, started = fixture.start(0, admissionToken=first_admission)
        self.assertEqual(status, 200, started)
        sid = started["id"]

        # Replaying the initial admission token on resume must be rejected (409 Conflict).
        status, replayed = fixture.start(0, admissionToken=first_admission)
        self.assertEqual(status, 409, replayed)

        # A fresh admission token succeeds on resume, and cannot be replayed again afterwards.
        second_admission = fixture.admission(0)
        status, resumed = fixture.start(0, admissionToken=second_admission)
        self.assertEqual(status, 200, resumed)
        status, replayed_second = fixture.start(0, admissionToken=second_admission)
        self.assertEqual(status, 409, replayed_second)

        # Record a live AI violation and analysis receipt; student DTO must NOT act as a live detector oracle.
        status, obs = request(
            "/api/Violations",
            "POST",
            {
                "examSessionId": sid,
                "violationType": "cell_phone",
                "confidence": 0.93,
                "relativeTimestampSeconds": 10,
                "eventId": str(uuid4()),
            },
            extra_headers={"X-Api-Key": AI_KEY},
        )
        self.assertEqual(status, 201, obs)
        self.assertEqual(
            request(
                f"/api/internal/sessions/{sid}/observed",
                "POST",
                {"studentId": student_id, "channel": "camera", "identityVerified": True, "identityChecks": 1},
                extra_headers={"X-Api-Key": AI_KEY},
            )[0],
            204,
        )

        status, hb = request(f"/api/ExamSessions/{sid}/heartbeat", "POST", {}, student_token)
        self.assertEqual(status, 200, hb)
        status, student_view = request(f"/api/ExamSessions/{sid}", token=student_token)
        self.assertEqual(status, 200, student_view)
        for view in (hb, student_view):
            self.assertEqual(view["violationCount"], 0)
            self.assertEqual(view["blockingPendingObservationCount"], 0)
            self.assertIsNone(view["lastAnalysisAt"])
            self.assertIsNone(view["lastIdentityVerifiedAt"])
            self.assertEqual(view["identityChecksCount"], 0)
            self.assertIsNone(view["integrityHistoryJson"])
            self.assertEqual(view["reviewVersion"], "")

        status, teacher_view = request(f"/api/ExamSessions/{sid}", token=self.admin)
        self.assertEqual(status, 200, teacher_view)
        self.assertEqual(teacher_view["violationCount"], 1)
        self.assertIsNotNone(teacher_view["lastAnalysisAt"])
        self.assertIsNotNone(teacher_view["integrityHistoryJson"])

        # After submitting, student cannot re-download exam questions with the old session token.
        q_id = str(fixture.exam["questions"][0]["id"])
        self.assertEqual(
            request(f"/api/Exams/{fixture.exam['id']}/submit", "POST", {"sessionId": sid, "answers": {q_id: 0}}, student_token)[0],
            200,
        )
        self.assertEqual(request(f"/api/Exams/{fixture.exam['id']}", token=student_token)[0], 404)

    def test_revoked_group_grant_blocks_grade_export_and_case_variant_shadow_group(self):
        group = "CS-SEC-" + uuid4().hex[:8]
        student, _, _ = self.account(group=group)
        teacher, t_login, t_pass = self.account(teacher=True)
        t_token, _ = self.login(t_login, t_pass)

        # Case-variant shadow group creation must be rejected (403 Forbidden).
        self.assertEqual(
            request(
                "/api/Students",
                "POST",
                {"fullName": "Shadow", "login": "sh_" + uuid4().hex[:10], "password": "Valid-Password-2026!", "group": group.lower()},
                t_token,
            )[0],
            403,
        )

        # Grant group, create exam, revoke group -> grade export must be blocked (404).
        grant_path = f"/api/groups/{group}/examiners/{teacher['id']}"
        self.assertEqual(request(grant_path, "PUT", {}, self.admin)[0], 204)
        status, exam = request(
            "/api/Exams",
            "POST",
            {
                "title": "Scoped Export",
                "durationMinutes": 60,
                "allowedGroup": group,
                "questions": [{"text": "Q1", "points": 1, "correctIndex": 0, "options": ["A", "B"]}],
            },
            t_token,
        )
        self.assertEqual(status, 201, exam)
        self.assertEqual(request(grant_path, "DELETE", token=self.admin)[0], 204)
        self.assertEqual(request(f"/api/exams/{exam['id']}/grades?group={group}", token=t_token)[0], 404)
    def test_roster_requires_assignment_and_can_be_revoked(self):
        group='private-'+uuid4().hex
        student,_,_=self.account(group=group)
        teacher,login,password=self.account(teacher=True)
        other,_=self.login(login,password)
        self.assertEqual(request('/api/Students/'+student['id'],token=other)[0],404)
        self.assertEqual(request('/api/groups/credentials?group='+group,token=other)[0],403)
        path='/api/groups/'+group+'/examiners/'+teacher['id']
        self.assertEqual(request(path,'PUT',{},other)[0],403)
        self.assertEqual(request(path,'PUT',{},self.admin)[0],204)
        self.assertEqual(request('/api/Students/'+student['id'],token=other)[0],200)
        self.assertEqual(request(path,'DELETE',token=self.admin)[0],204)
        self.assertEqual(request('/api/Students/'+student['id'],token=other)[0],404)
    def test_shared_mac_cannot_mint_access_and_jwks_has_no_private_material(self):
        forged=jwt_token({'id':str(uuid4()),'role':'Examiner','iss':'ExamGuardianTest','aud':'ExamGuardianTestClient','exp':4102444800})
        self.assertEqual(request('/api/Students',token=forged)[0],401)
        status,jwks=request('/.well-known/jwks.json');self.assertEqual(status,200)
        self.assertEqual(jwks['keys'][0]['alg'],'RS256')
        self.assertTrue(set(jwks['keys'][0]).isdisjoint({'d','p','q','dp','dq','qi'}))

    def test_login_lockout_is_scoped_to_login_and_ip(self):
        _, login_a, pass_a = self.account()
        _, login_b, pass_b = self.account()
        for _ in range(10):
            self.assertEqual(request('/api/Auth/login', 'POST', {'login': login_a, 'password': 'wrong-password'})[0], 401)
        status, locked = request('/api/Auth/login', 'POST', {'login': login_a, 'password': pass_a})
        self.assertEqual(status, 401)
        self.assertIn('Too many attempts', ' '.join(locked.get('errors', [])))
        # Another account from the same IP and repeated valid logins are unaffected.
        for _ in range(12):
            self.assertEqual(request('/api/Auth/login', 'POST', {'login': login_b, 'password': pass_b})[0], 200)

if __name__=='__main__': unittest.main(verbosity=2)
