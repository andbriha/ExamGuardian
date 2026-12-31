"""Real routing/policy/persistence with deterministic model outputs, no accuracy claim."""
import asyncio
import importlib
import json
import os
import sys
import tempfile
import types
import threading
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from fastapi import HTTPException
import cv2
import numpy as np
from core import episodes, outbox
from core.video import pipeline, storage
from core.video.runtime import FrameRuntime
from core.capacity import CapacityGate


class ContinuousRoutes(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        deps = types.ModuleType('api.deps')
        for name in ('get_identity_analyzer','analysis_slot','audio_slot','audio_gate','get_liveness_analyzer','get_object_detector','get_audio_analyzer'):
            setattr(deps,name,lambda: None)
        deps.first_camera_turn = lambda student: False
        models = {}
        for module, name in [('liveness_analyzer','LivenessAnalyzer'),('object_detector','ObjectDetector')]:
            stub=types.ModuleType('models.'+module); setattr(stub,name,type(name,(),{})); models['models.'+module]=stub
        with patch.dict(sys.modules, {'api.deps':deps, **models}):
            cls.frame=importlib.import_module('api.routes.frame')
            cls.audio=importlib.import_module('api.routes.audio')

    def setUp(self):
        self.folder=tempfile.TemporaryDirectory(); self.addCleanup(self.folder.cleanup)
        self.enterContext(patch.object(outbox,'STATE_PATH',Path(self.folder.name)/'outbox.db'))
        self.enterContext(patch.dict(os.environ,{'INFERENCE_IMAGES_PATH':self.folder.name}))
        self.gate = CapacityGate("analysis")
        runtime = self.enterContext(FrameRuntime())
        self.request = types.SimpleNamespace(
            is_disconnected=AsyncMock(return_value=False), state=types.SimpleNamespace(frame_runtime=runtime)
        )
        self.enterContext(patch.object(self.frame, "analysis_slot", self.gate.slot))
        self.audio_gate_obj = CapacityGate("audio")
        self.enterContext(patch.object(self.audio, "audio_gate", self.audio_gate_obj.slot))
        self.session={}
        for route in (self.frame,self.audio):
            self.enterContext(patch.object(route,'require_active_session',AsyncMock(side_effect=lambda *args, **kwargs:self.session)))
            self.enterContext(patch.object(route,'acknowledge_analysis',AsyncMock()))
        self.enterContext(patch.object(self.audio,'get_speech_analyzer',return_value=types.SimpleNamespace(available=False)))

    def test_recording_delay_recovers_and_respects_all_live_queues(self):
        stubs = {}
        for module, name in (("liveness_analyzer", "LivenessAnalyzer"), ("audio_analyzer", "AudioAnalyzer"),
                             ("object_detector", "ObjectDetector")):
            stubs["models." + module] = types.SimpleNamespace(**{name: object})
        with patch.dict(sys.modules, stubs):
            deps = importlib.import_module("api.deps")
            gates = {name: CapacityGate(name, workers=n)
                     for name, n in (("analysis", 4), ("audio", 4), ("verification", 1))}
            with patch.object(deps, "_gates", gates):
                self.assertEqual(deps.review_delay_ms(), 0)
                gates["analysis"].active = 1
                self.assertEqual(deps.review_delay_ms(), 100)
                for name, threshold in (("analysis", 12), ("audio", 4), ("verification", 1)):
                    gates[name].pending = threshold
                    self.assertEqual(deps.review_delay_ms(), 600)
                    gates[name].pending = 0
                    self.assertEqual(deps.review_delay_ms(), 100)
                gates["analysis"].active = 0
                self.assertEqual(deps.review_delay_ms(), 0)

    async def test_camera_spacing_recovers_after_queue_drains(self):
        for tick, (waiting, spacing) in enumerate([(0, 1), (2, 1), (3, 2), (6, 3), (10, 4), (14, 6), (0, 1)]):
            self.gate.pending = waiting
            result = await self.frame_at(tick)
            self.assertEqual(result["next_frame_interval_seconds"], spacing)

    async def test_parallel_spacing_reacts_before_the_queue_fills(self):
        spacing = self.frame.recommended_frame_interval
        self.assertEqual([spacing(n, 50, 4) for n in (0, 3, 4, 23, 24, 40, 56, 0)],
                         [1, 1, 2, 2, 3, 4, 6, 1])

    async def test_stagger_delays_second_frame_even_with_an_empty_queue(self):
        with patch.object(self.frame, "first_camera_turn", side_effect=[True, False]):
            self.assertEqual((await self.frame_at(0))["next_frame_interval_seconds"], 2)
            self.assertEqual((await self.frame_at(2))["next_frame_interval_seconds"], 1)

    async def test_classroom_budget_tracks_unique_students_and_recovers(self):
        with patch.object(self.frame.settings, "inference_frame_budget_fps", 2):
            with patch("core.capacity.monotonic", return_value=5):
                for name, expected in (("a", 1), ("b", 1), ("a", 1), ("c", 2), ("d", 2), ("e", 3)):
                    async with self.gate.slot(name):
                        self.assertEqual(self.frame.camera_interval(self.gate), expected)
            with patch("core.capacity.monotonic", return_value=14):
                async with self.gate.slot("a"):
                    self.assertEqual(self.frame.camera_interval(self.gate), 1)

    def rows(self, *, receipts=False):
        with outbox.connect() as db:
            rows = [json.loads(row[0]) for row in db.execute("SELECT payload FROM outbox")]
        return [row for row in rows if (row.get("channel") == "identity") == receipts]

    async def frame_at(self,tick,objects=(),quality=None,content=None,yaw=0,pitch=0):
        if content is None:
            content=cv2.imencode('.jpg',np.full((120,120,3),128,np.uint8))[1].tobytes()
        file=types.SimpleNamespace(size=len(content), close=AsyncMock(), read=AsyncMock(return_value=content))
        pose={'has_face':True,'quality_reason':quality,'yaw':yaw,'pitch':pitch,'mouth':0,'eyes_closed':0,
              'violations':[{'type':'looking_down','confidence':1}] if quality else []}
        self.session.update(studentId="u1", serverTimeUtc=self.session.get("serverTimeUtc", "2026-12-22T12:00:00Z"))
        return await self.frame.analyze_frame(self.request,session_token='test',user_info={},
            session_id=1,relative_ts=tick,file=file,
            liveness=types.SimpleNamespace(analyze_continuous=lambda data:pose),
            detector=types.SimpleNamespace(detect=lambda data:{'violations':list(objects)}),
            identity=types.SimpleNamespace(compare=lambda *args: {'match':True}))

    async def test_disabled_media_bypasses_analysis_and_receipts(self):
        for mode in ("Off", "RecordOnly"):
            self.session["proctoring"] = {"faceCamera": mode, "microphone": mode, "identity": "Off"}
            with self.assertRaises(HTTPException) as camera:
                await self.frame_at(0)
            self.assertEqual(camera.exception.status_code, 403)
            with self.assertRaises(HTTPException) as audio:
                await self.audio.analyze_audio(None, session_token="test", user_info={}, session_id=1,
                    relative_ts=0, sample_rate=16000, file=types.SimpleNamespace(read=AsyncMock(return_value=bytes(32000))),
                    analyzer=None)
            self.assertEqual(audio.exception.status_code, 403)
        self.frame.acknowledge_analysis.assert_not_called()
        self.audio.acknowledge_analysis.assert_not_called()
        self.assertFalse((Path(self.folder.name) / "previews").exists())

    async def test_standard_preserves_detection_without_reference_or_matching(self):
        self.session["proctoring"] = {"faceCamera": "RecordAndAnalyze", "identity": "Off"}
        with patch.object(self.request.state.frame_runtime.identity_queue, "submit") as submit, \
             patch.object(storage.FrameStorage, "read_reference") as lookup:
            for tick in range(5):
                await self.frame_at(tick, [{"type": "cell phone", "confidence": .9}])
            submit.assert_not_called()
            lookup.assert_not_called()
        self.assertEqual([row["violationType"] for row in self.rows()], ["cell_phone"])
        self.assertEqual(self.rows(receipts=True), [])

    async def test_allowed_phone_and_bad_quality_do_not_become_behavior_alerts(self):
        self.session={'allowedObjects':['cell_phone']}
        phone={'type':'cell phone','confidence':.9}
        for tick in range(4): await self.frame_at(tick,[phone],'too_dark')
        self.assertEqual(self.rows(),[])
        for tick in range(4,11): await self.frame_at(tick,[phone],'too_dark')
        rows=self.rows()
        self.assertEqual([row['violationType'] for row in rows],['analysis_unavailable'])
        self.assertEqual(rows[0]['confidence'],0)

    async def test_phone_episode_closes_without_creating_another_card(self):
        phone={'type':'cell phone','confidence':.9}
        for tick in (0,1,2): await self.frame_at(tick,[phone])
        first=self.rows()[0]
        # One missed frame at tick 3 followed by phone at tick 4 stays the same episode.
        await self.frame_at(3)
        await self.frame_at(4,[phone])
        for tick in range(5, 15):
            await self.frame_at(tick)
        rows=self.rows(); self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['eventId'],first['eventId'])
        meta = json.loads(rows[0]['metadata'])['episode']
        self.assertEqual(meta['status'],'ended')
        self.assertEqual(meta['samples'],4)
        self.assertEqual(meta['last_observed'],4)
        self.assertTrue((Path(self.folder.name)/'evidence'/(first['eventId']+'.jpg')).is_file())

    async def test_disconnected_student_does_not_start_inference_or_block_next_frame(self):
        for states in ([True], [False, True]):
            self.request.is_disconnected.side_effect = states
            with patch.object(pipeline, "process_frame") as model:
                with self.assertRaises(HTTPException) as caught:
                    await self.frame_at(0)
                self.assertEqual(caught.exception.status_code, 499)
                model.assert_not_called()
                self.frame.acknowledge_analysis.assert_not_awaited()
                self.assertEqual(self.gate.active, 0)
        self.request.is_disconnected.side_effect = None
        await self.frame_at(1)
        self.frame.acknowledge_analysis.assert_awaited_once()

    async def test_invalid_image_releases_worker_without_receipt_or_preview(self):
        for content in (b"", b"not an image"):
            with self.assertRaises(HTTPException) as caught:
                await self.frame_at(0, content=content)
            self.assertEqual(caught.exception.status_code, 400)
            self.assertEqual(self.gate.active, 0)
            self.frame.acknowledge_analysis.assert_not_awaited()
            self.assertFalse((Path(self.folder.name) / "previews/1.jpg").exists())
        await self.frame_at(1)
        self.frame.acknowledge_analysis.assert_awaited_once()

    async def test_oversized_frame_skips_queue_and_session_lookup(self):
        with patch.object(self.frame, "analysis_slot") as slot:
            with self.assertRaises(HTTPException) as caught:
                await self.frame_at(0, content=b"x" * (self.frame.MAX_FRAME_BYTES + 1))
            self.assertEqual(caught.exception.status_code, 413)
            slot.assert_not_called()
            self.frame.require_active_session.assert_not_awaited()

    async def test_receipt_does_not_hold_the_model_slot(self):
        async def acknowledge(*args, **kwargs):
            self.assertEqual(self.gate.active, 0)
        self.frame.acknowledge_analysis.side_effect = acknowledge
        await self.frame_at(0)
        self.frame.acknowledge_analysis.assert_awaited_once()

    async def test_frames_use_the_warmed_worker_even_after_model_failure(self):
        warmed = []
        def record_thread(image):
            warmed.append(threading.get_ident())
        model_stub = types.SimpleNamespace(analyze_continuous=record_thread, detect=record_thread)
        with patch.dict(os.environ, {"INFERENCE_CPU_THREADS": ""}):
            await self.request.state.frame_runtime.warmup(model_stub, model_stub)
        self.assertEqual(len(warmed), 6)
        expected = warmed[0]
        self.assertEqual(set(warmed), {expected})
        self.assertNotEqual(expected, threading.get_ident())
        calls = []
        def model(*args):
            calls.append(threading.get_ident())
            if len(calls) == 1:
                raise RuntimeError("model unavailable")
            return {"status": "processed"}
        with patch.object(pipeline, "process_frame", side_effect=model):
            with self.assertRaisesRegex(RuntimeError, "model unavailable"):
                await self.frame_at(0)
            self.assertEqual(self.gate.active, 0)
            self.frame.acknowledge_analysis.assert_not_awaited()
            self.assertEqual((await self.frame_at(1))["status"], "processed")
        self.assertEqual(calls, [expected, expected])
        self.frame.acknowledge_analysis.assert_awaited_once()

    async def test_cancelled_request_keeps_slot_until_inference_stops(self):
        started = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def model(*args):
            loop.call_soon_threadsafe(started.set)
            release.wait(timeout=3)

        with patch.object(pipeline, "process_frame", side_effect=model):
            task = asyncio.create_task(self.frame_at(0))
            try:
                await asyncio.wait_for(started.wait(), timeout=3)
                for _ in range(2):
                    task.cancel()
                    await asyncio.sleep(0)
                self.assertFalse(task.done())
                self.assertEqual(self.gate.active, 1)
            finally:
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(self.gate.active, 0)
        self.frame.acknowledge_analysis.assert_not_awaited()
        await self.frame_at(1)

    async def test_parallel_models_share_one_image_and_fail_without_evidence(self):
        started = threading.Barrier(2, timeout=3)
        seen = []
        def face(img):
            seen.append(img)
            started.wait()
            return {"has_face": False}
        def objects(img):
            seen.append(img)
            started.wait()
            raise RuntimeError("detector unavailable")
        file = types.SimpleNamespace(size=None, close=AsyncMock(), read=AsyncMock(return_value=cv2.imencode(
            ".jpg", np.zeros((120, 120, 3), np.uint8))[1].tobytes()))
        with self.assertRaisesRegex(RuntimeError, "detector unavailable"):
            await self.frame.analyze_frame(self.request, session_token="test", user_info={},
                session_id=1, relative_ts=0, file=file,
                liveness=types.SimpleNamespace(analyze_continuous=face),
                detector=types.SimpleNamespace(detect=objects), identity=None)
        self.assertIs(seen[0], seen[1])
        self.assertEqual(self.gate.active, 0)
        self.frame.acknowledge_analysis.assert_not_awaited()
        self.assertFalse((Path(self.folder.name) / "previews/1.jpg").exists())
        await self.frame_at(1)

    def test_preview_preserves_aspect_ratio_and_never_upscales(self):
        for h, w, expected in [(720, 1280, (270, 480)), (800, 400, (270, 135)),
                               (100, 800, (60, 480)), (100, 100, (100, 100))]:
            preview = storage.encode_preview(np.zeros((h, w, 3), np.uint8))
            decoded = cv2.imdecode(np.frombuffer(preview, np.uint8), cv2.IMREAD_COLOR)
            self.assertEqual(decoded.shape[:2], expected)

    async def test_large_frame_encodes_full_size_only_once_for_new_events(self):
        objects = [{'type': name, 'confidence': .9} for name in ('cell phone', 'book')]
        image = np.random.default_rng(5).integers(0, 256, (360, 640, 3), dtype=np.uint8)
        content = cv2.imencode(".jpg", image)[1].tobytes()
        decoded = cv2.imdecode(np.frombuffer(content, np.uint8), cv2.IMREAD_COLOR)
        full = cv2.imencode(".jpg", decoded)[1].tobytes()
        root = Path(self.folder.name)
        with patch.object(cv2, 'imencode', wraps=cv2.imencode) as encode:
            for tick in (0, 1, 2, 3):
                await self.frame_at(tick, objects, content=content)
            sizes = [call.args[1].shape[:2] for call in encode.call_args_list]
            self.assertEqual(sizes.count((270, 480)), 4)
            self.assertEqual(sizes.count((360, 640)), 1)
        self.assertEqual((root / 'previews/1.jpg').read_bytes(), storage.encode_preview(decoded))
        self.assertEqual(len(self.rows()), 2)
        for row in self.rows():
            self.assertEqual((root / 'evidence' / (row['eventId'] + '.jpg')).read_bytes(), full)

    async def test_two_events_share_the_captured_preview(self):
        objects = [{'type': name, 'confidence': .9} for name in ('cell phone', 'book')]
        for tick in (0, 1):
            await self.frame_at(tick, objects)
        with patch.object(cv2, 'imdecode', wraps=cv2.imdecode) as decode, \
             patch.object(cv2, 'imencode', wraps=cv2.imencode) as encode:
            await self.frame_at(2, objects)
        self.assertEqual(decode.call_count, 1)
        self.assertEqual(encode.call_count, 2)  # test input and one server JPEG
        root = Path(self.folder.name)
        preview = (root / 'previews/1.jpg').read_bytes()
        self.assertEqual(len(self.rows()), 2)
        for row in self.rows():
            self.assertEqual((root / 'evidence' / (row['eventId'] + '.jpg')).read_bytes(), preview)

    async def test_repeated_audio_has_one_analysis_and_one_receipt(self):
        calls = []

        def analyze(pcm, rate):
            calls.append(threading.get_ident())
            return {"violation": False, "speech_seconds": 0}

        async def send():
            return await self.audio.analyze_audio(
                None, session_token="test", user_info={},
                session_id=3, relative_ts=0, sample_rate=16000,
                file=types.SimpleNamespace(read=AsyncMock(return_value=bytes(32000))),
                analyzer=types.SimpleNamespace(analyze=analyze),
            )

        first = await send()
        self.assertEqual(first["status"], "processed")
        self.assertNotIn("violation", first)
        self.assertNotIn("speech_detected", first)
        self.assertEqual((await send())["status"], "duplicate")
        self.assertEqual(len(calls), 1)
        self.assertNotEqual(calls[0], threading.get_ident())
        self.audio.acknowledge_analysis.assert_awaited_once_with({}, 3, "audio", observed_at=None)

    async def test_speech_crosses_packets_but_allowed_speech_remains_silent(self):
        async def send(sid,tick):
            file=types.SimpleNamespace(read=AsyncMock(return_value=b'\x01\x00'*32000))
            analyzer=types.SimpleNamespace(analyze=lambda pcm,rate:{'speech_detected':True,'speech_seconds':len(pcm)/(rate*2),'violation':len(pcm)/(rate*2)>3})
            return await self.audio.analyze_audio(None,session_token='test',user_info={},
                session_id=sid,relative_ts=tick,sample_rate=16000,file=file,analyzer=analyzer)
        for tick in (0, 2):
            res = await send(1, tick)
            self.assertEqual(res['status'], 'processed')
            self.assertNotIn('violation', res)
            self.assertNotIn('speech_detected', res)
        self.assertEqual(self.rows(),[])  # requires two positive windows
        await send(1, 4)
        self.assertEqual(len(self.rows()),1)
        self.session={'allowSpeech':True}
        await send(2,0); await send(2,2)
        await send(2,4)
        self.assertEqual(len(self.rows()),1)

    async def test_session_check_runs_outside_model_slot(self):
        async def check_session(*args, **kwargs):
            self.assertEqual(self.gate.active, 0)
            return self.session
        with patch.object(self.frame, 'require_active_session', AsyncMock(side_effect=check_session)):
            result = await self.frame_at(0)
        self.assertEqual(result['status'], 'processed')
        self.assertIs(result['violation'], False)
        for hidden in ('violations', 'has_face', 'yaw', 'pitch', 'person_count', 'identity_coverage'):
            self.assertNotIn(hidden, result)

    async def test_side_camera_baseline_emits_single_notice_not_repeated_turns(self):
        for tick in range(25):
            result = await self.frame_at(tick, yaw=-0.32, pitch=0.02)
        rows = self.rows()
        self.assertEqual([r['violationType'] for r in rows], ['camera_off_center'])
        self.assertEqual(rows[0]['confidence'], 0)
        self.assertNotIn('identity_coverage', result)
        _, coverage = episodes.read_session_meta(1)
        self.assertEqual(coverage['face_frames'], 25)
        self.assertEqual(coverage['skipped_non_frontal'], 25)

    async def test_slow_identity_does_not_hold_a_live_slot_or_block_the_next_frame(self):
        entered, release = threading.Event(), threading.Event()
        runtime = self.request.state.frame_runtime

        def compare(*args):
            entered.set()
            release.wait(timeout=5)
            return {"match": True}

        try:
            with patch("core.video.identity.compare", side_effect=compare) as model:
                self.assertEqual((await asyncio.wait_for(self.frame_at(0), 2))["status"], "processed")
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                self.assertEqual(self.gate.active, 0)
                second = await asyncio.wait_for(self.frame_at(1), 2)
                self.assertEqual(second["status"], "processed")
                self.assertEqual(runtime.identity_queue.snapshot()["outstanding"], 1)
                self.assertEqual(self.rows(receipts=True), [])
                model.assert_called_once()
        finally:
            release.set()
            runtime.identity_queue.close()
        _, coverage = episodes.read_session_meta(1)
        self.assertEqual((coverage["checks"], coverage["face_frames"]), (1, 2))

    async def test_identity_match_reports_verified_telemetry_without_exposing_to_student(self):
        self.session = {'referenceId': 'ref-1'}
        ref_img = np.full((120, 120, 3), 128, np.uint8)
        with patch.object(storage.FrameStorage, 'read_reference', return_value=ref_img):
            result = await self.frame_at(0)
            self.request.state.frame_runtime.identity_queue.close()
        self.assertEqual(result['status'], 'processed')
        self.assertIs(result['violation'], False)
        self.assertNotIn('identity_coverage', result)
        self.assertNotIn('identity_verified', result)
        self.frame.acknowledge_analysis.assert_awaited_once_with(
            {}, 1, 'camera', observed_at='2026-12-22T12:00:00Z'
        )
        receipt = self.rows(receipts=True)[0]
        self.assertEqual(receipt['channel'], 'identity')
        self.assertTrue(receipt['identityVerified'])
        self.assertEqual(receipt['identityChecks'], 1)

    async def test_future_relative_ts_rejected_and_does_not_poison_watermarks(self):
        self.session = {'startTime': '2026-12-22T12:00:00Z', 'serverTimeUtc': '2026-12-22T12:00:20Z'}
        with self.assertRaises(HTTPException) as caught:
            await self.frame_at(86400)
        self.assertEqual(caught.exception.status_code, 400)
        phone = {'type': 'cell phone', 'confidence': .9}
        for tick in (0, 1, 2):
            await self.frame_at(tick, [phone])
        self.assertEqual(len(self.rows()), 1)
        file = types.SimpleNamespace(read=AsyncMock(return_value=b'\x01\x00' * 16000))
        analyzer = types.SimpleNamespace(analyze=lambda pcm, rate: {'speech_detected': False, 'speech_seconds': 0, 'violation': False})
        with self.assertRaises(HTTPException) as caught_audio:
            await self.audio.analyze_audio(
                None, session_token='test', user_info={},
                session_id=1, relative_ts=86400, sample_rate=16000, file=file, analyzer=analyzer
            )
        self.assertEqual(caught_audio.exception.status_code, 400)

    async def test_audio_validation_runs_outside_audio_gate(self):
        self.session = {'startTime': '2026-12-22T12:00:00Z', 'serverTimeUtc': '2026-12-22T12:00:20Z'}
        file = types.SimpleNamespace(read=AsyncMock(return_value=b'\x01\x00' * 16000))
        analyzer = types.SimpleNamespace(analyze=lambda pcm, rate: {'speech_detected': False, 'speech_seconds': 0, 'violation': False})
        with patch.object(self.audio, 'audio_gate') as gate:
            with self.assertRaises(HTTPException) as caught:
                await self.audio.analyze_audio(
                    None, session_token='test', user_info={'id': 'student-a'},
                    session_id=1, relative_ts=86400, sample_rate=16000, file=file, analyzer=analyzer
                )
            self.assertEqual(caught.exception.status_code, 400)
            gate.assert_not_called()
            with self.assertRaises(HTTPException) as caught_rate:
                await self.audio.analyze_audio(
                    None, session_token='test', user_info={'id': 'student-a'},
                    session_id=1, relative_ts=0, sample_rate=12345, file=file, analyzer=analyzer
                )
            self.assertEqual(caught_rate.exception.status_code, 400)
            gate.assert_not_called()

    async def test_per_student_concurrency_blocks_duplicate_in_flight(self):
        started = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        def model(*args):
            loop.call_soon_threadsafe(started.set)
            release.wait(timeout=3)
            return {"status": "processed"}

        content = cv2.imencode('.jpg', np.full((120, 120, 3), 128, np.uint8))[1].tobytes()
        def make_file():
            return types.SimpleNamespace(size=len(content), close=AsyncMock(), read=AsyncMock(return_value=content))

        pose = {'has_face': True, 'quality_reason': None, 'yaw': 0, 'mouth': 0, 'eyes_closed': 0, 'violations': []}
        async def call_for(student_id):
            return await self.frame.analyze_frame(
                self.request, session_token='test', user_info={'id': student_id},
                session_id=1, relative_ts=0, file=make_file(),
                liveness=types.SimpleNamespace(analyze_continuous=lambda data: pose),
                detector=types.SimpleNamespace(detect=lambda data: {'violations': []}),
                identity=types.SimpleNamespace(compare=lambda *args: {'match': True}),
            )

        with patch.object(pipeline, 'process_frame', side_effect=model):
            first = asyncio.create_task(call_for('student-a'))
            try:
                await asyncio.wait_for(started.wait(), timeout=3)
                with self.assertRaises(HTTPException) as caught:
                    await call_for('student-a')
                self.assertEqual(caught.exception.status_code, 429)
            finally:
                release.set()
            self.assertEqual((await first)['status'], 'processed')

    async def test_frame_and_audio_forward_capture_seconds_and_server_time_to_core(self):
        self.session = {'startTime': '2026-12-27T11:50:00Z', 'serverTimeUtc': '2026-12-27T12:00:00Z'}
        await self.frame_at(599)
        self.assertEqual(
            self.frame.require_active_session.await_args.kwargs,
            {'capture_seconds': 599},
        )
        self.frame.acknowledge_analysis.assert_awaited_once_with(
            {}, 1, 'camera', observed_at='2026-12-27T12:00:00Z'
        )

        audio_file = types.SimpleNamespace(read=AsyncMock(return_value=bytes(32000)))
        analyzer = types.SimpleNamespace(analyze=lambda pcm, rate: {'violation': False, 'speech_seconds': 0})
        await self.audio.analyze_audio(
            None, session_token='test', user_info={'id': 'u1'},
            session_id=7, relative_ts=595, sample_rate=16000,
            file=audio_file, analyzer=analyzer,
        )
        self.assertEqual(
            self.audio.require_active_session.await_args.kwargs,
            {'capture_seconds': 595},
        )
        self.audio.acknowledge_analysis.assert_awaited_once_with(
            {'id': 'u1'}, 7, 'audio', observed_at='2026-12-27T12:00:00Z'
        )

        self.audio.require_active_session.reset_mock()
        with self.assertRaises(HTTPException) as caught:
            await self.audio.analyze_audio(
                None, session_token='test', user_info={'id': 'u1'},
                session_id=7, relative_ts=-1, sample_rate=16000,
                file=audio_file, analyzer=analyzer,
            )
        self.assertEqual(caught.exception.status_code, 400)
        self.audio.require_active_session.assert_not_awaited()
