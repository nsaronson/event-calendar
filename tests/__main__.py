"""Runs the tests (./run.sh test), naming each one as it starts. One that gets stuck
is stopped, showing the line it was on, and the slowest are listed at the end."""
import faulthandler
import sys
import unittest

STUCK = 60  # seconds for any one test; the whole run normally takes a few


class Result(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        faulthandler.dump_traceback_later(STUCK, exit=True)

    def stopTest(self, test):
        faulthandler.cancel_dump_traceback_later()
        super().stopTest(test)


class Runner(unittest.TextTestRunner):
    resultclass = Result


if __name__ == "__main__":
    wanted = sys.argv[1:] or ["discover", "-s", "tests", "-t", "."]
    unittest.main(module=None, argv=["./run.sh test", *wanted], testRunner=Runner, verbosity=2, durations=5)
