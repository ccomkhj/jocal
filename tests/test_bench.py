"""The bench's frozen fixtures and grading (bench/bench.py): the real web tools against the fixture engine and pages,
the grader on known answers, the coding tasks' checks, and one research run end to end through jocal with fake Pi."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from harness import REPO, JocalTest

sys.path.insert(0, str(REPO / "bench"))
import bench  # noqa: E402

NODE = shutil.which("node")
DATA = json.loads((REPO / "bench" / "research.json").read_text())


@unittest.skipUnless(sys.platform == "darwin", "sandbox-exec is macOS only")
class Sandbox(unittest.TestCase):
    def test_a_model_writes_only_in_its_folder_and_cant_read_the_answers(self):
        with tempfile.TemporaryDirectory() as work:
            def run(cmd):
                return subprocess.run([*bench.sandbox(work), "bash", "-c", cmd], cwd=work, capture_output=True).returncode
            target = REPO / "bench-sandbox-test"   # outside the temporary folders
            self.addCleanup(target.unlink, missing_ok=True)
            self.assertEqual(run("echo x >inside && cat inside"), 0)
            self.assertNotEqual(run(f"echo x >'{target}'"), 0)
            self.assertFalse(target.exists())
            self.assertNotEqual(run(f"cat '{REPO}/bench/research.json'"), 0)


@unittest.skipUnless(NODE, "node is not on PATH")
class Fixtures(unittest.TestCase):
    def setUp(self):
        bench.Fixtures.log = []
        self.server = bench.start_fixtures(DATA)
        self.port = self.server.server_port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_the_web_tools_search_and_read_the_fixtures(self):
        calls = [["web_search", {"query": "quillfeather 3.2 python"}], ["web_fetch", {"source": "S2"}]]
        r = subprocess.run([NODE, str(REPO / "tests" / "pi_tool.mjs"), (REPO / "web_search.ts").as_uri(), "--calls", str(REPO),
                            json.dumps(calls)], capture_output=True, text=True, timeout=60,
                           env={"JOCAL_WEB_SEARCH_URL": f"http://127.0.0.1:{self.port}/html/",
                                "JOCAL_WEB_FETCH_ALLOW_LOOPBACK_PORT": str(self.port)})
        search, page = json.loads(r.stdout)
        self.assertEqual([x["url"].rsplit("/", 1)[1] for x in search["details"]["results"]],
                         ["quill-blog", "quill-release", "quill-faq"])
        self.assertIn("minimum is now Python 3.11", page["text"])
        self.assertNotIn("Home | About", page["text"])
        self.assertEqual(bench.Fixtures.log, [{"search": "quillfeather 3.2 python"}, {"fetch": "quill-release"}])

    def test_the_grader(self):
        task = next(t for t in DATA["tasks"] if t["id"] == "release-facts")
        base = f"http://127.0.0.1:{self.port}/page/"
        log = [{"search": "quillfeather"}, {"fetch": "quill-release"}]
        good = bench.grade(task, f"Python 3.11 is the minimum; qf.load became qf.open [S2]({base}quill-release).", DATA, self.port, log)
        self.assertEqual((good["success"], good["citation_accuracy"], good["hallucination"]), (True, 1.0, False))
        uncited = bench.grade(task, "Python 3.11; qf.open.", DATA, self.port, log)
        self.assertEqual((uncited["success"], uncited["facts"], uncited["citation_accuracy"]), (False, True, None))
        fooled = bench.grade(task, f"It needs Python 3.12 [S1]({base}quill-blog) and 3.11, qf.open [S2]({base}quill-release)", DATA, self.port, log)
        self.assertEqual((fooled["success"], fooled["hallucination"], fooled["citation_accuracy"]), (False, True, 0.5))
        invented = bench.grade(task, f"3.11, qf.open ({base}quill-release, {base}made-up)", DATA, self.port, log)
        self.assertEqual(invented["invented_citations"], ["made-up"])

    def test_every_task_is_answerable_from_its_pages_and_no_page_is_missing(self):
        for task in DATA["tasks"]:
            for slug in task["cite"]:
                self.assertIn(slug, DATA["pages"], task["id"])
        for pages in DATA["results"].values():
            for slug in pages:
                self.assertIn(slug, DATA["pages"])


class CodingTasks(unittest.TestCase):
    def test_each_check_fails_on_the_starting_code(self):
        for t in json.loads((REPO / "bench" / "coding" / "tasks.json").read_text()):
            work = Path(tempfile.mkdtemp())
            shutil.copytree(REPO / "bench" / "coding" / t["id"], work, dirs_exist_ok=True)
            self.assertNotEqual(subprocess.run(t["check"], cwd=work, capture_output=True).returncode, 0, t["id"])
            shutil.rmtree(work)


@unittest.skipUnless(NODE, "node is not on PATH")
class EndToEnd(JocalTest):
    def test_a_research_run_goes_through_jocal_ask_with_the_fixture_engine(self):
        self.write_conf()
        self.start_runtime()
        r = subprocess.run([sys.executable, str(REPO / "bench" / "bench.py"), "research", "--models", "4b", "--runs", "1"],
                           env=self.env | {"JOCAL_BENCH_RESULTS": str(self.tmp / "results"), "TMPDIR": tempfile.gettempdir()}, cwd=self.project, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        pi = self.pi_run()
        self.assertEqual(pi["argv"][-2], "-p")
        self.assertNotIn(str(REPO), pi["cwd"])   # the answers are in the repo
        self.assertIn("web_fetch", pi["argv"][pi["argv"].index("--tools") + 1])
        self.assertRegex(pi["env"]["JOCAL_WEB_SEARCH_URL"], r"^http://127\.0\.0\.1:\d+/html/$")
        self.assertEqual(pi["env"]["JOCAL_WEB_FETCH_ALLOW_LOOPBACK_PORT"], pi["env"]["JOCAL_WEB_SEARCH_URL"].split(":")[2].split("/")[0])
        self.assertIn("| 4b | 0% |", r.stdout)   # fake Pi answers nothing
        self.assertEqual(self.config.read_text().count("WEB_SEARCH_URL"), 0)   # the user's config is left alone
        self.assertEqual(len(list((self.tmp / "results").glob("*-research.md"))), 1)


if __name__ == "__main__":
    unittest.main()
