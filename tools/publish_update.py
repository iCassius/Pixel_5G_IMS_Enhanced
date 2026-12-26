"""Validate and publish framework update metadata from a published GitHub Release."""
import argparse
import base64
import hashlib
import json
import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPECIAL_TAG = 'v2.6.7'
SPECIAL_VERSION_CODE = 43
SPECIAL_ASSET = 'Pixel_5G_IMS_Enhanced-v2.6.7-mustang-vendor.zip'
SPECIAL_ARCHIVE = ROOT / 'dist/candidates/vendor-only-mustang/v2.6.7/Pixel_5G_IMS_Enhanced-v2.6.7.zip'
SPECIAL_SHA256 = '3a988fcf85453619827afd7add3d3cda03754b54970cc26e41ca03dff5b7091e'


def _valid_repo(repo):
    return isinstance(repo, str) and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo) is not None


def _release_url(repo, tag, asset):
    return 'https://github.com/' + repo + '/releases/download/' + tag + '/' + asset


def _notes_url(repo):
    return 'https://raw.githubusercontent.com/' + repo + '/updates/release-notes.md'


def validate(update, repo, tag, asset_names):
    """Keep the existing public validation interface used by tests/run.py."""
    if not _valid_repo(repo):
        raise ValueError('Invalid repository')
    if not isinstance(tag, str) or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?', tag):
        raise ValueError('Invalid release tag')
    if not isinstance(update, dict) or update.get('version') != tag or type(update.get('versionCode')) is not int or update['versionCode'] <= 0:
        raise ValueError('Invalid release version')

    if tag == SPECIAL_TAG:
        if update['versionCode'] != SPECIAL_VERSION_CODE:
            raise ValueError('v2.6.7 must use versionCode 43')
        expected = SPECIAL_ASSET
    else:
        expected = 'Pixel_5G_IMS_Enhanced-' + tag + '.zip'
    if update.get('zipUrl') != _release_url(repo, tag, expected) or expected not in asset_names:
        raise ValueError('Public ZIP asset missing or incorrect')
    if update.get('changelog') != _notes_url(repo):
        raise ValueError('Invalid update notes URL')


def api(path, method='GET', data=None, missing=False):
    cmd = ['gh', 'api', path]
    if method != 'GET':
        cmd += ['--method', method]
    if data is not None:
        cmd += ['--input', '-']
    result = subprocess.run(
        cmd,
        input=json.dumps(data, ensure_ascii=False) if data is not None else None,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
    )
    if result.returncode:
        if missing and '404' in result.stderr:
            return None
        raise RuntimeError('GitHub API request failed: ' + path)
    if not result.stdout.strip():
        return None
    return json.loads(result.stdout)


def _module_props():
    props = {}
    for line in (ROOT / 'module/module.prop').read_text(encoding='utf-8').splitlines():
        if '=' in line:
            key, value = line.split('=', 1)
            props[key] = value
    return props


def _load_update_and_archive(repo, tag, props):
    if tag != props.get('version'):
        raise ValueError('Tag/module version mismatch')
    if tag == SPECIAL_TAG:
        if props.get('versionCode') != str(SPECIAL_VERSION_CODE):
            raise ValueError('v2.6.7 module versionCode mismatch')
        archive = SPECIAL_ARCHIVE
        update = {
            'version': tag,
            'versionCode': SPECIAL_VERSION_CODE,
            'zipUrl': _release_url(repo, tag, SPECIAL_ASSET),
            'changelog': _notes_url(repo),
        }
        return update, archive, SPECIAL_ASSET, True

    update_path = ROOT / 'dist/release' / tag / 'update-framework.json'
    update = json.loads(update_path.read_text(encoding='utf-8'))
    asset = pathlib.PurePosixPath(update.get('zipUrl', '')).name
    if not asset or '/' in asset or '\\' in asset:
        raise ValueError('Invalid update ZIP URL')
    return update, ROOT / 'dist/release' / tag / asset, asset, False


def _sidecar_digest(archive):
    sidecar = archive.with_name(archive.name + '.sha256')
    if not sidecar.is_file() or sidecar.is_symlink():
        raise ValueError('Local package SHA-256 sidecar is missing or unsafe')
    value = sidecar.read_text(encoding='ascii').strip()
    match = re.fullmatch(r'([0-9a-f]{64})[ \t]+\*?' + re.escape(archive.name), value)
    if not match:
        raise ValueError('Invalid local package SHA-256 sidecar')
    return match.group(1)


def _verify_local_package(archive, update, special):
    if archive.is_symlink() or not archive.is_file():
        raise ValueError('Local package is missing or unsafe')
    local_digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    sidecar_digest = _sidecar_digest(archive)
    if local_digest != sidecar_digest:
        raise ValueError('Local package does not match its SHA-256 sidecar')
    if special and local_digest != SPECIAL_SHA256:
        raise ValueError('v2.6.7 package does not match the pinned validated SHA-256')

    try:
        from verify_package import verify as verify_package
    except ModuleNotFoundError:
        from tools.verify_package import verify as verify_package
    try:
        verified = verify_package(archive, official=not special)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError('Local package verification failed') from error
    if verified.get('version') != update['version'] or verified.get('versionCode') != update['versionCode']:
        raise ValueError('Local package version does not match update metadata')
    if special and verified.get('payload') != 'vendor-only-mustang':
        raise ValueError('v2.6.7 package is not the validated mustang vendor candidate')
    return local_digest


def _asset_by_name(release, asset_name):
    assets = release.get('assets')
    if not isinstance(assets, list):
        raise ValueError('Release asset list is missing')
    matches = [asset for asset in assets if isinstance(asset, dict) and asset.get('name') == asset_name]
    if len(matches) != 1:
        raise ValueError('Release ZIP asset is missing or duplicated')
    return matches[0]


