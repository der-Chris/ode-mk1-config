"""Tests for startNMU.command. Run with: python3 -m unittest discover tests

NMU and every command that could change the system or reach the network are
replaced by stand-ins, and the script works on a temporary hosts file.
"""
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "startNMU.command"
CLEAN = "127.0.0.1\tlocalhost\n"
STANDINS = {
    "sudo": '[ "$1" = -v ] && exit ${NO_SUDO:-0}; exec "$@"',
    "route": """case "$*" in
        *delete*) rm -f "$T/route" ;;
        *add*) [ -n "$BAD_ROUTE" ] || echo "${@: -1}" > "$T/route" ;;
        *get*) echo "  interface: $(cat "$T/route" 2>/dev/null || echo en0)" ;;
        esac""",
    "ifconfig": """[ "$1" = -l ] && { echo "lo0 en0 en9 $EXTRA"; exit; }
        case $1 in
        en9 | en11) printf '\\tinet 2.0.0.3 netmask 0xff000000\\n\\tstatus: %s\\n' "${LINK:-active}" ;;
        en0) printf '\\tinet 192.0.2.5 netmask 0xffffff00\\n\\tstatus: active\\n' ;;
        esac""",
    "python3": """[ -z "$BAD_NAME" ] && awk '/nmu-test/ {print $1; f=1} END {if (!f) print "127.0.0.1"}' "$T/hosts" """,
    "hostname": 'echo "${NAME-test-mac.local}"',
    "ping": ":",
    "arp": '[ -z "$NODE_ON" ] || echo "? (2.0.0.2) at 0:50:c2:0:0:1 on en9 ifscope [ethernet]"',
    "pgrep": '[ -n "$NMU_OPEN" ]',
    "lsof": '[ -z "$PORT_BUSY" ] || echo 1',
    "sleep": ":",
    "nmu": 'echo "NMU RUNS via $(cat "$T/route")"; grep nmu-test "$T/hosts"; [ -z "$CTRL_C" ] || kill -INT $PPID $$',
}


@unittest.skipUnless(sys.platform == "darwin", "macOS script")
class StartNmuTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.dir = pathlib.Path(cls.folder.name)
        (cls.dir / "bin").mkdir()
        for name, body in STANDINS.items():
            path = cls.dir / "bin" / name
            path.write_text("#!/bin/bash\n" + body + "\n")
            path.chmod(0o755)
        text = SCRIPT.read_text()
        for name, target in (("NMU", "bin/nmu"), ("HOSTS", "hosts")):
            text, count = re.subn(rf"(?m)^{name}=/.*$", f"{name}='{cls.dir / target}'", text)
            assert count == 1, name  # never run it with the real path
        cls.script = cls.dir / "script"
        cls.script.write_text(text)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def run_script(self, *args, hosts=CLEAN, answer="\n", **env):
        (self.dir / "hosts").write_text(hosts)
        env = {"T": str(self.dir), "TERM_PROGRAM": "Apple_Terminal",
               "PATH": f"{self.dir / 'bin'}:{os.environ['PATH']}", **env}
        done = subprocess.run(["/bin/bash", str(self.script), *args], input=answer, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30,
                              universal_newlines=True)
        # Whatever happened, nothing may be left behind.
        self.assertEqual((self.dir / "hosts").read_text(), CLEAN, done.stdout)
        self.assertFalse((self.dir / "route").exists(), done.stdout)
        return done.stdout

    def test_starts_nmu_with_both_changes(self):
        out = self.run_script()
        self.assertIn("NMU RUNS via en9\n2.0.0.3 test-mac.local # nmu-test", out)
        self.assertNotIn("WARNING", out)
        self.assertNotIn("NOT undone", out)

    def test_leftover_line_is_replaced(self):
        out = self.run_script(hosts=CLEAN + "2.0.0.9 old # nmu-test\n")
        self.assertIn("NMU RUNS", out)
        self.assertNotIn("2.0.0.9", out)

    def test_cleans_up_after_ctrl_c(self):
        self.assertIn("The broadcast route is removed.", self.run_script(CTRL_C="1"))

    def test_real_node_needs_confirmation(self):
        out = self.run_script(NODE_ON="1")
        self.assertLess(out.index("WARNING"), out.index("NMU RUNS"))
        self.assertNotIn("NMU RUNS", self.run_script(NODE_ON="1", answer="n\n"))
        # No answer at all, for example a closed input, is not a yes.
        self.assertNotIn("NMU RUNS", self.run_script(NODE_ON="1", answer=""))

    def test_chooses_the_adapter(self):
        self.assertIn("Name one", self.run_script(EXTRA="en11"))
        self.assertIn("NMU RUNS via en11", self.run_script("en11", EXTRA="en11"))
        self.assertIn("en0 has no 2.x address", self.run_script("en0"))

    def test_stops_before_changing_anything(self):
        for env, message in (({"LINK": "inactive"}, "No connected adapter"),
                             ({"NMU_OPEN": "1"}, "already open"),
                             ({"PORT_BUSY": "1"}, "3330 or 3333"),
                             ({"TERM_PROGRAM": "other"}, "Terminal app"),
                             ({"NAME": "bad name"}, "Unexpected computer name"),
                             ({"NO_SUDO": "1"}, "Nothing was changed")):
            with self.subTest(message):
                out = self.run_script(**env)
                self.assertIn("STOP: ", out)
                self.assertIn(message, out)
                self.assertNotIn("NMU RUNS", out)
                self.assertNotIn("Undoing", out)

    def test_says_where_nmu_belongs(self):
        nmu = self.dir / "bin" / "nmu"
        nmu.chmod(0o644)
        self.addCleanup(nmu.chmod, 0o755)
        out = self.run_script()
        self.assertIn("install NMU 1.85 in /Applications", out)
        self.assertNotIn("Undoing", out)

    def test_stops_and_undoes_if_a_change_fails(self):
        for env, message in (({"BAD_ROUTE": "1"}, "Broadcasts don't go to en9"),
                             ({"BAD_NAME": "1"}, "name doesn't lead to 2.0.0.3")):
            with self.subTest(message):
                out = self.run_script(**env)
                self.assertIn(message, out)
                self.assertNotIn("NMU RUNS", out)
                self.assertIn("is clean", out)


if __name__ == "__main__":
    unittest.main()
