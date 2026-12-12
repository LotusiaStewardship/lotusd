#!/usr/bin/env python3
# Copyright (c) 2026 The Lotusia Stewardship
# Distributed under the MIT software license, see the accompanying
# file COPYING or http://www.opensource.org/licenses/mit-license.php.
"""Generate the GitHub release body for a tag.

The changelog base is the most recent published release that is an ancestor
of the tag being built, not the most recent tag. Tags that were cut but never
published are listed in the body so a dead tag is never mistaken for a
release.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request

VERSION_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


def git(*args):
    """Run git in the current checkout and return its stripped stdout."""
    result = subprocess.run(
        ["git", *args],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return result.stdout.strip()


def parse_version(tag):
    """Return a numeric version tuple for a release tag, or None."""
    match = VERSION_RE.match(tag)
    if match is None:
        return None
    return tuple(int(part) for part in match.groups())


def tag_exists(tag):
    result = subprocess.run(
        ["git", "rev-parse", "-q", "--verify", "refs/tags/{}".format(tag)],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return result.returncode == 0


def fetch_releases(repository, token):
    url = "https://api.github.com/repos/{}/releases?per_page=100".format(
        repository)
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = "Bearer {}".format(token)
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request) as response:
        return json.load(response)


def never_published_note(dead_tags):
    """Return the 'Never published' section, or an empty string."""
    if not dead_tags:
        return ""
    if len(dead_tags) == 1:
        names = "`{}`".format(dead_tags[0])
        verb = "was"
        pronoun = "it"
    else:
        names = "{} and `{}`".format(
            ", ".join("`{}`".format(tag) for tag in dead_tags[:-1]),
            dead_tags[-1])
        verb = "were"
        pronoun = "them"
    return (
        "### Never published\n"
        "{} {} cut but never published; do not use {}.\n\n".format(
            names, verb, pronoun))


def main():
    parser = argparse.ArgumentParser(
        description="Generate the GitHub release body for a tag.")
    parser.add_argument(
        "--version", required=True, help="release version, for example 12.2.3")
    parser.add_argument(
        "--repository", default=os.environ.get("GITHUB_REPOSITORY", ""),
        help="owner/repository for the releases API and README link")
    parser.add_argument(
        "--repo-owner-lc",
        default=os.environ.get("GITHUB_REPOSITORY_OWNER", "").lower(),
        help="lowercase repository owner for the Docker image names")
    parser.add_argument(
        "--releases-json",
        help="read the GitHub releases JSON from this file instead of the API")
    parser.add_argument(
        "--output", default="release_notes.md",
        help="write the generated release body to this path")
    args = parser.parse_args()

    if not args.repository:
        raise SystemExit("--repository or GITHUB_REPOSITORY is required")
    repo_owner_lc = args.repo_owner_lc or args.repository.split("/")[0].lower()
    current_tag = "v{}".format(args.version)

    if args.releases_json:
        with open(args.releases_json, encoding="utf8") as releases_file:
            releases = json.load(releases_file)
    else:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        releases = fetch_releases(args.repository, token)
    if not isinstance(releases, list):
        raise SystemExit("unexpected releases JSON: {}".format(releases))

    published_tags = {
        release["tag_name"]
        for release in releases
        if not release.get("draft") and not release.get("prerelease")
    }

    # A tag push checks out the tag; a dispatch builds a commit that is not
    # tagged yet. Anchor the range to what is actually being released.
    base_ref = current_tag if tag_exists(current_tag) else "HEAD"

    tags_desc = git(
        "tag", "--merged", base_ref, "--list", "v*",
        "--sort=-v:refname").splitlines()
    previous_tag = next(
        (tag for tag in tags_desc
         if tag != current_tag and tag in published_tags),
        None)

    if previous_tag is None:
        range_spec = base_ref
        since = "the first commit"
    else:
        range_spec = "{}..{}".format(previous_tag, base_ref)
        since = previous_tag
    changelog = git("log", "--pretty=format:- %s", range_spec)

    current_version = parse_version(current_tag)
    previous_version = parse_version(previous_tag) if previous_tag else None
    tags_asc = git(
        "tag", "--merged", base_ref, "--list", "v*",
        "--sort=v:refname").splitlines()
    dead_tags = []
    for tag in tags_asc:
        version = parse_version(tag)
        if version is None or tag == current_tag or tag in published_tags:
            continue
        if previous_version is not None and version <= previous_version:
            continue
        if current_version is not None and version >= current_version:
            continue
        dead_tags.append(tag)

    print("Published release base: {}".format(previous_tag or "none"))
    if dead_tags:
        print("Never published: {}".format(", ".join(dead_tags)))
    print("Changelog range: {} ({} commits)".format(
        range_spec, git("rev-list", "--count", range_spec)))

    body = """## Lotus v{version}

This release brings the latest improvements to the Lotus daemon, command-line tools,
and desktop GUI wallet.

{never_published}### What's Changed
_Commits from {since} to {current_tag}._

{changelog}

### Docker Images
- `ghcr.io/{repo_owner_lc}/lotus-x86_64-linux-gnu:{version}` — Linux x86_64 daemon and CLI tools
- `ghcr.io/{repo_owner_lc}/lotus-arm-linux-gnueabihf:{version}` — Linux ARM daemon and CLI tools
- `ghcr.io/{repo_owner_lc}/lotus-aarch64-linux-gnu:{version}` — Linux AArch64 daemon and CLI tools
- `ghcr.io/{repo_owner_lc}/lotus-win64:{version}` — Windows daemon and CLI tools
- `ghcr.io/{repo_owner_lc}/lotus-osx:{version}` — macOS daemon and CLI tools
- `ghcr.io/{repo_owner_lc}/lotus-seeder:{version}` — DNS seeder only (x86_64)

### Binary Packages

**Linux:**
- `lotus-{version}-x86_64-linux-gnu.tar.gz` — x86_64 binaries, GUI included
- `lotus-{version}-x86_64-linux-gnu-debug.tar.gz` — x86_64 debug symbols
- `lotus-{version}-arm-linux-gnueabihf.tar.gz` — ARM binaries, GUI included
- `lotus-{version}-arm-linux-gnueabihf-debug.tar.gz` — ARM debug symbols
- `lotus-{version}-aarch64-linux-gnu.tar.gz` — AArch64 binaries, GUI included
- `lotus-{version}-aarch64-linux-gnu-debug.tar.gz` — AArch64 debug symbols

**Windows:**
- `lotus-{version}-win64-setup-unsigned.exe` — x86_64 Windows NSIS installer (includes lotus-qt)
- `lotus-{version}-x86_64-w64-mingw32.zip` — x86_64 Windows binaries
- `lotus-{version}-x86_64-w64-mingw32-debug.zip` — x86_64 Windows debug symbols

**macOS:**
- `lotus-{version}-osx-unsigned.dmg` — x86_64 macOS disk image (unsigned)
- `lotus-{version}-x86_64-apple-darwin16.tar.gz` — x86_64 macOS binaries

**Source:**
- `lotus-{version}.tar.gz` — source code

### Verifying
Checksums are available in `SHA256SUMS` attached to this release.

### Installing
Pull the Docker image for your platform, or download the tarball, extract it, and run `./lotusd`.
See the [repository README](https://github.com/{repository}) for detailed instructions.
""".format(
        version=args.version,
        never_published=never_published_note(dead_tags),
        since=since,
        current_tag=current_tag,
        changelog=changelog,
        repo_owner_lc=repo_owner_lc,
        repository=args.repository,
    )

    with open(args.output, "w", encoding="utf8") as output_file:
        output_file.write(body)


if __name__ == "__main__":
    main()