def _remote_digest(asset):
    digest = asset.get('digest')
    if not isinstance(digest, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
        raise ValueError('GitHub Release asset SHA-256 digest is missing or invalid')
    return digest.removeprefix('sha256:')


def _require_matching_digest(asset, local_digest):
    remote_digest = _remote_digest(asset)
    if remote_digest != local_digest:
        raise ValueError('Remote Release asset does not match the locally verified package SHA-256')
    return remote_digest


def _decode_content(content):
    if not isinstance(content, str):
        raise ValueError('GitHub contents response is missing content')
    try:
        compact = ''.join(content.split())
        return base64.b64decode(compact, validate=True).decode('utf-8')
    except (ValueError, UnicodeDecodeError) as error:
        raise ValueError('GitHub contents response is not valid UTF-8') from error


def _check_no_downgrade(existing, update):
    if existing is None:
        return
    try:
        prior = json.loads(_decode_content(existing.get('content')))
    except (AttributeError, json.JSONDecodeError) as error:
        raise ValueError('Existing update feed is invalid') from error
    prior_code = prior.get('versionCode') if isinstance(prior, dict) else None
    if type(prior_code) is not int or prior_code <= 0:
        raise ValueError('Existing update feed has an invalid versionCode')
    if prior_code > update['versionCode']:
        raise ValueError('Refusing feed downgrade')
    if prior_code == update['versionCode'] and prior != update:
        raise ValueError('VersionCode already used by a different release')
    return prior


def _contents_put_data(message, content, existing=None):
    data = {
        'message': message,
        'branch': 'updates',
        'content': base64.b64encode(content.encode('utf-8')).decode('ascii'),
        'author': {'name': 'iCassius', 'email': '6694980+iCassius@users.noreply.github.com'},
    }
    if existing is not None:
        if not isinstance(existing.get('sha'), str):
            raise ValueError('Existing GitHub contents response has no SHA')
        data['sha'] = existing['sha']
    return data


def run(repo, tag, dry_run=False):
    if not _valid_repo(repo):
        raise ValueError('Invalid repository')
    props = _module_props()
    update, archive, asset_name, special = _load_update_and_archive(repo, tag, props)

    release_path = 'repos/' + repo + '/releases/tags/' + tag
    release = api(release_path)
    if (not isinstance(release, dict) or release.get('draft') is not False or
            release.get('prerelease') is not False or release.get('tag_name') != tag):
        raise ValueError('Release must be published first')
    asset = _asset_by_name(release, asset_name)
    if asset.get('state') != 'uploaded':
        raise ValueError('Release ZIP asset is not uploaded')
    validate(update, repo, tag, {item.get('name') for item in release.get('assets', []) if isinstance(item, dict)})
    if props.get('version') != update['version'] or props.get('versionCode') != str(update['versionCode']):
        raise ValueError('Update version/versionCode does not match module.prop')
    local_digest = _verify_local_package(archive, update, special)
    _require_matching_digest(asset, local_digest)
    release_body = release.get('body')
    if not isinstance(release_body, str) or not release_body.strip():
        raise ValueError('Published Release body is empty')

    prefix = 'repos/' + repo
    branch = api(prefix + '/git/ref/heads/updates', missing=True)
    if branch is None:
        notes = None
        existing = None
    else:
        notes = api(prefix + '/contents/release-notes.md?ref=updates', missing=True)
        existing = api(prefix + '/contents/update-framework.json?ref=updates', missing=True)
    prior = _check_no_downgrade(existing, update)
    notes_content = _decode_content(notes.get('content')) if notes is not None else None
    notes_changed = notes_content != release_body
    feed_changed = prior != update

    if dry_run:
        actions = []
        if branch is None:
            actions.append('create the updates branch')
        if notes_changed:
            actions.append('copy the published Release body to release-notes.md')
        if feed_changed:
            actions.append('update update-framework.json')
        planned = ', '.join(actions) if actions else 'no content changes'
        print('Validated ' + tag + ' / ' + asset_name + ' / sha256:' + local_digest + '; dry-run: ' + planned)
        return

    if branch is None:
        repository = api(prefix)
        default_branch = repository.get('default_branch') if isinstance(repository, dict) else None
        if not isinstance(default_branch, str) or not default_branch:
            raise ValueError('Repository default branch is unavailable')
        source = api(prefix + '/git/ref/heads/' + default_branch)
        api(prefix + '/git/refs', 'POST', {'ref': 'refs/heads/updates', 'sha': source['object']['sha']})
    if notes_changed:
        notes_data = _contents_put_data('Update release notes for ' + tag, release_body, notes)
        api(prefix + '/contents/release-notes.md', 'PUT', notes_data)
    if feed_changed:
        feed_text = json.dumps(update, ensure_ascii=False, indent=2) + '\n'
        feed_data = _contents_put_data('Update framework feed to ' + tag, feed_text, existing)
        api(prefix + '/contents/update-framework.json', 'PUT', feed_data)
    if not notes_changed and not feed_changed:
        print('Update feed and Release notes already match ' + tag)
        return
    print('Published framework update feed for ' + tag)


def main():
    parser = argparse.ArgumentParser(description='Validate a published release and synchronize its update feed.')
    parser.add_argument('--repo', required=True)
    parser.add_argument('--tag', required=True)
    parser.add_argument('--dry-run', '--check', dest='dry_run', action='store_true', help='validate remote release metadata and package digest without writing to GitHub')
    args = parser.parse_args()
    run(args.repo, args.tag, dry_run=args.dry_run)


if __name__ == '__main__':
    main()
