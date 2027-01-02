#!/usr/bin/env python3
"""Refresh open-source contributions in HTML files.

Usage: update_profile.py FILE [FILE ...]
"""
import html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

USER = "prtnv"
API = "https://api.github.com"
ATTEMPTS = 3
START = "<!-- contributions:start -->"
END = "<!-- contributions:end -->"
CONFIG = Path(__file__).with_name("contributions.json")
QUERY = f"is:pr is:public is:merged author:{USER} -user:{USER}"


def api_get(path):
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "profile-updater",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(API + path, headers=headers)
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.load(response)
        except OSError as error:
            # URLError and timeouts are OSError; retrying a 4xx would not help
            client_error = isinstance(error, urllib.error.HTTPError) and error.code < 500
            if client_error or attempt == ATTEMPTS - 1:
                raise
            time.sleep(2 ** attempt)


def fetch_merged(get=api_get):
    """Return merged pull requests as a set of (repo, number)."""
    found, page = set(), 1
    while True:
        params = urllib.parse.urlencode({"q": QUERY, "per_page": 100, "page": page})
        data = get(f"/search/issues?{params}")
        if data["incomplete_results"]:
            raise RuntimeError("GitHub returned incomplete search results")
        for item in data["items"]:
            repo = item["repository_url"].split("/repos/", 1)[1]
            found.add((repo, item["number"]))
        if not data["items"] or len(found) >= data["total_count"]:
            break
        page += 1
    if not found or len(found) < data["total_count"]:
        raise RuntimeError(f"Expected {data['total_count']} pull requests, got {len(found)}")
    return found


def build_projects(pulls, config, get=api_get):
    """Return the repositories of the pull requests, most starred first."""
    names = config.get("names", {})
    # Accepted without GitHub's merge button, so these pull requests are closed, not merged
    applied = set(config.get("applied", []))
    projects = []
    for repo in {repo for repo, _ in pulls} | applied:
        state = "closed" if repo in applied else "merged"
        query = urllib.parse.quote_plus(f"is:pr is:{state} author:{USER}")
        projects.append({
            "name": names.get(repo, repo.split("/")[1]),
            "url": f"https://github.com/{repo}/pulls?q={query}",
            "stars": get(f"/repos/{repo}")["stargazers_count"],
        })
    return sorted(projects, key=lambda p: (-p["stars"], p["name"].lower()))


def all_url():
    return f"https://github.com/search?q={urllib.parse.quote_plus(QUERY)}&type=pullrequests"


def render_html(projects):
    lines = ['<ul class="projects" role="list">']
    for p in projects:
        lines.append(f'  <li><a href="{html.escape(p["url"])}">{html.escape(p["name"])}</a></li>')
    lines += ["</ul>", f'<p><a href="{html.escape(all_url())}">All merged PRs on GitHub</a></p>']
    return "\n".join(lines)


def replace_block(text, block):
    if text.count(START) != 1 or text.count(END) != 1 or text.index(START) > text.index(END):
        raise RuntimeError("Expected exactly one pair of contributions markers")
    before, rest = text.split(START)
    after = rest.split(END)[1]
    return f"{before}{START}\n{block}\n{END}{after}"


def main(files):
    if not files:
        sys.exit(__doc__)
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    projects = build_projects(fetch_merged(), config)
    updates = []
    for path in map(Path, files):
        old = path.read_text(encoding="utf-8")
        new = replace_block(old, render_html(projects))
        updates.append((path, old, new))
    for path, old, new in updates:
        if new != old:
            path.write_text(new, encoding="utf-8")
        print(f"{path}: {'updated' if new != old else 'unchanged'}")


if __name__ == "__main__":
    main(sys.argv[1:])
