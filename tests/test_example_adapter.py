import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import sys
import subprocess
from renderfault.executables import find_tool
from renderfault.process import ProbeError

from renderfault import fixtures, harness
from renderfault.safeio import InputError
from examples import limited_validator

@unittest.skipUnless(find_tool("ffmpeg") and find_tool("ffprobe"), "Trusted FFmpeg tools required")
class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name) / "corpus"
        fixtures.build_corpus(cls.root, extended=True, orientation=True)

    def test_independent_partial_validator(self):
        report = limited_validator.observe_limited(self.root)
        score = harness.score(self.root,report)
        self.assertEqual(score["counts"],{"exact":8,"false_accept":8,"false_reject":0,
                                         "operational_mismatch":0,"wrong_rules":2})
        categories = {r["id"]:r["category"] for r in score["cases"]}
        self.assertEqual({k for k,v in categories.items() if v=="false_accept"},
            {"non_square_pixels","wrong_fps","missing_audio","wrong_sample_rate",
             "mono_audio","two_audio","rotated_tag","mirrored_tag"})
        self.assertEqual({k for k,v in categories.items() if v=="wrong_rules"},
                         {"multiple_defects","short_silent"})

    def test_expected_outcomes_are_not_observations(self):
        original=limited_validator.observe_limited(self.root)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"copy"; shutil.copytree(self.root,root)
            path=root/"manifest.json"
            manifest=json.loads(path.read_text())
            # Valid but intentionally wrong oracle; the adapter must still inspect media.
            for row in manifest["cases"]:
                if row["expected_status"] == "error":
                    row.update(expected_status="pass",expected_rules=[],expected_error=None)
                else:
                    row.update(expected_status="error",expected_rules=[],expected_error="VALIDATOR_ERROR")
            path.write_text(json.dumps(manifest))
            changed=limited_validator.observe_limited(root)
            self.assertNotEqual(original["manifest_sha256"],changed["manifest_sha256"])
            self.assertEqual(original["observations"],changed["observations"])
            self.assertEqual(harness.score(root,changed)["counts"],
                {"exact":0,"false_accept":11,"false_reject":0,"operational_mismatch":7,"wrong_rules":0})

    def test_missing_tool_and_changed_source(self):
        with patch.object(limited_validator,"find_tool",return_value=None):
            r=limited_validator.observe_limited(self.root)
            self.assertEqual({x["error"] for x in r["observations"]},{"PROBE_UNAVAILABLE"})
            self.assertEqual(harness.score(self.root,r)["counts"]["operational_mismatch"],18)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"copy"; shutil.copytree(self.root,root)
            real=harness.corpus
            def swap(path):
                result=real(path)
                (path/"reference.mp4").write_bytes(b"changed after corpus read")
                return result
            with patch.object(limited_validator,"corpus",side_effect=swap):
                with self.assertRaises(InputError):
                    limited_validator.observe_limited(root)

    def test_snapshot_source_change_after_copy_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"copy"; shutil.copytree(self.root,root)
            real=limited_validator.inspect
            called=0
            def mutate_snapshot_source(path, profile):
                nonlocal called
                if called == 0:
                    (root/"reference.mp4").write_bytes(b"changed after snapshot")
                called+=1
                return real(path,profile)
            with patch.object(limited_validator,"inspect",side_effect=mutate_snapshot_source):
                r=limited_validator.observe_limited(root)
            self.assertEqual(called,18)
            self.assertEqual(r["observations"][0]["status"],"pass")
            with self.assertRaises(InputError): harness.score(root,r)

    def test_cover_art_does_not_count_as_video(self):
        p=self.root.parent/"cover.jpg"
        clip=self.root.parent/"with_cover.mp4"
        subprocess.run([find_tool("ffmpeg"),"-nostdin","-v","error","-n","-f","lavfi","-i",
                        "color=c=blue:s=32x32","-frames:v","1","-threads","1","-update","1",str(p)],
                       check=True,capture_output=True,timeout=15)
        subprocess.run([find_tool("ffmpeg"),"-nostdin","-v","error","-n","-i",str(self.root/"reference.mp4"),
                        "-i",str(p),"-map","0","-map","1","-c","copy","-disposition:v:1","attached_pic",str(clip)],
                       check=True,capture_output=True,timeout=15)
        from renderfault.checker import check_media, parse_profile
        from renderfault.safeio import media_snapshot
        manifest=json.loads((self.root/"manifest.json").read_text())
        data=json.loads(subprocess.run([find_tool("ffprobe"),"-v","error","-show_streams","-of","json",str(clip)],
                        check=True,capture_output=True,timeout=15).stdout)
        video=[s for s in data["streams"] if s["codec_type"]=="video"]
        self.assertEqual(len(video),2)
        self.assertEqual([v["disposition"]["attached_pic"] for v in video],[0,1])
        with media_snapshot(clip,1<<20) as snap:
            self.assertEqual(limited_validator.inspect(snap,parse_profile(manifest["profile"])),("pass",[],None))
        self.assertEqual(check_media(clip,manifest["profile"])["status"],"pass")

class AdapterErrorTests(unittest.TestCase):
    def test_typed_error_not_message(self):
        with patch.object(limited_validator,"find_tool",return_value="/usr/bin/ffprobe"), \
             patch.object(limited_validator,"bounded_process",side_effect=ProbeError("PROBE_TIMEOUT","Different message")):
            self.assertEqual(limited_validator.inspect(Path("input.mp4"),{}),("error",[],"PROBE_TIMEOUT"))

    def test_cli_failure_diagnostics_do_not_leak_paths(self):
        for error,expected in [(InputError("private path"),"Invalid or changed"),
                              (OSError("private path"),"I/O failed"),
                              (ValueError("private path"),"construction failed")]:
            stdout=StringIO(); stderr=StringIO()
            with patch.object(sys,"argv",["limited_adapter","corpus"]), \
                 patch.object(limited_validator,"observe_limited",side_effect=error), \
                 redirect_stdout(stdout),redirect_stderr(stderr):
                with self.assertRaises(SystemExit) as e: limited_validator.main()
            self.assertEqual(e.exception.code,2)
            self.assertIn(expected,stderr.getvalue())
            self.assertNotIn("private path",stderr.getvalue())
            self.assertEqual(stdout.getvalue(),"")
