"""Security boundary regressions using only temporary synthetic inputs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from renderfault import checker, fixtures, harness, safeio
from renderfault.process import ProbeError, bounded_process, linux_limited_argv


class StrictInputTests(unittest.TestCase):
    def test_strict_json_rejects_ambiguous_inputs(self):
        invalid = (b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":Infinity}',
                   b'{"x":1.5}', b'{"x":1e2}', b'{"x":123456789012345678901}',
                   b'\xff', b'['*18+b'0'+b']'*18,
                   b'{"x":1} {"x":2}', b'{"x":{"y":0,"y":1}}')
        for raw in invalid:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    safeio.strict_json(raw)
        self.assertEqual(safeio.strict_json(b'{"x":"1.5","y":5}'),{"x":"1.5","y":5})

    def test_bounded_regular_and_sha(self):
        with tempfile.TemporaryDirectory() as td:
            leaf=Path(td)/"profile.json"
            raw=b'{ "a": 1 }\n'
            leaf.write_bytes(raw)
            self.assertEqual(safeio.read_json(leaf),({"a":1},hashlib.sha256(raw).hexdigest()))
            with self.assertRaises(safeio.InputError):
                safeio.read_bytes(leaf,len(raw)-1)
            leaf.write_bytes(b"")
            with self.assertRaises(safeio.InputError): safeio.read_bytes(leaf)

    @unittest.skipUnless(os.name=="posix","POSIX regular-file controls")
    def test_symlink_fifo_and_directory_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td); real=base/"content"; real.write_text("data")
            link=base/"link"; link.symlink_to(real)
            fifo=base/"fifo"; os.mkfifo(fifo)
            for path in (link,fifo,base):
                with self.assertRaises(safeio.InputError): safeio.read_bytes(path)

    def test_replacement_between_lstat_and_open_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            leaf=Path(td)/"data"; leaf.write_bytes(b"old")
            other=Path(td)/"other"; other.write_bytes(b"new")
            real_open=os.open
            def swap(path,*a,**kw):
                os.replace(other,leaf)
                return real_open(path,*a,**kw)
            with patch("renderfault.safeio.os.open",side_effect=swap):
                with self.assertRaises(safeio.InputError): safeio.read_bytes(leaf)

    def test_in_place_mutation_while_reading_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            leaf=Path(td)/"data"; leaf.write_bytes(b"old")
            real_read=os.read; changed=False
            def read_then_modify(fd,n):
                nonlocal changed
                data=real_read(fd,n)
                if not changed:
                    changed=True
                    with leaf.open("ab") as f: f.write(b"tamper")
                return data
            with patch("renderfault.safeio.os.read",side_effect=read_then_modify):
                with self.assertRaises(safeio.InputError): safeio.read_bytes(leaf)

    def test_snapshot_private_bounded_verified_and_cleaned(self):
        with tempfile.TemporaryDirectory() as td:
            source=Path(td)/"test.mp4"; source.write_bytes(b"original")
            digest=hashlib.sha256(b"original").hexdigest()
            with safeio.media_snapshot(source,8,digest) as snap:
                self.assertNotEqual(source,snap)
                source.write_bytes(b"tampered")
                self.assertEqual(snap.read_bytes(),b"original")
                if os.name=="posix": self.assertEqual(snap.parent.stat().st_mode&0o777,0o700)
            self.assertFalse(snap.exists())
            with self.assertRaises(safeio.InputError):
                with safeio.media_snapshot(source,8,digest): self.fail("hash bypass")
            with self.assertRaises(safeio.InputError):
                with safeio.media_snapshot(source,7): self.fail("size bypass")
            with self.assertRaises(RuntimeError):
                with safeio.media_snapshot(source,8) as snap: raise RuntimeError("test")
            self.assertFalse(snap.exists())


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
class ActualSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(); cls.addClassCleanup(cls.tmp.cleanup)
        cls.root=Path(cls.tmp.name)/"base"; fixtures.build_corpus(cls.root)

    def test_source_swapped_after_corpus_check_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"copy"; shutil.copytree(self.root,root)
            old=harness.corpus
            def swap(*a,**kw):
                data=old(*a,**kw); shutil.copyfile(root/"reference.mp4",root/"wrong_width.mp4")
                return data
            with patch("renderfault.harness.corpus",side_effect=swap):
                with self.assertRaises(safeio.InputError): harness.observe(root)

    def test_source_swapped_after_snapshot_does_not_change_probe(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"copy"; shutil.copytree(self.root,root)
            old=harness.check_snapshot; seen=[]
            def swap(path,profile):
                seen.append(path)
                if len(seen)==2: shutil.copyfile(root/"reference.mp4",root/"non_square_pixels.mp4")
                return old(path,profile)
            with patch("renderfault.harness.check_snapshot",side_effect=swap):
                report=harness.observe(root)
            record=next(r for r in report["observations"] if r["id"]=="non_square_pixels")
            self.assertEqual((record["status"],record["failed_rules"]),("fail",["video.sar"]))
            self.assertTrue(all(not p.exists() for p in seen))
            with self.assertRaises(safeio.InputError): harness.score(root,report)

    @unittest.skipUnless(os.name=="posix","POSIX symlink and FIFO")
    def test_checker_special_media_error(self):
        manifest,_,_=harness.corpus(self.root)
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/"link.mp4"; path.symlink_to(self.root/"reference.mp4")
            fifo=Path(td)/"fifo.mp4"; os.mkfifo(fifo)
            for f in (path,fifo):
                self.assertEqual(checker.check_media(f,manifest["profile"])["error"],"UNSUPPORTED_INPUT")


class ProcessTests(unittest.TestCase):
    def test_environment_and_working_directory(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,{"RF_TEST_SECRET":"synthetic"}):
            data=bounded_process([sys.executable,"-c",
                "import os,json;print(json.dumps([os.getenv('RF_TEST_SECRET'),os.getcwd()]))"],cwd=Path(td))
            secret,cwd=json.loads(data)
            self.assertIsNone(secret); self.assertEqual(Path(cwd).resolve(),Path(td).resolve())

    def test_both_pipes_and_output_cap(self):
        out=bounded_process([sys.executable,"-c","import sys;sys.stderr.write('s'*700000);sys.stdout.write('r'*700000)"])
        self.assertEqual(out,b"r"*700000)
        for pipe in ("stdout","stderr"):
            with self.assertRaisesRegex(ProbeError,"PROBE_OUTPUT_LIMIT"):
                bounded_process([sys.executable,"-c",f"import sys;sys.{pipe}.write('x'*1100000)"])

    def test_timeout_and_nonzero(self):
        with self.assertRaisesRegex(ProbeError,"PROBE_TIMEOUT"):
            bounded_process([sys.executable,"-c","import time;time.sleep(2)"],timeout=.2)
        with self.assertRaisesRegex(ProbeError,"PROBE_FAILED"):
            bounded_process([sys.executable,"-c","print('valid-looking result');raise SystemExit(1)"])

    @unittest.skipUnless(os.name=="posix","POSIX process groups")
    def test_owned_descendants_terminated_on_timeout_and_overflow(self):
        for mode in ("timeout","overflow"):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as td:
                marker=Path(td)/"marker"
                child=f"import time;from pathlib import Path;time.sleep(1.5);Path({str(marker)!r}).touch()"
                parent=f"import subprocess,sys;subprocess.Popen([sys.executable,'-c',{child!r}])"
                if mode=="overflow": parent+=";sys.stdout.write('x'*1100000)"
                with self.assertRaisesRegex(ProbeError,"PROBE_TIMEOUT" if mode=="timeout" else "PROBE_OUTPUT_LIMIT"):
                    bounded_process([sys.executable,"-c",parent],timeout=.3 if mode=="timeout" else 5)
                time.sleep(1.6)
                self.assertFalse(marker.exists())

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux limits")
    def test_linux_limits_and_setup_error(self):
        exe=str(Path(sys.executable).resolve())
        snippet="import json,resource as r;print(json.dumps([r.getrlimit(k) for k in (r.RLIMIT_AS,r.RLIMIT_CPU,r.RLIMIT_NOFILE,r.RLIMIT_CORE)]))"
        actual=json.loads(bounded_process([exe,"-c",snippet],linux_limits=True))
        for pair,cap in zip(actual,[(2*1024**3,2*1024**3),(15,17),(64,64),(0,0)]):
            self.assertTrue(0<=pair[0]<=pair[1]<=cap[1]);self.assertLessEqual(pair[0],cap[0])
        self.assertEqual(actual[-1],[0,0])
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaisesRegex(ProbeError,"PROBE_LIMIT_SETUP"):
                bounded_process([str(Path(td)/"missing")],linux_limits=True)
        with self.assertRaisesRegex(ProbeError,"PROBE_LIMIT_SETUP"):
            bounded_process(["python","-c","pass"],linux_limits=True)
        with self.assertRaisesRegex(ProbeError,"PROBE_TERMINATED"):
            bounded_process([exe,"-c","import os,signal;os.kill(os.getpid(),signal.SIGTERM)"],linux_limits=True)

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux limits")
    def test_preserve_lower_limits_and_denied_allocation(self):
        exe=str(Path(sys.executable).resolve())
        check=("import json,resource as r; print(json.dumps([r.getrlimit(r.RLIMIT_AS),r.getrlimit(r.RLIMIT_NOFILE)]));"
               "\ntry: bytearray(80*1024**2)\nexcept MemoryError: print('allocation denied')\nelse: raise SystemExit(9)")
        argv=linux_limited_argv([exe,"-c",check])
        pre=("import os,resource as r;r.setrlimit(r.RLIMIT_AS,(64*1024**2,64*1024**2));"
             "r.setrlimit(r.RLIMIT_NOFILE,(32,40));"+f"os.execv({argv[0]!r},{argv!r})")
        out=bounded_process([exe,"-c",pre]).decode().splitlines()
        self.assertEqual(json.loads(out[0]),[[64*1024**2,64*1024**2],[32,40]])
        self.assertEqual(out[1],"allocation denied")
