"""Independent cadence/display-matrix checks, including two actual media encodes."""
import copy
from fractions import Fraction
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from renderfault import checker, fixtures, timing

PROFILE = {"width":180,"height":320,"fps":"24/1","sar":"1/1","duration":"2",
           "duration_tolerance":"0.05","audio_count":1,"sample_rate":48000,"channels":2}

def packet_data():
    return {"streams":[{"time_base":"1/48","nb_frames":"4"}],
            "packets":[{"stream_index":0,"pts":p,"duration":2} for p in (-4,2,-2,0)]}

class TimingModelTests(unittest.TestCase):
    def test_sorted_negative_pts(self):
        r=timing.measure_packet_timing(packet_data(),Fraction(24))
        self.assertEqual((r["status"],r["packet_count"],r["min_pts_gap"],r["max_pts_gap"]),
                         ("pass",4,2,2))

    def test_duplicate_and_incorrect_duration(self):
        d=packet_data(); d["packets"][2]["pts"]=0
        d["packets"][1]["duration"]=1
        r=timing.measure_packet_timing(d,Fraction(24))
        self.assertEqual((r["status"],r["bad_pts_gaps"],r["bad_packet_durations"]),("fail",2,1))

    def test_unverified_packet_fields_and_counts(self):
        for mutate in (
            lambda d:d["packets"].pop(),
            lambda d:d["streams"].append({"time_base":"1/48","nb_frames":"4"}),
            lambda d:d["streams"][0].update(nb_frames=True),
            lambda d:d["streams"][0].update(time_base="0/1"),
            lambda d:d["packets"][0].pop("pts"),
            lambda d:d["packets"][0].update(pts=2**63),
            lambda d:d["packets"][0].update(pts=True),
            lambda d:d["packets"][0].update(duration=0),
            lambda d:d["packets"][0].update(stream_index=1),
            lambda d:d["packets"][0].update(stream_index=-1),
        ):
            d=packet_data(); mutate(d)
            with self.subTest(data=d):
                r=timing.measure_packet_timing(d,Fraction(24))
                self.assertEqual((r["status"],r["error"]),("error","METADATA_UNAVAILABLE"))

    def test_nonintegral_ticks_are_unknown(self):
        r=timing.measure_packet_timing(packet_data(),Fraction(30))
        self.assertEqual((r["status"],r["reason"]),("error","non_integral_target_ticks"))

class DisplayMatrixTests(unittest.TestCase):
    def test_identity_translation_scale_and_bounds(self):
        ident="00000000: 65536 0 0\n00000001: 0 65536 0\n00000002: 0 0 1073741824"
        def wrap(matrix):
            return {"side_data_list":[{"side_data_type":"Display Matrix","displaymatrix":matrix}]}
        self.assertEqual(checker.display_transform({}),"identity")
        self.assertEqual(checker.display_transform(wrap(ident)),"identity")
        for m in (ident.replace("00000002: 0 0","00000002: 65536 0"),
                  ident.replace("65536 0 0","32768 0 0"),
                  ident.replace("65536 0 0","-65536 0 0")):
            self.assertEqual(checker.display_transform(wrap(m)),"non_identity")
        for m in (None, ident.replace("65536 0 0","2147483648 0 0"),
                  ident.replace("00000001:","00000000:"), ident+"\nextra",
                  ident.replace("65536 0 0","65536 0")):
            self.assertIsNone(checker.display_transform(wrap(m)))
        d=wrap(ident); d["side_data_list"]*=2
        self.assertIsNone(checker.display_transform(d))
        self.assertIsNone(checker.display_transform({"side_data_list":None}))

@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg tools required")
class TimingMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(); cls.addClassCleanup(cls.tmp.cleanup)
        cls.root=Path(cls.tmp.name)
        cls.ref=cls.root/"ref.mp4"
        fixtures.encode(shutil.which("ffmpeg"),fixtures.CASES[0],cls.ref)
        cls.vfr=cls.root/"vfr.mp4"
        subprocess.run(["ffmpeg","-nostdin","-v","error","-n","-i",str(cls.ref),
            "-vf",r"settb=1/48,setpts=2*N-mod(N\,2)+2*eq(N\,47)",
            "-enc_time_base","1:48","-fps_mode","vfr","-video_track_timescale","48",
            "-c:v","libx264","-threads","1","-bf","0","-c:a","copy",str(cls.vfr)],
            capture_output=True,check=True,timeout=30)

    def test_actual_equal_average_vfr(self):
        self.assertEqual(checker.check_media(self.ref,PROFILE)["status"],"pass")
        self.assertEqual(checker.check_media(self.vfr,PROFILE)["status"],"pass")
        good=timing.check_timing(self.ref,PROFILE); bad=timing.check_timing(self.vfr,PROFILE)
        self.assertEqual((good["status"],good["packet_count"],good["bad_pts_gaps"],good["bad_packet_durations"]),("pass",48,0,0))
        self.assertEqual((bad["status"],bad["packet_count"],bad["bad_pts_gaps"],bad["bad_packet_durations"]),("fail",48,47,48))
        self.assertEqual((bad["min_pts_gap"],bad["max_pts_gap"]),(1,3))

    def test_actual_125_second_3000_packets(self):
        p=self.root/"long.mp4"
        subprocess.run(["ffmpeg","-nostdin","-v","error","-n","-f","lavfi","-i",
            "color=c=black:size=180x320:rate=24:duration=125","-c:v","libx264",
            "-threads","1","-preset","ultrafast","-an",str(p)],capture_output=True,
            check=True,timeout=45)
        r=timing.check_timing(p,dict(PROFILE,duration="125",audio_count=0))
        self.assertEqual((r["status"],r["packet_count"],r["bad_pts_gaps"],r["bad_packet_durations"]),("pass",3000,0,0))
