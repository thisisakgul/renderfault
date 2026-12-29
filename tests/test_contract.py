import copy
from fractions import Fraction
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from renderfault import checker, fixtures, harness

# Independent expected video count, audio count, coded dimensions, SAR, rate,
# audio rate/channels, seconds, final rules. No generator fields consulted here.
EXPECTED = {
    "reference": (1,1,180,320,"1:1","24/1",48000,2,2,()),
    "non_square_pixels": (1,1,180,320,"4:3","24/1",48000,2,2,("video.sar",)),
    "wrong_width": (1,1,192,320,"1:1","24/1",48000,2,2,("video.dimensions",)),
    "wrong_fps": (1,1,180,320,"1:1","30/1",48000,2,2,("video.fps",)),
    "short_duration": (1,1,180,320,"1:1","24/1",48000,2,1,("container.duration",)),
    "missing_audio": (1,0,180,320,"1:1","24/1",None,None,2,("audio.count",)),
    "wrong_sample_rate": (1,1,180,320,"1:1","24/1",44100,2,2,("audio.sample_rate",)),
    "mono_audio": (1,1,180,320,"1:1","24/1",48000,1,2,("audio.channels",)),
    "healthy_solid": (1,1,180,320,"1:1","24/1",48000,2,2,()),
    "healthy_encoding": (1,1,180,320,"1:1","24/1",48000,2,2,()),
    "multiple_defects": (1,1,192,320,"4:3","30/1",44100,1,2,
                         ("video.dimensions","video.sar","video.fps","audio.sample_rate","audio.channels")),
    "short_silent": (1,0,180,320,"1:1","24/1",None,None,1,("container.duration","audio.count")),
    "audio_only": (0,1,None,None,None,None,48000,2,2,("video.count",)),
    "two_audio": (1,2,180,320,"1:1","24/1",48000,2,2,("audio.count",)),
    "two_video": (2,1,180,320,"1:1","24/1",48000,2,2,("video.count",)),
    "rotated_tag": (1,1,180,320,"1:1","24/1",48000,2,2,("video.display_transform",)),
    "mirrored_tag": (1,1,180,320,"1:1","24/1",48000,2,2,("video.display_transform",)),
}

