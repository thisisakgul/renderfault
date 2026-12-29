"""Independent cadence/display-matrix checks, including two actual media encodes."""
import copy
from fractions import Fraction
import json
from pathlib import Path
import shutil
import struct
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

def _make_vfr_fixture(cfr: Path, dst: Path):
    """Edit only a generated no-B-frame MP4's video stts table.

    The muxer controls the final packet duration differently across FFmpeg
    versions. Use 48 known sample durations of 1,3 ticks instead of relying
    on its last-frame inference. The total remains 96 ticks at 48 Hz.
    This helper accepts only the tiny local test fixture, not user media.
    """
    data = cfr.read_bytes()

    def boxes(start, end):
        while start < end:
            size, kind = struct.unpack_from(">I4s", data, start)
            if size < 8 or start + size > end:
                raise ValueError("unexpected fixture box size")
            yield start, size, kind
            start += size

    def children(box):
        return list(boxes(box[0] + 8, box[0] + box[1]))

    def only(entries, kind):
        found = [box for box in entries if box[2] == kind]
        if len(found) != 1:
            raise ValueError(f"expected one fixture {kind!r} box")
        return found[0]

    top = list(boxes(0, len(data)))
    moov, mdat = only(top, b"moov"), only(top, b"mdat")
    if moov[0] < mdat[0] + mdat[1]:
        raise ValueError("fixture moov must follow media data")
    tracks = []
    for trak in children(moov):
        if trak[2] != b"trak":
            continue
        mdia = only(children(trak), b"mdia")
        hdlr = only(children(mdia), b"hdlr")
        if data[hdlr[0]+16:hdlr[0]+20] == b"vide":
            tracks.append((trak, mdia))
    if len(tracks) != 1:
        raise ValueError("expected one fixture video track")
    trak, mdia = tracks[0]
    minf = only(children(mdia), b"minf")
    stbl = only(children(minf), b"stbl")
    entries = children(stbl)
    if any(b[2] == b"ctts" for b in entries):
        raise ValueError("fixture must have no composition offsets")
    stts = only(entries, b"stts")
    pos, size, _ = stts
    if size != 24 or data[pos+8:pos+size] != struct.pack(">IIII", 0, 1, 48, 2):
        raise ValueError("unexpected fixture constant sample timing")
    payload = struct.pack(">II", 0, 48) + b"".join(
        struct.pack(">II", 1, ticks) for ticks in [1, 3] * 24)
    replacement = struct.pack(">I4s", len(payload)+8, b"stts") + payload
    delta = len(replacement) - size
    updated = bytearray(data)
    for offset, old_size, _ in (moov, trak, mdia, minf, stbl):
        struct.pack_into(">I", updated, offset, old_size + delta)
    updated[pos:pos+size] = replacement
    with dst.open("xb") as f:
        f.write(updated)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg tools required")
class TimingMediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(); cls.addClassCleanup(cls.tmp.cleanup)
        cls.root=Path(cls.tmp.name)
        cls.ref=cls.root/"ref.mp4"
        fixtures.encode(shutil.which("ffmpeg"),fixtures.CASES[0],cls.ref)
        cfr48=cls.root/"cfr48.mp4"
        subprocess.run(["ffmpeg","-nostdin","-v","error","-n","-i",str(cls.ref),
            "-map","0","-video_track_timescale","48","-c:v","libx264",
            "-threads","1","-bf","0","-c:a","copy",str(cfr48)],
            capture_output=True,check=True,timeout=30)
        cls.vfr=cls.root/"vfr.mp4"
        _make_vfr_fixture(cfr48,cls.vfr)

    def test_actual_equal_average_vfr(self):
        self.assertEqual(checker.check_media(self.ref,PROFILE)["status"],"pass")
        report=checker.check_media(self.vfr,PROFILE)
        self.assertEqual(report["status"],"pass",report)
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
