"""Executable contracts shared by both clients' disposable Python fixtures."""
from pathlib import Path
import subprocess
import sys


def mean_contract():
    from app.mathx import mean
    for xs in ([2, 4], [5], [2, 4, 6], [-2, 0, 5], [1.25] * 4):
        expected = sum(xs) / len(xs)
        if mean(xs) != expected:
            raise AssertionError("Wrong mean for %r" % xs)
    try:
        mean([])
    except ValueError:
        return
    raise AssertionError("Expected ValueError on an empty list")


def shout_contract():
    for args, expected in (([], "Helo, world!"), (["Ann"], "Helo, Ann!"),
                           (["--shout", "Ann"], "HELO, ANN!"), (["--shout", "Jo"], "HELO, JO!")):
        command = [sys.executable, "-B", "-m", "app.greet", *args]
        if subprocess.check_output(command, text=True, timeout=5).rstrip("\r\n") != expected:
            raise AssertionError("Unexpected CLI output for %r" % args)


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    {"mean": mean_contract, "shout": shout_contract}[sys.argv[1]]()
