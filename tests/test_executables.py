import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from renderfault import executables, fixtures

@unittest.skipUnless(os.name == "posix" and shutil.which("ffprobe") and shutil.which("ffmpeg"),
                     "POSIX + FFmpeg required")
class ExecutableTests(unittest.TestCase):
    def test_relative_or_empty_path_never_executes_local_program(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as td:
            cwd = Path(td)
            corpus = cwd / "corpus"
            fixtures.build_corpus(corpus)
            for name in ("ffprobe", "ffmpeg"):
                fake = cwd / name
                fake.write_text("#!/bin/sh\nprintf synthetic > " + str(cwd / "marker") + "\nexit 1\n")
                fake.chmod(0o700)
            original = os.environ.get("PATH", os.defpath)
            for first in ("", ".", "../" + cwd.name):
                env = dict(os.environ, PATH=first+os.pathsep+original, PYTHONPATH=str(root))
                for tool in ("checker", "timing"):
                    p = subprocess.run([sys.executable, "-m", "renderfault."+tool,
                        str(corpus/"reference.mp4"), "--profile", str(corpus/"manifest.json")],
                        cwd=cwd, env=env, capture_output=True, timeout=15)
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertEqual(json.loads(p.stdout)["status"], "pass")
                    self.assertFalse((cwd/"marker").exists())
                output = cwd / ("out"+str(len(list(cwd.glob("out*")))))
                p = subprocess.run([sys.executable,"-m","renderfault.fixtures",str(output)],
                                   cwd=cwd,env=env,capture_output=True,timeout=30)
                self.assertEqual(p.returncode,0,p.stderr)
                self.assertFalse((cwd/"marker").exists())

    def test_relative_only_never_resolves_tool(self):
        for path in ("", ".", "relative", os.pathsep):
            with patch.dict(os.environ, {"PATH": path}):
                self.assertIsNone(executables.find_tool("ffprobe"))
                self.assertIsNone(executables.find_tool("ffmpeg"))
