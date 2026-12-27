import unittest
from unittest.mock import AsyncMock, Mock, patch
import httpx
from fastapi import HTTPException
from api.auth import acknowledge_analysis, clear_auth_caches, require_active_session, require_login_session


class SessionAuthority(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        clear_auth_caches()

    def tearDown(self):
        clear_auth_caches()

    async def test_core_checks_capability_and_revocation(self):
        client=AsyncMock()
        with patch('api.auth.core_client', new=AsyncMock(return_value=client)):
            client.get.return_value=Mock(status_code=200,json=lambda:{'id':12})
            self.assertEqual(await require_active_session({'id':'student'},12,'capability'),{'id':12})
            self.assertEqual(client.get.call_args.kwargs['headers']['X-Session-Token'],'capability')
            self.assertEqual(client.get.call_args.kwargs['params'],{'studentId':'student'})
            self.assertEqual(await require_active_session({'id':'student'},12,'capability',capture_seconds=599),{'id':12})
            self.assertEqual(client.get.call_args.kwargs['params'],{'studentId':'student','captureSeconds':599})
            for status,expected in [(403,403),(404,403),(500,503)]:
                client.get.return_value=Mock(status_code=status)
                with self.assertRaises(HTTPException) as error: await require_active_session({'id':'student'},12,'capability')
                self.assertEqual(error.exception.status_code,expected)
            client.get.side_effect=httpx.ConnectError('offline')
            with self.assertRaises(HTTPException) as error: await require_active_session({'id':'student'},12,'capability')
            self.assertEqual(error.exception.status_code,503)

    def test_login_session_cache_uses_short_ttl_and_evicts_on_401(self):
        sync_client = Mock()
        sync_client.get.return_value = Mock(status_code=204)
        with patch('api.auth._core_sync_client', sync_client), \
             patch('api.auth.time.monotonic', side_effect=[100.0, 100.0, 105.0, 111.0, 111.0, 111.0, 125.0]):
            require_login_session('u1', 's1')
            require_login_session('u1', 's1')
            self.assertEqual(sync_client.get.call_count, 1)
            sync_client.get.return_value = Mock(status_code=401)
            with self.assertRaises(HTTPException) as error:
                require_login_session('u1', 's1')
            self.assertEqual(error.exception.status_code, 401)
            self.assertEqual(sync_client.get.call_count, 2)
            # Evicted entry must re-check Core immediately instead of using stale cache.
            sync_client.get.return_value = Mock(status_code=204)
            require_login_session('u1', 's1')
            self.assertEqual(sync_client.get.call_count, 3)

    def test_strict_login_check_bypasses_cache_for_immediate_revocation(self):
        sync_client = Mock()
        sync_client.get.return_value = Mock(status_code=204)
        with patch('api.auth._core_sync_client', sync_client), \
             patch('api.auth.time.monotonic', side_effect=[100.0, 100.0, 102.0, 102.0]):
            require_login_session('u1', 's1', allow_cache=True)
            sync_client.get.return_value = Mock(status_code=401)
            with self.assertRaises(HTTPException) as error:
                require_login_session('u1', 's1', allow_cache=False)
            self.assertEqual(error.exception.status_code, 401)
            self.assertEqual(sync_client.get.call_count, 2)

    async def test_analysis_receipt_throttles_success_but_not_failures(self):
        client = AsyncMock()
        client.post.return_value = Mock(status_code=503)
        with patch('api.auth.core_client', new=AsyncMock(return_value=client)):
            with self.assertRaises(HTTPException) as error:
                await acknowledge_analysis({'id': 'u1'}, 7, 'camera')
            self.assertEqual(error.exception.status_code, 503)
            client.post.return_value = Mock(status_code=204)
            with patch('api.auth.time.monotonic', side_effect=[10.0, 10.0, 15.0, 21.0, 21.0]):
                await acknowledge_analysis({'id': 'u1'}, 7, 'camera')
                await acknowledge_analysis({'id': 'u1'}, 7, 'camera')
                self.assertEqual(client.post.await_count, 2)  # 1 failed + 1 succeeded, 15.0 throttled
                await acknowledge_analysis({'id': 'u1'}, 7, 'camera')
                self.assertEqual(client.post.await_count, 3)

    async def test_analysis_receipt_bypasses_throttle_for_identity_verification(self):
        client = AsyncMock()
        client.post.return_value = Mock(status_code=204)
        with patch('api.auth.core_client', new=AsyncMock(return_value=client)), \
             patch('api.auth.time.monotonic', side_effect=[10.0, 10.0, 12.0, 13.0, 14.0]):
            await acknowledge_analysis({'id': 'u1'}, 9, 'camera')
            await acknowledge_analysis({'id': 'u1'}, 9, 'camera', identity_verified=True, identity_checks=1)
            self.assertEqual(client.post.await_count, 2)
            self.assertEqual(
                client.post.call_args.kwargs['json'],
                {'studentId': 'u1', 'channel': 'camera', 'identityVerified': True, 'identityChecks': 1},
            )
            # Subsequent plain camera ping inside throttle window stays throttled.
            await acknowledge_analysis({'id': 'u1'}, 9, 'camera', identity_checks=1)
            self.assertEqual(client.post.await_count, 2)

    async def test_analysis_receipt_includes_observed_at_for_camera_and_audio(self):
        client = AsyncMock()
        client.post.return_value = Mock(status_code=204)
        with patch('api.auth.core_client', new=AsyncMock(return_value=client)):
            await acknowledge_analysis({'id': 'u1'}, 11, 'camera', observed_at='2026-12-27T12:00:00Z')
            self.assertEqual(
                client.post.call_args.kwargs['json'],
                {'studentId': 'u1', 'channel': 'camera', 'observedAt': '2026-12-27T12:00:00Z'},
            )
            await acknowledge_analysis({'id': 'u1'}, 11, 'audio', observed_at='2026-12-27T12:00:05Z')
            self.assertEqual(
                client.post.call_args.kwargs['json'],
                {'studentId': 'u1', 'channel': 'audio', 'observedAt': '2026-12-27T12:00:05Z'},
            )