@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg tools required")
class MediaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name) / "corpus"
        cls.manifest = fixtures.build_corpus(cls.root, extended=True, orientation=True)
        cls.report = harness.observe(cls.root)

    def test_real_independent_oracle(self):
        cases = {r["id"]: r for r in self.manifest["cases"]}
        self.assertEqual(set(cases), set(EXPECTED)|{"unreadable"})
        self.assertEqual(len({r["sha256"] for r in cases.values()}), 18)
        for name, values in EXPECTED.items():
            with self.subTest(name=name):
                vc, ac, w, h, sar, fps, rate, channels, seconds, rules = values
                p = subprocess.run(["ffprobe","-v","error","-show_streams","-show_format",
                                    "-of","json",str(self.root/cases[name]["file"])],
                                   capture_output=True,check=True,timeout=15)
                d=json.loads(p.stdout)
                video=[x for x in d["streams"] if x["codec_type"]=="video"]
                audio=[x for x in d["streams"] if x["codec_type"]=="audio"]
                self.assertEqual((len(video),len(audio)),(vc,ac))
                for v in video:
                    self.assertEqual((v["width"],v["height"],v["sample_aspect_ratio"],v["avg_frame_rate"]),
                                     (w,h,sar,fps))
                for a in audio:
                    self.assertEqual((int(a["sample_rate"]),a["channels"]),(rate,channels))
                self.assertAlmostEqual(float(d["format"]["duration"]),seconds,places=3)
                self.assertEqual(set(cases[name]["expected_rules"]),set(rules))
                self.assertEqual(cases[name]["expected_status"],"fail" if rules else "pass")
        p=subprocess.run(["ffprobe","-v","error",str(self.root/"unreadable.mp4")],
                         capture_output=True,timeout=15)
        self.assertNotEqual(p.returncode,0)

    def test_baseline_and_full_exact(self):
        self.assertEqual(harness.score(self.root,self.report)["counts"],
            {"exact":18,"false_accept":0,"false_reject":0,"operational_mismatch":0,"wrong_rules":0})
        b=harness.score(self.root,harness.observe(self.root,baseline=True))
        self.assertEqual(b["counts"],{"exact":4,"false_accept":14,"false_reject":0,"operational_mismatch":0,"wrong_rules":0})

    def test_checker_cli_real_status(self):
        for case in self.manifest["cases"]:
            with self.subTest(name=case["id"]):
                p=subprocess.run([sys.executable,"-m","renderfault.checker",str(self.root/case["file"]),
                                  "--profile",str(self.root/"manifest.json")],capture_output=True,timeout=20)
                self.assertEqual(p.returncode,{"pass":0,"fail":1,"error":3}[case["expected_status"]])
                d=json.loads(p.stdout)
                self.assertEqual(d["status"],case["expected_status"])
                self.assertEqual(d["error"],case["expected_error"])
                self.assertEqual({r["rule"] for r in d["results"] if r["status"]=="fail"},
                                 set(case["expected_rules"]))
                self.assertNotIn(str(self.root).encode(),p.stdout)

    def test_report_errors_and_missing_probe(self):
        for code in ("PROBE_TIMEOUT","PROBE_UNAVAILABLE","PROBE_LIMIT_SETUP",
                     "PROBE_TERMINATED","METADATA_UNAVAILABLE","VALIDATOR_ERROR"):
            d=copy.deepcopy(self.report)
            next(x for x in d["observations"] if x["id"]=="unreadable")["error"]=code
            self.assertEqual(harness.score(self.root,d)["counts"]["exact"],17)
            self.assertEqual(harness.score(self.root,d)["counts"]["operational_mismatch"],1)
        with patch.dict(os.environ,{"PATH":""}):
            result=harness.score(self.root,harness.observe(self.root))
        self.assertEqual(result["counts"]["exact"],0)
        self.assertEqual(result["counts"]["operational_mismatch"],18)

    def test_report_schema_rejects_invalid(self):
        for mutate in (
            lambda r:r.update(schema_version=1),
            lambda r:r.update(schema_version=True),
            lambda r:r.update(manifest_sha256="0"*64),
            lambda r:r["observations"].pop(),
            lambda r:r["observations"][0].update(id="unknown"),
            lambda r:r["observations"][0].update(sha256="0"*64),
            lambda r:r["observations"][0].update(error="PROBE_FAILED"),
            lambda r:r["observations"][0].update(status="fail",failed_rules=[]),
            lambda r:r["observations"][0].update(status="fail",failed_rules=["../secret"]),
            lambda r:r["observations"][0].update(command="ignored"),
            lambda r:r["observations"].__setitem__(1,copy.deepcopy(r["observations"][0])),
        ):
            d=copy.deepcopy(self.report)
            mutate(d)
            with self.assertRaises(checker.InputError):
                harness.score(self.root,d)

    def test_count_rules_skip_dependent_measurements(self):
        for name in ("audio_only","two_video","two_audio","short_silent"):
            d=checker.check_media(self.root/f"{name}.mp4",self.manifest["profile"])
            self.assertEqual(d["status"],"fail")
            skips={x["rule"] for x in d["results"] if x["status"]=="skip"}
            self.assertEqual(skips,{"video.dimensions","video.sar","video.fps","video.display_transform"}
                if name in ("audio_only","two_video") else {"audio.sample_rate","audio.channels"})

    def test_no_overwrite_and_tampering(self):
        before=(self.root/"manifest.json").read_bytes()
        with self.assertRaises(FileExistsError):
            fixtures.build_corpus(self.root)
        self.assertEqual((self.root/"manifest.json").read_bytes(),before)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"copy"; shutil.copytree(self.root,root)
            with (root/"reference.mp4").open("ab") as fh: fh.write(b"tamper")
            with self.assertRaises(checker.InputError):
                harness.corpus(root)

    def test_orientation_packet_data_remains_identical(self):
        results=[]
        for name in ("reference","rotated_tag","mirrored_tag"):
            p=subprocess.run(["ffprobe","-v","error","-select_streams","v:0","-show_packets",
                "-show_data_hash","sha256","-show_entries","packet=data_hash","-of","json",
                str(self.root/f"{name}.mp4")],capture_output=True,check=True,timeout=15)
            results.append([r["data_hash"] for r in json.loads(p.stdout)["packets"]])
        self.assertEqual(len(results[0]),48)
        self.assertEqual(results[0],results[1]); self.assertEqual(results[0],results[2])

class ModelTests(unittest.TestCase):
    def test_decision_table(self):
        values=[("pass",(),None),("fail",("video.fps",),None),("error",(),"PROBE_FAILED")]
        expected=[["exact","false_reject","operational_mismatch"],
                  ["false_accept","exact","operational_mismatch"],
                  ["false_accept","operational_mismatch","exact"]]
        for i,a in enumerate(values):
            for j,b in enumerate(values):
                self.assertEqual(harness.classify(a,b),expected[i][j])
        self.assertEqual(harness.classify(values[1],("fail",("video.sar",),None)),"wrong_rules")
        self.assertEqual(harness.classify(values[2],("error",(),"PROBE_TIMEOUT")),"operational_mismatch")

    def test_invalid_profile_and_unmeasurable(self):
        p={"width":180,"height":320,"fps":"24/1","sar":"1/1","duration":"2",
           "duration_tolerance":"0.05","audio_count":1,"sample_rate":48000,"channels":2}
        for update in ({"width":True},{"fps":"NaN"},{"sar":"1/0"},{"duration":"-1"},
                       {"sample_rate":0},{"unexpected":True}):
            with self.assertRaises(checker.InputError): checker.parse_profile(dict(p,**update))
        r=checker.measure({"streams":[{"codec_type":"video"},{"codec_type":"audio"}],
                           "format":{"duration":"2"}},checker.parse_profile(p))
        self.assertEqual((r["status"],r["error"]),("error","METADATA_UNAVAILABLE"))
