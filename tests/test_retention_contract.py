"""Retention deletes media while retaining the academic and review audit trail."""
import json
import os
import subprocess
import unittest
from exam_fixture import ExamFixture
import contract_client as c

API=os.environ.get('EXAMGUARDIAN_TEST_API_CONTAINER','')
DB=os.environ.get('EXAMGUARDIAN_TEST_DB_CONTAINER','')

@unittest.skipUnless(c.is_disposable_contract_env() and API.startswith('examguardian-') and DB.startswith('examguardian-'),'Requires explicitly disposable containers')
class RetentionContract(unittest.TestCase):
    def test_reviewed_media_expires_without_erasing_result(self):
        ExamFixture.setUpClass(); f=ExamFixture(); f.record_question_activity = True; f.setUp()
        _,session=f.start(); sid=session['id']; token=f.students[0][1]
        self.assertEqual(c.upload_video(sid,1,token)[0],200)
        answers={str(f.exam['questions'][0]['id']):0}
        self.assertEqual(c.request(f"/api/Exams/{f.exam['id']}/submit",'POST',{'sessionId':sid,'answers':answers},token)[0],200)
        self.assertEqual(c.request(f'/api/ExamSessions/{sid}/review','POST',{'verdict':'Inconclusive','notes':'Retention contract fixture'},f.teacher)[0],200)
        journal = f"/api/video/{sid}/timeline/questions"
        self.assertIsNotNone(c.request(journal, token=f.teacher)[1]["questions"][0]["savedAt"])
        sql=f"""UPDATE "Sessions" SET "EndTime"=NOW()-INTERVAL '9 days', "IntegrityReviewedAt"=NOW()-INTERVAL '9 days' WHERE "Id"={sid};"""
        subprocess.run(['docker','exec',DB,'psql','-U','tester','-d','examguardian_test','-v','ON_ERROR_STOP=1','-c',sql],check=True,capture_output=True)
        def maintenance(mode):
            result=subprocess.run(['docker','exec','-e','Retention__Days=7',API,'dotnet','Api.dll','--retention-'+mode],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            return result.stdout
        preview=maintenance('preview')
        plan=next(json.loads(line) for line in preview.splitlines() if line.startswith('{'))
        self.assertIn(sid,plan['sessionIds'])
        media=f'/app/ExamVideos/{sid}/chunk_000001.mp4'
        self.assertEqual(subprocess.run(['docker','exec',API,'test','-f',media]).returncode,0)
        maintenance('apply')
        self.assertEqual(c.request(journal, token=f.teacher)[0], 404)
        self.assertEqual(subprocess.run(['docker','exec',API,'test','-f',media]).returncode,1)
        self.assertEqual(subprocess.run(['docker','exec',API,'test','-f',media+'.json']).returncode,0)
        _,saved=c.request(f'/api/ExamSessions/{sid}',token=f.teacher)
        self.assertEqual(saved['evidenceStatus'],'Expired'); self.assertEqual(saved['score'],100)
        self.assertTrue(saved['scoreCalculated']); self.assertEqual(saved['integrityVerdict'],'Inconclusive')
        self.assertEqual(len(json.loads(saved['integrityHistoryJson'])),1)
        sql=f"""SELECT "SavedAnswersJson" FROM "Sessions" WHERE "Id"={sid} AND "AnswerReceiptsJson" IS NULL;"""
        output=subprocess.run(['docker','exec',DB,'psql','-U','tester','-d','examguardian_test','-At','-c',sql],check=True,capture_output=True,text=True).stdout
        self.assertEqual(json.loads(output.strip()),answers)

    def test_on_demand_exam_media_purge_frees_reviewed_sessions_and_protects_unreviewed_or_exports(self):
        ExamFixture.setUpClass(); f=ExamFixture(); f.record_question_activity = True; f.setUp()
        _,reviewed_session=f.start(0); rsid=reviewed_session['id']; rtoken=f.students[0][1]
        _,pending_session=f.start(1); psid=pending_session['id']; ptoken=f.students[1][1]
        self.assertEqual(c.upload_video(rsid,1,rtoken)[0],200)
        self.assertEqual(c.upload_video(rsid,1,rtoken,stream='screen')[0],200)
        self.assertEqual(c.upload_video(psid,1,ptoken)[0],200)
        self.assertEqual(c.upload_video(psid,1,ptoken,stream='screen')[0],200)
        answers={str(f.exam['questions'][0]['id']):0}
        self.assertEqual(c.request(f"/api/Exams/{f.exam['id']}/submit",'POST',{'sessionId':rsid,'answers':answers},rtoken)[0],200)
        self.assertEqual(c.request(f"/api/Exams/{f.exam['id']}/submit",'POST',{'sessionId':psid,'answers':answers},ptoken)[0],200)
        self.assertEqual(c.request(f'/api/video/{rsid}/finalize','POST',{'camera':1,'screen':1},rtoken)[0],200)
        self.assertEqual(c.request(f'/api/video/{psid}/finalize','POST',{'camera':1,'screen':1},ptoken)[0],200)
        self.assertEqual(c.request(f'/api/ExamSessions/{rsid}/review','POST',{'verdict':'Accepted','notes':'Ready for immediate pre-exam disk cleanup'},f.teacher)[0],200)

        def purge_exam(apply_changes=False):
            cmd=['docker','exec',API,'dotnet','Api.dll','--purge-exam-media',str(f.exam['id'])]
            if apply_changes:
                cmd.append('--apply')
            result=subprocess.run(cmd,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            return next(json.loads(line) for line in result.stdout.splitlines() if line.startswith('{'))

        preview=purge_exam(False)
        self.assertTrue(preview['canApply'])
        self.assertEqual(preview['sessionIds'],[rsid])
        self.assertEqual(preview['skippedSessionIds'],[psid])
        self.assertGreater(preview['estimatedFreedBytes'],0)

        applied=purge_exam(True)
        self.assertEqual(applied['sessionIds'],[rsid])
        self.assertEqual(applied['skippedSessionIds'],[psid])
        self.assertGreater(applied['freedBytes'],0)

        reviewed_media=f'/app/ExamVideos/{rsid}/chunk_000001.mp4'
        pending_media=f'/app/ExamVideos/{psid}/chunk_000001.mp4'
        self.assertEqual(subprocess.run(['docker','exec',API,'test','-f',reviewed_media]).returncode,1)
        self.assertEqual(subprocess.run(['docker','exec',API,'test','-f',reviewed_media+'.json']).returncode,0)
        self.assertEqual(subprocess.run(['docker','exec',API,'test','-f',pending_media]).returncode,0)

        status,csv_bytes=c.request(f"/api/Exams/{f.exam['id']}/grades?group=TEST",token=f.teacher)
        self.assertEqual(status,200,csv_bytes)
        csv_text=csv_bytes.decode() if isinstance(csv_bytes,(bytes,bytearray)) else str(csv_bytes)
        self.assertIn(',100',csv_text)

if __name__=='__main__': unittest.main(verbosity=2)
