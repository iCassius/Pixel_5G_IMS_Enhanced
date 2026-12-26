"""Isolated regression tests for release update synchronization; all GitHub calls are mocked."""
import base64
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import publish_update


REPO = 'iCassius/Pixel_5G_IMS_Enhanced'
TAG = 'v2.6.7'
ASSET = publish_update.SPECIAL_ASSET
DIGEST = publish_update.SPECIAL_SHA256
RELEASE_BODY = '## v2.6.7\n\n- 正式 mustang vendor 附件。\n'


def encoded(value):
    return base64.b64encode(value.encode('utf-8')).decode('ascii')


def prior_feed(version='v2.6.6', code=39):
    return {
        'version': version,
        'versionCode': code,
        'zipUrl': f'https://github.com/{REPO}/releases/download/{version}/Pixel_5G_IMS_Enhanced-{version}.zip',
        'changelog': publish_update._notes_url(REPO),
    }


def release(digest=DIGEST, body=RELEASE_BODY, tag=TAG):
    return {
        'tag_name': tag,
        'draft': False,
        'prerelease': False,
        'body': body,
        'assets': [{'name': ASSET, 'digest': 'sha256:' + digest, 'state': 'uploaded'}],
    }


class PublishUpdateTests(unittest.TestCase):
    def test_validate_keeps_legacy_package_metadata(self):
        old_tag = 'v2.6.2'
        old_asset = 'Pixel_5G_IMS_Enhanced-' + old_tag + '.zip'
        value = {
            'version': old_tag,
            'versionCode': 29,
            'zipUrl': publish_update._release_url(REPO, old_tag, old_asset),
            'changelog': publish_update._notes_url(REPO),
        }
        publish_update.validate(value, REPO, old_tag, {old_asset})

    def test_validate_accepts_only_pinned_v267_asset_name_and_code(self):
        value = {
            'version': TAG,
            'versionCode': 43,
            'zipUrl': publish_update._release_url(REPO, TAG, ASSET),
            'changelog': publish_update._notes_url(REPO),
        }
        publish_update.validate(value, REPO, TAG, {ASSET})
        with self.assertRaises(ValueError):
            publish_update.validate(dict(value, versionCode=44), REPO, TAG, {ASSET})
        with self.assertRaises(ValueError):
            publish_update.validate(dict(value, zipUrl=publish_update._release_url(REPO, TAG, 'private-candidate.zip')), REPO, TAG, {'private-candidate.zip'})

    def test_gh_api_json_is_decoded_as_utf8(self):
        result = types.SimpleNamespace(returncode=0, stdout='{"body":"正式发布说明"}', stderr='')
        with mock.patch.object(publish_update.subprocess, 'run', return_value=result) as run_gh:
            response = publish_update.api('repos/' + REPO + '/releases/tags/' + TAG)
        self.assertEqual('正式发布说明', response['body'])
        self.assertEqual('utf-8', run_gh.call_args.kwargs['encoding'])

    def test_local_package_sidecar_and_verifier_use_synthetic_data(self):
        with tempfile.TemporaryDirectory(prefix='publish-update-test-') as temp:
            archive = pathlib.Path(temp) / 'fixture.zip'
            archive.write_bytes(b'synthetic verified package')
            digest = publish_update.hashlib.sha256(archive.read_bytes()).hexdigest()
            archive.with_name(archive.name + '.sha256').write_text(digest + '  ' + archive.name + '\n', encoding='ascii')
            verifier = types.ModuleType('verify_package')
            verifier.verify = mock.Mock(return_value={'version': 'v1.0.0', 'versionCode': 1, 'payload': 'framework-only'})
            with mock.patch.dict(sys.modules, {'verify_package': verifier}):
                actual = publish_update._verify_local_package(
                    archive, {'version': 'v1.0.0', 'versionCode': 1}, special=False)
            self.assertEqual(digest, actual)
            verifier.verify.assert_called_once_with(archive, official=True)

    def test_special_candidate_rejects_a_non_pinned_local_digest(self):
        with tempfile.TemporaryDirectory(prefix='publish-update-special-test-') as temp:
            archive = pathlib.Path(temp) / 'synthetic.zip'
            archive.write_bytes(b'not the pinned v2.6.7 bytes')
            digest = publish_update.hashlib.sha256(archive.read_bytes()).hexdigest()
            archive.with_name(archive.name + '.sha256').write_text(digest + '  ' + archive.name + '\n', encoding='ascii')
            with self.assertRaisesRegex(ValueError, 'pinned validated SHA-256'):
                publish_update._verify_local_package(
                    archive, {'version': TAG, 'versionCode': 43}, special=True)

    def _run_isolated(self, fake_api, *, dry_run=False, props=None):
        update = {
            'version': TAG,
            'versionCode': 43,
            'zipUrl': publish_update._release_url(REPO, TAG, ASSET),
            'changelog': publish_update._notes_url(REPO),
        }
        module_props = props or {'version': TAG, 'versionCode': '43'}
        with (mock.patch.object(publish_update, 'api', side_effect=fake_api),
              mock.patch.object(publish_update, '_module_props', return_value=module_props),
              mock.patch.object(publish_update, '_load_update_and_archive', return_value=(update, pathlib.Path('synthetic.zip'), ASSET, True)),
              mock.patch.object(publish_update, '_verify_local_package', return_value=DIGEST)):
            return publish_update.run(REPO, TAG, dry_run=dry_run)

    def test_remote_digest_must_match_locally_verified_digest(self):
        self.assertEqual(DIGEST, publish_update._remote_digest({'digest': 'sha256:' + DIGEST}))
        with self.assertRaisesRegex(ValueError, 'does not match'):
            publish_update._require_matching_digest({'digest': 'sha256:' + '0' * 64}, DIGEST)
        with self.assertRaises(ValueError):
            publish_update._remote_digest({'digest': None})

    def _mock_api(self, feed=None, notes=None, release_value=None):
        responses = {
            'repos/' + REPO + '/releases/tags/' + TAG: release_value or release(),
            'repos/' + REPO + '/git/ref/heads/updates': {'ref': 'refs/heads/updates'},
            'repos/' + REPO + '/contents/release-notes.md?ref=updates': notes,
            'repos/' + REPO + '/contents/update-framework.json?ref=updates': feed,
        }
        calls = []

        def fake_api(path, method='GET', data=None, missing=False):
            calls.append((path, method, data))
            if method != 'GET' and path in ('repos/' + REPO + '/contents/release-notes.md', 'repos/' + REPO + '/contents/update-framework.json'):
                return {'content': {'sha': 'new-sha'}}
            if path not in responses:
                raise AssertionError('unexpected GitHub API path: ' + path)
            return responses[path]

        return fake_api, calls

    def test_dry_run_uses_get_only_and_reports_planned_changes(self):
        old = prior_feed()
        feed = {'sha': 'old-feed-sha', 'content': encoded(json.dumps(old))}
        notes = {'sha': 'old-notes-sha', 'content': encoded('old notes\n')}
        fake_api, calls = self._mock_api(feed=feed, notes=notes)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self._run_isolated(fake_api, dry_run=True)
        self.assertTrue(calls)
        self.assertTrue(all(method == 'GET' for _, method, _ in calls))
        self.assertIn('dry-run', output.getvalue())
        self.assertIn('Release body', output.getvalue())

    def test_matching_feed_is_idempotent_and_same_code_cannot_change_assets(self):
        current, _, _, _ = publish_update._load_update_and_archive(
            REPO, TAG, {'version': TAG, 'versionCode': '43'})
        notes = {'sha': 'notes-sha', 'content': encoded(RELEASE_BODY)}
        for redirect in (False, True):
            value = dict(current, zipUrl='https://example.invalid/other.zip') if redirect else current
            fake_api, calls = self._mock_api(
                feed={'sha': 'feed-sha', 'content': encoded(json.dumps(value))}, notes=notes)
            with self.subTest(redirect=redirect), contextlib.redirect_stdout(io.StringIO()):
                if redirect:
                    with self.assertRaisesRegex(ValueError, 'already used'):
                        self._run_isolated(fake_api)
                else:
                    self._run_isolated(fake_api)
                self.assertTrue(all(method == 'GET' for _, method, _ in calls))

    def test_normal_sync_copies_release_body_and_preserves_feed_url(self):
        old = prior_feed()
        feed = {'sha': 'old-feed-sha', 'content': encoded(json.dumps(old))}
        notes = {'sha': 'old-notes-sha', 'content': encoded('old notes\n')}
        fake_api, calls = self._mock_api(feed=feed, notes=notes)
        with contextlib.redirect_stdout(io.StringIO()):
            self._run_isolated(fake_api)
        puts = [(path, data) for path, method, data in calls if method == 'PUT']
        self.assertEqual(2, len(puts))
        by_path = dict(puts)
        notes_text = base64.b64decode(by_path['repos/' + REPO + '/contents/release-notes.md']['content']).decode('utf-8')
        feed_text = base64.b64decode(by_path['repos/' + REPO + '/contents/update-framework.json']['content']).decode('utf-8')
        self.assertEqual(RELEASE_BODY, notes_text)
        self.assertEqual(publish_update._notes_url(REPO), json.loads(feed_text)['changelog'])
        self.assertIn(ASSET, json.loads(feed_text)['zipUrl'])

    def test_digest_mismatch_stops_before_any_write(self):
        old = prior_feed()
        feed = {'sha': 'old-feed-sha', 'content': encoded(json.dumps(old))}
        notes = {'sha': 'old-notes-sha', 'content': encoded('old notes\n')}
        fake_api, calls = self._mock_api(feed=feed, notes=notes, release_value=release(digest='0' * 64))
        with self.assertRaisesRegex(ValueError, 'does not match'):
            self._run_isolated(fake_api)
        self.assertTrue(all(method == 'GET' for _, method, _ in calls))

    def test_downgrade_stops_before_any_write(self):
        feed = {'sha': 'newer-feed-sha', 'content': encoded(json.dumps(prior_feed('v2.6.8', 44)))}
        notes = {'sha': 'notes-sha', 'content': encoded('newer notes\n')}
        fake_api, calls = self._mock_api(feed=feed, notes=notes)
        with self.assertRaisesRegex(ValueError, 'downgrade'):
            self._run_isolated(fake_api)
        self.assertTrue(all(method == 'GET' for _, method, _ in calls))

    def test_empty_release_body_stops_before_any_write(self):
        feed = {'sha': 'old-feed-sha', 'content': encoded(json.dumps(prior_feed()))}
        notes = {'sha': 'old-notes-sha', 'content': encoded('old notes\n')}
        fake_api, calls = self._mock_api(feed=feed, notes=notes, release_value=release(body=' \n'))
        with self.assertRaisesRegex(ValueError, 'Release body is empty'):
            self._run_isolated(fake_api)
        self.assertTrue(all(method == 'GET' for _, method, _ in calls))

    def test_prerelease_is_rejected_before_any_write(self):
        feed = {'sha': 'old-feed-sha', 'content': encoded(json.dumps(prior_feed()))}
        notes = {'sha': 'old-notes-sha', 'content': encoded('old notes\n')}
        prerelease = release()
        prerelease['prerelease'] = True
        fake_api, calls = self._mock_api(feed=feed, notes=notes, release_value=prerelease)
        with self.assertRaisesRegex(ValueError, 'published first'):
            self._run_isolated(fake_api)
        self.assertTrue(all(method == 'GET' for _, method, _ in calls))

    def test_non_uploaded_asset_is_rejected_before_any_write(self):
        feed = {'sha': 'old-feed-sha', 'content': encoded(json.dumps(prior_feed()))}
        notes = {'sha': 'old-notes-sha', 'content': encoded('old notes\n')}
        incomplete = release()
        incomplete['assets'][0]['state'] = 'starter'
        fake_api, calls = self._mock_api(feed=feed, notes=notes, release_value=incomplete)
        with self.assertRaisesRegex(ValueError, 'not uploaded'):
            self._run_isolated(fake_api)
        self.assertTrue(all(method == 'GET' for _, method, _ in calls))

    def test_version_code_must_match_module_prop(self):
        feed = {'sha': 'old-feed-sha', 'content': encoded(json.dumps(prior_feed()))}
        notes = {'sha': 'old-notes-sha', 'content': encoded('old notes\n')}
        fake_api, calls = self._mock_api(feed=feed, notes=notes)
        with self.assertRaisesRegex(ValueError, 'does not match module.prop'):
            self._run_isolated(fake_api, props={'version': TAG, 'versionCode': '44'})
        self.assertTrue(all(method == 'GET' for _, method, _ in calls))


if __name__ == '__main__':
    unittest.main()
