#!/usr/bin/env python3
"""Report whether the bundled SQLCipher and the pinned OpenSSL are current.

Dependabot covers GitHub Actions and the Python build tools, but not the
vendored SQLCipher amalgamation or the OpenSSL version in conanfile.py. This
script fills that gap. It prints a Markdown report and exits with status 1
when something needs updating, so a scheduled workflow can open an issue.

OpenSSL is checked against the ConanCenter recipe, which keeps only the latest
patch of each OpenSSL series that upstream still supports. A pinned series
missing from that list has reached end of life.

Set GITHUB_TOKEN to avoid the unauthenticated API rate limit.
"""
import base64
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def github_api(path: str) -> dict:
    request = urllib.request.Request(
        f'https://api.github.com/{path}',
        headers={'Accept': 'application/vnd.github+json'},
    )
    if token := os.environ.get('GITHUB_TOKEN'):
        request.add_header('Authorization', f'Bearer {token}')
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def parse_version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r'\d+', text))


def check_sqlcipher() -> tuple[bool, str]:
    info = dict(
        line.split('=', 1)
        for line in (ROOT / 'vendor' / 'SQLCIPHER_VERSION').read_text().splitlines()
        if '=' in line
    )
    current = info['tag']
    latest = github_api('repos/sqlcipher/sqlcipher/releases/latest')['tag_name']
    if parse_version(latest) > parse_version(current):
        return False, (
            f'- [ ] **SQLCipher**: bundled `{current}`, latest release is `{latest}`. '
            f'Run `vendor/update {latest} <commit-sha>`.'
        )
    return True, f'- SQLCipher `{current}` is the latest release.'


def check_openssl() -> tuple[bool, str]:
    conanfile = (ROOT / 'conanfile.py').read_text()
    match = re.search(r"openssl/([0-9][0-9a-z.]*)", conanfile)
    if match is None:
        return False, '- [ ] **OpenSSL**: no `openssl/<version>` requirement found in conanfile.py.'
    current = match.group(1)

    content = github_api(
        'repos/conan-io/conan-center-index/contents/recipes/openssl/config.yml',
    )['content']
    config = base64.b64decode(content).decode()
    available = re.findall(r'^\s+"([0-9][^"]*)":', config, flags=re.MULTILINE)

    series = parse_version(current)[:2]
    same_series = [v for v in available if parse_version(v)[:2] == series]
    if not same_series:
        newest = max(available, key=parse_version)
        return False, (
            f'- [ ] **OpenSSL**: pinned `{current}`, but the {series[0]}.{series[1]} series '
            f'is no longer maintained on ConanCenter (end of life). Move to a supported '
            f'series, preferably the current LTS. Newest available: `{newest}`.'
        )

    latest_patch = max(same_series, key=parse_version)
    if parse_version(latest_patch) > parse_version(current):
        return False, (
            f'- [ ] **OpenSSL**: pinned `{current}`, latest patch is `{latest_patch}`. '
            f'Update conanfile.py and run `scripts/update_conan_lock.sh`.'
        )
    return True, f'- OpenSSL `{current}` is the latest patch of a supported series.'


def main() -> int:
    results = [check_sqlcipher(), check_openssl()]
    report = '\n'.join(line for _, line in results)
    print(report)

    if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(summary, 'a', encoding='utf-8') as handle:
            handle.write(f'## Dependency freshness\n\n{report}\n')

    return 0 if all(ok for ok, _ in results) else 1


if __name__ == '__main__':
    sys.exit(main())
