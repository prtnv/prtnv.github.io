import io
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import update_profile as up

STARS = {"/repos/a/small": 1, "/repos/b/big": 900, "/repos/c/new_lib": 50}


def fake_repo(path):
    return {"stargazers_count": STARS[path]}


def search_page(numbers, total, incomplete=False):
    items = [{"repository_url": "https://api.github.com/repos/a/small", "number": n} for n in numbers]
    return {"incomplete_results": incomplete, "total_count": total, "items": items}


class ProjectsTest(unittest.TestCase):
    pulls = {("a/small", 1), ("b/big", 2), ("b/big", 3), ("c/new_lib", 4)}

    def test_sorted_by_stars_and_unknown_project_uses_repo_name(self):
        projects = up.build_projects(self.pulls, {"names": {"b/big": "Big"}}, fake_repo)
        self.assertEqual(["Big", "new_lib", "small"], [p["name"] for p in projects])

    def test_link_points_to_list_of_merged_pulls(self):
        big, _, small = up.build_projects(self.pulls, {}, fake_repo)
        query = "pulls?q=is%3Apr+is%3Amerged+author%3Aprtnv"
        self.assertEqual(f"https://github.com/a/small/{query}", small["url"])
        self.assertEqual(f"https://github.com/b/big/{query}", big["url"])

    def test_applied_project_is_listed_with_closed_pulls(self):
        projects = up.build_projects({("a/small", 1)}, {"applied": ["b/big"]}, fake_repo)
        self.assertEqual(["big", "small"], [p["name"] for p in projects])
        self.assertIn("is%3Aclosed", projects[0]["url"])
        self.assertIn("is%3Amerged", projects[1]["url"])


class FetchTest(unittest.TestCase):
    def test_reads_all_pages(self):
        get = mock.Mock(side_effect=[search_page([1, 2], 3), search_page([3], 3)])
        self.assertEqual(3, len(up.fetch_merged(get)))

    def test_rejects_incomplete_empty_and_short_results(self):
        for pages in ([search_page([1], 1, True)], [search_page([], 0)],
                      [search_page([1], 2), search_page([], 2)]):
            with self.subTest(pages=pages), self.assertRaises(RuntimeError):
                up.fetch_merged(mock.Mock(side_effect=pages))


class ApiGetTest(unittest.TestCase):
    def call(self, effects):
        with mock.patch.object(up.urllib.request, "urlopen", side_effect=effects) as urlopen, \
             mock.patch.object(up.time, "sleep"):
            try:
                return up.api_get("/x"), urlopen.call_count
            except OSError as error:
                return error, urlopen.call_count

    def test_retries_network_errors(self):
        self.assertEqual(({"ok": 1}, 2), self.call([TimeoutError(), io.BytesIO(b'{"ok": 1}')]))
        self.assertEqual(up.ATTEMPTS, self.call([TimeoutError()] * 5)[1])

    def test_does_not_retry_client_errors(self):
        error = urllib.error.HTTPError("u", 403, "limit", {}, io.BytesIO())
        self.assertEqual((error, 1), self.call([error] * 5))
        error.close()


class RenderTest(unittest.TestCase):
    project = {"name": "<b>_x", "url": "https://e.com/?a=1&b=2", "stars": 1}

    def test_escapes(self):
        out = up.render_html([self.project])
        self.assertIn("&lt;b&gt;_x", out)
        self.assertIn("a=1&amp;b=2", out)

    def test_replace_block(self):
        text = f"top\n{up.START}\nold\n{up.END}\nbottom"
        self.assertEqual(f"top\n{up.START}\nnew\n{up.END}\nbottom", up.replace_block(text, "new"))
        with self.assertRaises(RuntimeError):
            up.replace_block("no markers", "new")


class MainTest(unittest.TestCase):
    def test_files_untouched_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad = Path(tmp, "good.html"), Path(tmp, "bad.html")
            good.write_text(f"{up.START}old{up.END}", encoding="utf-8")
            bad.write_text("no markers", encoding="utf-8")
            with mock.patch.object(up, "fetch_merged", side_effect=OSError("down")):
                with self.assertRaises(OSError):
                    up.main([str(good)])
            with mock.patch.object(up, "fetch_merged", return_value={("a/small", 1)}), \
                 mock.patch.object(up, "build_projects", return_value=[RenderTest.project]):
                with self.assertRaises(RuntimeError):
                    up.main([str(good), str(bad)])
            self.assertEqual(f"{up.START}old{up.END}", good.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
