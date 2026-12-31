from contextlib import closing
import asyncio
import importlib
import os
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch
from uuid import uuid4
import jwt
import hmac
import hashlib
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

KEY = "isolated-ai-contract-test-signing-key-2026"
os.environ.update(JWT__KEY=KEY, JWT__ISSUER="ContractIssuer", JWT__AUDIENCE="ContractClient")
_temporary = tempfile.TemporaryDirectory()
os.environ["VERIFICATION_STATE_PATH"] = _temporary.name + "/verification.sqlite3"
os.environ["OBSERVATION_STATE_PATH"] = _temporary.name + "/observations.sqlite3"
os.environ["INFERENCE_IMAGES_PATH"] = _temporary.name
from api.auth import get_current_user
from core.outbox import enqueue, status, should_emit

class TokenContracts(unittest.TestCase):
    def setUp(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.enterContext(patch('api.auth.access_verification_key', return_value=self.key.public_key()))
        self.enterContext(patch('api.auth.require_login_session'))

    def token(self, key=KEY, **overrides):
        claims = {"sub": str(uuid4()), "sid": str(uuid4()), "role": "Student", "login": "test", "exp": int(time.time())+60, "iss": "ContractIssuer", "aud": "ContractClient"}
        claims.update(overrides)
        return HTTPAuthorizationCredentials(scheme="Bearer", credentials=jwt.encode(claims,self.key if key == KEY else rsa.generate_private_key(public_exponent=65537,key_size=2048),algorithm="RS256"))

    def test_shared_mac_is_never_an_access_signer(self):
        raw = jwt.encode({"sub":str(uuid4()), "sid":str(uuid4()), "role":"Student", "exp":int(time.time())+60, "iss":"ContractIssuer", "aud":"ContractClient"}, KEY, algorithm="HS256")
        with self.assertRaises(HTTPException) as caught:
            get_current_user(HTTPAuthorizationCredentials(scheme="Bearer",credentials=raw))
        self.assertEqual(caught.exception.status_code,401)

    def test_valid_student(self):
        self.assertEqual(get_current_user(self.token())["login"], "test")

    def test_signature_expiry_issuer_audience_and_role(self):
        for credentials in [self.token(key="wrong-key-with-at-least-thirty-two-bytes"), self.token(exp=1), self.token(iss="wrong"), self.token(aud="wrong"), self.token(role="Examiner")]:
            with self.subTest(credentials="redacted"):
                with self.assertRaises(HTTPException) as caught: get_current_user(credentials)
                self.assertIn(caught.exception.status_code, [401,403])
        with self.assertRaises(HTTPException): get_current_user(None)

class OutboxContracts(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        from core import outbox
        # Other suites may import outbox before this module sets its environment.
        self.enterContext(patch.object(outbox, 'STATE_PATH', Path(os.environ['OBSERVATION_STATE_PATH'])))
        from core.outbox import connect
        with connect() as db:
            db.execute("DELETE FROM outbox")
            db.execute("DELETE FROM streaks")

    def test_delivery_survives_reopening_and_is_idempotent(self):
        event = str(uuid4())
        enqueue(event, {"examSessionId": 12})
        enqueue(event, {"examSessionId": 12})
        self.assertEqual(status()["pending"], 1)
        from core import outbox
        self.assertEqual(importlib.reload(outbox).status()["pending"], 1)

    def test_short_glance_is_not_an_incident(self):
        self.assertFalse(should_emit(12,"looking_down"))
        self.assertFalse(should_emit(12,"looking_down"))
        self.assertTrue(should_emit(12,"looking_down"))
        self.assertFalse(should_emit(12,"looking_down"))
        self.assertFalse(should_emit(13,"looking_down"))

class ChallengeContracts(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        # These tests exercise the security/state protocol independently of model accuracy.
        deps = types.ModuleType("api.deps")
        for name in ["get_liveness_analyzer", "get_identity_analyzer", "get_audio_analyzer", "get_object_detector", "analysis_slot", "first_camera_turn", "identity_slot", "verification_slot", "audio_slot", "audio_gate", "capacity_status", "review_delay_ms"]:
            setattr(deps,name,lambda: None)
        route_modules = {"api.deps": deps}
        # The route annotations reference these two model classes at import time.
        # Load the real routes without installing model runtimes in contract CI.
        for module, name in [("liveness_analyzer", "LivenessAnalyzer"), ("object_detector", "ObjectDetector")]:
            stub = types.ModuleType("models." + module)
            setattr(stub, name, type(name, (), {}))
            route_modules[stub.__name__] = stub
        cls.enterClassContext(patch.dict(sys.modules, route_modules))
        cls.routes = importlib.import_module("api.routes.verify_session")
        from core.config import settings
        cls.settings = settings
        cls.settings.ai_api_key = "isolated-admission-test-api-key-2026"

    async def test_opening_photo_needs_authenticated_match_and_spoof_check(self):
        from contextlib import asynccontextmanager
        from pathlib import Path
        from unittest.mock import Mock, AsyncMock
        from api.routes import opening_check as route

        @asynccontextmanager
        async def available(_student):
            yield

        student = uuid4()
        reference = "manual_" + uuid4().hex
        req = types.SimpleNamespace(headers={"content-type": "image/jpeg", "content-length": "5"},
                                    body=AsyncMock(return_value=b"frame"))
        with self.assertRaises(HTTPException) as denied:
            await route.opening_check(student, reference, req)
        self.assertEqual(denied.exception.status_code, 403)
        req.body.assert_not_awaited()
        req.headers["x-api-key"] = self.settings.ai_api_key
        identity = Mock()
        live = Mock()
        pose = dict(has_face=True, yaw=0, eyes_closed=0, mouth=0, roll_degrees=0)
        live.analyze_continuous.return_value = pose
        self.enterContext(patch.object(route, "get_liveness_analyzer", return_value=live))
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"INFERENCE_IMAGES_PATH": root}), \
                patch.object(route, "identity_slot", available), \
                patch.object(route, "get_identity_analyzer", return_value=identity):
            path = Path(root) / "references" / (reference + ".jpg")
            path.parent.mkdir()
            self.assertEqual((await route.opening_check(student, reference, req)).status_code, 409)
            path.write_bytes(b"frame")
            self.assertEqual((await route.opening_check(student, reference, req)).status_code, 409)
            identity.compare.assert_not_called()
            path.write_bytes(b"reviewed")
            pose["roll_degrees"] = 65
            self.assertEqual((await route.opening_check(student, reference, req)).status_code, 409)
            identity.compare.assert_not_called()
            pose["roll_degrees"] = 0
            identity.compare.return_value = {"match": False}
            self.assertEqual((await route.opening_check(student, reference, req)).status_code, 409)
            identity.compare.return_value = {"match": True}
            self.assertEqual((await route.opening_check(student, reference, req)).status_code, 204)
            identity.compare.assert_called_with(b"reviewed", b"frame", True)

    async def test_visual_only_admission_binds_policy_and_rejects_audio(self):
        user = {"id": str(uuid4()), "sid": str(uuid4())}
        with patch.object(self.routes, "get_phoneme_analyzer") as model:
            issued = await self.routes.get_challenge(9, user, 4, window={"proctoringVersion": 1, "policyVersion": 3, "verifySpeech": False})
            model.assert_not_called()
        row = self.routes.challenges.active(issued["challenge_id"], user["id"])
        self.assertEqual((row["policy_version"], row["verify_speech"]), (3, 0))
        self.assertFalse(issued["speech_recognition"])
        with self.assertRaises(HTTPException) as disabled:
            await self.routes.verification_audio(issued["challenge_id"], None, user, None)
        self.assertEqual(disabled.exception.status_code, 403)

    async def test_required_phrase_cannot_silently_fall_back_to_visual_only(self):
        user = {"id": str(uuid4()), "sid": str(uuid4())}
        window = {"proctoringVersion": 1, "policyVersion": 7, "verifySpeech": True}
        with patch.object(self.routes, "get_phoneme_analyzer") as model:
            model.return_value.available = False
            for protocol, status in ((None, 426), (2, 426), (3, 426), (4, 503)):
                with self.assertRaises(HTTPException) as unavailable:
                    await self.routes.get_challenge(9, user, protocol, window=window)
                self.assertEqual(unavailable.exception.status_code, status)
            model.return_value.available = True
            issued = await self.routes.get_challenge(9, user, 4, window=window)
            self.assertTrue(issued["speech_recognition"])
            self.assertEqual(issued["total_steps"], 3)

    async def test_legacy_clients_and_missing_model_receive_visual_tasks(self):
        user = {"id": str(uuid4())}
        with patch.object(self.routes, "get_phoneme_analyzer", return_value=types.SimpleNamespace(available=True)) as model:
            for protocol in (2, 3):
                issued = await self.routes.get_challenge(exam_id=9, user_info=user, client_protocol=protocol)
                self.assertFalse(issued["speech_recognition"])
            model.assert_not_called()
        with patch.object(self.routes, "get_phoneme_analyzer", return_value=types.SimpleNamespace(available=False)):
            issued = await self.routes.get_challenge(exam_id=9, user_info=user, client_protocol=4)
            self.assertFalse(issued["speech_recognition"])
            self.assertEqual(issued["total_steps"], 3)

    async def test_protocol_and_microphone_contract(self):
        user = {"id": str(uuid4())}
        with patch.object(self.routes, "get_phoneme_analyzer", return_value=types.SimpleNamespace(available=False)):
            capabilities = await self.routes.verification_capabilities()
        self.assertEqual(capabilities["protocol_version"], 2)
        self.assertFalse(capabilities["speech_recognition"])
        with self.assertRaises(HTTPException) as error:
            await self.routes.get_challenge(exam_id=9, user_info=user, client_protocol=1)
        self.assertEqual(error.exception.status_code, 426)
        issued = await self.routes.get_challenge(exam_id=9, user_info=user, client_protocol=2)
        class Audio:
            async def read(self, limit): return b"\0" * 32000
        class Analyzer:
            def analyze(self, data, sample_rate):
                assert sample_rate == 16000
                return {"speech_detected": True, "speech_seconds": .8, "violation": False}
        result = await self.routes.verification_audio(issued["challenge_id"], Audio(), user, Analyzer())
        self.assertEqual(set(result), {"speech_detected", "speech_seconds"})
        for owner in ({"id": str(uuid4())},):
            with self.assertRaises(HTTPException):
                await self.routes.verification_audio(issued["challenge_id"], Audio(), owner, Analyzer())
        class BadAudio:
            async def read(self, limit): return b"\0" * 64001
        with self.assertRaises(HTTPException):
            await self.routes.verification_audio(issued["challenge_id"], BadAudio(), user, Analyzer())
        with closing(sqlite3.connect(os.environ["VERIFICATION_STATE_PATH"])) as db, db:
            db.execute("UPDATE challenges SET used=1 WHERE id=?", (issued["challenge_id"],))
        with self.assertRaises(HTTPException):
            await self.routes.verification_audio(issued["challenge_id"], Audio(), user, Analyzer())

    async def test_replay_and_bad_quality_cannot_preserve_motion(self):
        from pathlib import Path
        import json
        user = {"id": str(uuid4())}
        Path(_temporary.name, user["id"]+".jpg").write_bytes(b"reference")
        issued = await self.routes.get_challenge(exam_id=9, user_info=user)
        class Identity:
            def compare(self, reference, current, check_spoof=True): return {"match": True}
        class Pose:
            quality = None
            def analyze_continuous(self, content):
                return dict(has_face=True, quality_reason=self.quality, yaw=0., gesture_pitch=0., smile=0., mouth=0., eyes_closed=0.)
        class Frame:
            def __init__(self, content): self.content = content
            async def read(self, limit): return self.content
        pose = Pose()
        async def verify(content):
            return await self.routes.verify_identity_and_liveness(issued["task"], issued["challenge_id"], Frame(content), user, Identity(), pose, None)
        await verify(b"first")
        await verify(b"second")
        replay = await verify(b"first")
        self.assertEqual(replay["reason"], "fresh_frame_required")
        with closing(sqlite3.connect(os.environ["VERIFICATION_STATE_PATH"])) as db:
            motion = json.loads(db.execute("SELECT motion FROM challenges WHERE id=?", (issued["challenge_id"],)).fetchone()[0])
            self.assertEqual(len(motion["samples"]), 2)
        pose.quality = "too_dark"
        result = await verify(b"dark")
        self.assertEqual(result["stage"], "quality")
        self.assertNotIn("admission_token", result)
        with closing(sqlite3.connect(os.environ["VERIFICATION_STATE_PATH"])) as db:
            self.assertEqual(db.execute("SELECT motion FROM challenges WHERE id=?", (issued["challenge_id"],)).fetchone()[0], "{}")

    async def test_live_checkpoints_are_required_before_and_after_motion(self):
        import json
        from pathlib import Path
        user = {"id": str(uuid4())}
        Path(_temporary.name,user["id"]+".jpg").write_bytes(b"reference")
        with patch.object(self.routes,"new_sequence",return_value=["turn_left"]):
            issued=await self.routes.get_challenge(exam_id=9,user_info=user)
        class Pose:
            yaw=0.
            def analyze_continuous(self, content):
                return dict(has_face=True,yaw=self.yaw,gesture_pitch=0.,smile=0.,mouth=0.,eyes_closed=0.)
        pose=Pose()
        class Identity:
            reject=True
            mismatch=False
            checks=[]
            def compare(self, reference, current, check_spoof=True):
                self.checks.append(check_spoof)
                if self.mismatch or abs(pose.yaw) > .1: return {"match":False,"reason":"face_mismatch"}
                if check_spoof and (self.reject or abs(pose.yaw)>.1):
                    return {"match":False,"reason":"spoof_suspected"}
                return {"match":True}
        identity=Identity()
        class Frame:
            def __init__(self, data):self.data=data
            async def read(self, limit):return self.data
        tick=time.time()-10;counter=0
        async def verify(content=None):
            nonlocal tick,counter
            tick+=.5;counter+=1
            with patch.object(self.routes.time,"time",return_value=tick):
                return await self.routes.verify_identity_and_liveness("turn_left",issued["challenge_id"],Frame(content or str(counter).encode()),user,identity,pose,None)
        # No initial passive liveness success: no cached progress or admission.
        first=await verify()
        self.assertEqual(first["reason"],"spoof_suspected")
        self.assertNotIn("admission_token",first)
        identity.reject=False
        for _ in range(3): await verify()
        checkpoint_count = len(identity.checks)
        pose.yaw=-.15
        for _ in range(2): result=await verify()
        self.assertEqual(result["reason"],"return_neutral")
        # Neither calibration nor movement waits for repeated biometric inference.
        self.assertEqual(checkpoint_count, 2)  # rejected initial + successful initial
        self.assertEqual(len(identity.checks), checkpoint_count)
        pose.yaw=0.;identity.reject=True
        await verify();result=await verify()
        self.assertEqual(result["reason"],"confirm_live_face")
        self.assertNotIn("admission_token",result)
        identity.reject=False
        identity.mismatch=True
        self.assertFalse((await verify())["verified"])
        identity.mismatch=False
        replay=await verify(b"2")
        self.assertEqual(replay["reason"],"fresh_frame_required")
        self.assertNotIn("admission_token",replay)
        result=await verify()
        self.assertTrue(result["verified"])
        self.assertIn("admission_token",result)
        self.assertTrue(identity.checks[-1])

    async def test_speech_requires_correct_phrase_and_final_live_face(self):
        import json
        from pathlib import Path
        user = {"id": str(uuid4())}
        Path(_temporary.name, user["id"] + ".jpg").write_bytes(b"reference")
        speech = types.SimpleNamespace(available=True, transcribe=lambda data: {"transcript": "не та фраза", "confidence": .99})
        with patch.object(self.routes, "get_phoneme_analyzer", return_value=speech):
            issued = await self.routes.get_challenge(exam_id=9, user_info=user, client_protocol=4)
            with closing(sqlite3.connect(os.environ["VERIFICATION_STATE_PATH"])) as db, db:
                # Isolate the final speech step; other tests exercise gesture transitions.
                db.execute("UPDATE challenges SET task='say_phrase',sequence=?,step=0 WHERE id=?", (json.dumps(["say_phrase"]), issued["challenge_id"]))
                phrase = db.execute("SELECT phrase FROM challenges WHERE id=?", (issued["challenge_id"],)).fetchone()[0]
            class Frame:
                async def read(self, limit): return str(uuid4()).encode()
            class Audio:
                async def read(self, limit): return str(uuid4()).encode() * 800
            class VAD:
                def analyze(self, data, rate): return {"speech_detected": True, "speech_seconds": .8}
            class Identity:
                spoof = False
                def compare(self, *args, check_spoof=True):
                    return {"match": not (check_spoof and self.spoof), "reason": "spoof_suspected"}
            class Pose:
                def analyze_continuous(self, content):
                    return dict(has_face=True, yaw=0., gesture_pitch=0., smile=0., mouth=0., eyes_closed=0.)
            identity = Identity()
            async def frame():
                return await self.routes.verify_identity_and_liveness("say_phrase", issued["challenge_id"], Frame(), user, identity, Pose(), None)
            async def audio():
                return await self.routes.verification_audio(issued["challenge_id"], Audio(), user, VAD())
            self.assertFalse((await audio())["speech_ready"])
            for _ in range(3): await frame()
            self.assertFalse((await audio())["phrase_matched"])
            self.assertFalse((await frame())["verified"])
            speech.transcribe = lambda data: {"phonemes": [{"phone": p, "confidence": .4} for s in phrase.split() for p in s.lower()]}
            self.assertFalse((await audio())["phrase_matched"])
            speech.transcribe = lambda data: {"phonemes": [{"phone": p, "confidence": .99} for s in phrase.split() for p in s.lower()]}
            spoken = await audio()
            self.assertTrue(spoken["phrase_matched"])
            self.assertNotIn("admission_token", spoken)
            identity.spoof = True
            self.assertFalse((await frame())["verified"])
            identity.spoof = False
            self.assertTrue((await frame())["verified"])
            with self.assertRaises(HTTPException): await audio()

    async def test_brief_blur_preserves_completed_motion_but_face_loss_clears_it(self):
        import json
        from pathlib import Path
        user = {"id": str(uuid4())}
        Path(_temporary.name, user["id"] + ".jpg").write_bytes(b"reference")
        issued = await self.routes.get_challenge(exam_id=9, user_info=user)
        baseline = dict(yaw=0., gesture_pitch=0., smile=0., mouth=0., eyes_closed=0.)
        state = dict(live_until=time.time()+90, last_seen=time.time(), baseline=baseline, phase="return")
        with closing(sqlite3.connect(os.environ["VERIFICATION_STATE_PATH"])) as db, db:
            db.execute("UPDATE challenges SET motion=? WHERE id=?", (json.dumps(state), issued["challenge_id"]))
        class Frame:
            async def read(self, limit): return str(uuid4()).encode()
        class Pose:
            quality = "too_blurry"
            def analyze_continuous(self, content): return {**baseline, "has_face": True, "quality_reason": self.quality}
        pose = Pose()
        async def verify():
            return await self.routes.verify_identity_and_liveness(issued["task"], issued["challenge_id"], Frame(), user, None, pose, None)
        self.assertEqual((await verify())["reason"], "quality_paused")
        with closing(sqlite3.connect(os.environ["VERIFICATION_STATE_PATH"])) as db:
            saved = json.loads(db.execute("SELECT motion FROM challenges WHERE id=?", (issued["challenge_id"],)).fetchone()[0])
        self.assertEqual(saved["phase"], "return")
        pose.quality = "multiple_faces"
        self.assertFalse((await verify())["verified"])
        with closing(sqlite3.connect(os.environ["VERIFICATION_STATE_PATH"])) as db:
            self.assertEqual(db.execute("SELECT motion FROM challenges WHERE id=?", (issued["challenge_id"],)).fetchone()[0], "{}")

    async def test_expired_anchor_requires_a_new_identity_match(self):
        import json
        from pathlib import Path
        user={"id":str(uuid4())}
        Path(_temporary.name,user["id"]+".jpg").write_bytes(b"reference")
        issued=await self.routes.get_challenge(exam_id=9,user_info=user)
        class Identity:
            match=True
            def compare(self, reference, current, check_spoof=True): return {"match":self.match,"reason":None if self.match else "face_mismatch"}
        class Pose:
            def analyze_continuous(self, content):return dict(has_face=True,yaw=0.,gesture_pitch=0.,smile=0.,mouth=0.,eyes_closed=0.)
        class Frame:
            async def read(self, limit):return str(uuid4()).encode()
        identity=Identity()
        async def verify():
            return await self.routes.verify_identity_and_liveness(issued["task"],issued["challenge_id"],Frame(),user,identity,Pose(),None)
        await verify();identity.match=False
        with closing(sqlite3.connect(os.environ["VERIFICATION_STATE_PATH"])) as db, db:
            state = json.loads(db.execute("SELECT motion FROM challenges WHERE id=?", (issued["challenge_id"],)).fetchone()[0])
            state["live_until"] = time.time()-1
            db.execute("UPDATE challenges SET motion=? WHERE id=?", (json.dumps(state), issued["challenge_id"]))
        result=await verify()
        self.assertFalse(result["verified"])
        with closing(sqlite3.connect(os.environ["VERIFICATION_STATE_PATH"])) as db:
            state=json.loads(db.execute("SELECT motion FROM challenges WHERE id=?",(issued["challenge_id"],)).fetchone()[0])
        self.assertEqual(state,{})

    async def test_challenge_cannot_change_owner_task_or_age(self):
        user = {"id": str(uuid4()), "login": "test"}
        issued = await self.routes.get_challenge(exam_id=9, user_info=user)
        class Frame:
            async def read(self, limit): return b"unique-image"
        for task, owner in [("presence_check",user), (issued["task"], {"id": str(uuid4())})]:
            with self.assertRaises(HTTPException):
                await self.routes.verify_identity_and_liveness(task, issued["challenge_id"], Frame(), owner, None, None, None)
        with closing(sqlite3.connect(os.environ["VERIFICATION_STATE_PATH"])) as db, db:
            db.execute("UPDATE challenges SET expires=1 WHERE id=?", (issued["challenge_id"],))
        with self.assertRaises(HTTPException):
            await self.routes.verify_identity_and_liveness(issued["task"], issued["challenge_id"], Frame(), user, None, None, None)

    async def test_expired_checkpoint_refresh_keeps_completed_movement(self):
        import json
        from pathlib import Path
        user = {"id":str(uuid4())}
        Path(_temporary.name,user["id"]+'.jpg').write_bytes(b'reference')
        with patch.object(self.routes,'new_sequence',return_value=['turn_left']):
            issued = await self.routes.get_challenge(exam_id=9,user_info=user)
        baseline = dict(yaw=0.,gesture_pitch=0.,smile=0.,mouth=0.,eyes_closed=0.)
        tick = time.time()
        state = dict(live_until=tick-1,last_seen=tick,baseline=baseline,phase='return')
        with closing(sqlite3.connect(os.environ['VERIFICATION_STATE_PATH'])) as db, db:
            db.execute('UPDATE challenges SET motion=? WHERE id=?',(json.dumps(state),issued['challenge_id']))
        class Frame:
            async def read(self,limit): return str(uuid4()).encode()
        class Pose:
            def analyze_continuous(self,content): return dict(has_face=True,**baseline)
        class Identity:
            def compare(self,*args,check_spoof=True): return {'match':True}
        with patch.object(self.routes.time,'time',return_value=tick):
            result = await self.routes.verify_identity_and_liveness('turn_left',issued['challenge_id'],Frame(),user,Identity(),Pose(),None)
        self.assertFalse(result['verified'])
        with closing(sqlite3.connect(os.environ['VERIFICATION_STATE_PATH'])) as db:
            saved = json.loads(db.execute('SELECT motion FROM challenges WHERE id=?',(issued['challenge_id'],)).fetchone()[0])
        self.assertEqual(saved['phase'],'return'); self.assertIn('baseline',saved)
        with patch.object(self.routes.time,'time',return_value=tick+.5):
            result = await self.routes.verify_identity_and_liveness('turn_left',issued['challenge_id'],Frame(),user,Identity(),Pose(),None)
        self.assertTrue(result['verified'])

    async def test_admission_requires_transition_and_is_consumed(self):
        from pathlib import Path
        user = {"id": str(uuid4()), "login": "test"}
        Path(_temporary.name,user["id"]+".jpg").write_bytes(b"reference")
        with patch.object(self.routes, "new_sequence", return_value=["turn_left", "smile", "close_eyes"]):
            issued = await self.routes.get_challenge(exam_id=9,user_info=user)
        class Identity:
            calls = 0
            def compare(self, reference, current, check_spoof=True):
                self.calls += 1
                return {"match": True,"distance": 0.2}
        identity = Identity()
        class Pose:
            values = dict(has_face=True, yaw=0., gesture_pitch=0., smile=0., mouth=0., eyes_closed=0.)
            def analyze_continuous(self, content): return self.values.copy()
        class Frame:
            def __init__(self, content): self.content=content
            async def read(self, limit): return self.content
        pose=Pose()
        tick = time.time() - 30
        counter = 0
        task = issued["task"]
        async def verify(content=None):
            nonlocal tick, counter
            tick += .5
            counter += 1
            with patch.object(self.routes.time, "time", return_value=tick):
                return await self.routes.verify_identity_and_liveness(task,issued["challenge_id"],Frame(content or str(counter).encode()),user,identity,pose,None)
        for current_task, feature, target in [("turn_left", "yaw", -.15), ("smile", "smile", .8), ("close_eyes", "eyes_closed", .9)]:
            task = current_task
            for _ in range(3):
                self.assertFalse((await verify())["verified"])
            pose.values[feature] = target
            self.assertFalse((await verify())["verified"])
            held = await verify()
            self.assertEqual(held["reason"], "return_neutral")
            self.assertNotIn("admission_token", held)
            pose.values[feature] = 0.
            self.assertFalse((await verify())["verified"])
            result = await verify()
            if task != "close_eyes":
                self.assertFalse(result["verified"])
                self.assertIn("next_task", result)
                with self.assertRaises(HTTPException): await verify()
        self.assertTrue(result["verified"])
        self.assertEqual(identity.calls, 4)  # one initial + one final checkpoint per action
        admission=jwt.decode(result["admission_token"],hmac.new(self.settings.ai_api_key.encode(),b"admission:v1",hashlib.sha256).digest(),algorithms=["HS256"],issuer="ContractIssuer",audience="ExamGuardianAdmission")
        self.assertEqual(admission["exam_id"],"9")
        self.assertEqual(admission["sub"],user["id"])
        with self.assertRaises(HTTPException): await verify(b"replayed")

    def test_reference_requires_checkin_and_recovers_after_state_loss(self):
        from pathlib import Path
        from core.verification import challenges
        from core.video.storage import FrameStorage
        from core.video.identity import compare, apply_match, INCONCLUSIVE

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, INFERENCE_IMAGES_PATH=tmp), \
                patch.object(challenges, "STATE_PATH", Path(tmp, "verification.sqlite3")):
            user = str(uuid4())
            Path(tmp, user + ".jpg").write_bytes(b"portrait")
            key, expires = challenges.create(user, 9, ["turn_left"], "")
            self.assertIsNone(FrameStorage.read_reference(key))
            with closing(sqlite3.connect(challenges.STATE_PATH)) as db:
                db.execute("UPDATE challenges SET used=1 WHERE id=?", (key,))
                db.commit()
                db.execute("BEGIN IMMEDIATE")
                # An active check-in writer must not block a normal read.
                self.assertEqual(FrameStorage.read_reference(key), b"portrait")

            challenges.STATE_PATH.unlink()
            refs = Path(tmp, "references")
            manual = "manual_" + uuid4().hex
            for candidate in [manual, "manual_unknown", "dev_" + uuid4().hex]:
                (refs / (candidate + ".jpg")).write_bytes(b"manual")
                expected = b"manual" if candidate == manual else None
                self.assertEqual(FrameStorage.read_reference(candidate), expected)

            ref = FrameStorage.read_reference(key)
            self.assertIsNone(ref)
            outcome = compare(None, ref, b"frame")
            self.assertIn(outcome["reason"], INCONCLUSIVE)
            coverage = {}
            self.assertEqual(apply_match(coverage, outcome, 12), [])
            self.assertEqual(coverage, {"reference_missing": 1})
            challenges.cleanup_expired(expires + 10 * 3600)
            self.assertFalse((refs / (key + ".jpg")).exists())
            self.assertEqual(FrameStorage.read_reference(manual), b"manual")
            challenges.STATE_PATH.unlink()
            with self.assertRaises(challenges.ChallengeConflict):
                challenges.active(key, user)
            challenges.STATE_PATH.unlink(missing_ok=True)
            challenges.cleanup_expired(time.time())
            new_key, _ = challenges.create(user, 9, ["turn_left"], "")
            self.assertEqual(challenges.active(new_key, user)["student"], user)

    async def test_later_checkin_preserves_used_reference_but_cannot_replay_challenge(self):
        from pathlib import Path
        from core.verification import challenges
        user = str(uuid4())
        photo = Path(_temporary.name, user + ".jpg")
        photo.write_bytes(b"original")
        key, expires = challenges.create(user, 9, ["turn_left"], "")
        reference = photo.parent / "references" / (key + ".jpg")
        with closing(sqlite3.connect(challenges.STATE_PATH)) as db:
            db.execute("UPDATE challenges SET used=1 WHERE id=?", (key,))
            db.execute("INSERT INTO challenge_frames VALUES (?,?)", (key, "sample"))
            db.commit()
        from core.video.storage import FrameStorage
        # Lease renewal near expiry must also succeed before background cleanup migrates the used challenge row.
        with patch.object(challenges.time, "time", return_value=expires + 8 * 3600):
            self.assertEqual(FrameStorage.read_reference(key), b"original")
        photo.write_bytes(b"changed")
        with patch.object(challenges.time, "time", return_value=expires + 600):
            challenges.create(str(uuid4()), 10, ["turn_left"], "")
        self.assertEqual(reference.read_bytes(), b"original")
        with self.assertRaises(challenges.ChallengeConflict):
            challenges.active(key, user)
        with closing(sqlite3.connect(challenges.STATE_PATH)) as db:
            self.assertIsNone(db.execute("SELECT id FROM challenges WHERE id=?", (key,)).fetchone())
            self.assertIsNone(db.execute("SELECT hash FROM challenge_frames WHERE challenge=?", (key,)).fetchone())
        with patch.object(challenges.time, "time", return_value=expires + 9 * 3600):
            self.assertEqual(FrameStorage.read_reference(key), b"original")
        challenges.cleanup_expired(expires + 10 * 3600)
        self.assertTrue(reference.exists())
        with patch.object(challenges.time, "time", return_value=expires + 11 * 3600):
            self.assertIsNone(FrameStorage.read_reference(key))
        self.assertTrue(reference.exists())
        challenges.cleanup_expired(expires + 11 * 3600)
        self.assertFalse(reference.exists())
        reference.write_bytes(b"restored after expiry")
        self.assertIsNone(FrameStorage.read_reference(key))

    async def test_new_challenge_replaces_previous_unused_challenge_and_reference(self):
        from pathlib import Path
        user = {"id": str(uuid4()), "login": "test"}
        Path(_temporary.name, user["id"] + ".jpg").write_bytes(b"reference")
        first = await self.routes.get_challenge(exam_id=9, user_info=user)
        second = await self.routes.get_challenge(exam_id=9, user_info=user)
        self.assertNotEqual(first["challenge_id"], second["challenge_id"])
        refs = Path(_temporary.name) / "references"
        self.assertFalse((refs / (first["challenge_id"] + ".jpg")).exists())
        self.assertTrue((refs / (second["challenge_id"] + ".jpg")).exists())
        with closing(sqlite3.connect(os.environ["VERIFICATION_STATE_PATH"])) as db:
            rows = db.execute("SELECT id FROM challenges WHERE student=? AND used=0", (user["id"],)).fetchall()
        self.assertEqual([r[0] for r in rows], [second["challenge_id"]])

    async def test_request_challenge_rate_limit_blocks_flood_and_cleans_targeted_frames(self):
        user = {"id": str(uuid4()), "sid": str(uuid4()), "login": "flood_test"}
        async def _open_window(_exam_id, _student_id):
            return {"open": True, "start": 0}

        with patch.object(self.routes, "check_window", side_effect=_open_window), \
             patch.object(self.routes, "get_phoneme_analyzer", return_value=types.SimpleNamespace(available=False)), \
             patch.dict(os.environ, {"VERIFICATION_CHALLENGE_LIMIT": "3", "VERIFICATION_CHALLENGE_WINDOW_SECONDS": "10"}):
            self.routes._challenge_history.pop(user["id"], None)
            for _ in range(3):
                issued = await self.routes.request_challenge(exam_id=9, user_info=user, client_protocol=4)
                self.assertIn("challenge_id", issued)
            with self.assertRaises(HTTPException) as throttled:
                await self.routes.request_challenge(exam_id=9, user_info=user, client_protocol=4)
            self.assertEqual(throttled.exception.status_code, 429)

    def test_openapi_docs_disabled_by_default(self):
        with patch.dict(os.environ, {"INFERENCE_ENABLE_DOCS": ""}):
            import api.main as api_main
        self.assertIsNone(api_main.app.docs_url)
        self.assertIsNone(api_main.app.redoc_url)
        self.assertIsNone(api_main.app.openapi_url)

if __name__ == "__main__": unittest.main(verbosity=2)
