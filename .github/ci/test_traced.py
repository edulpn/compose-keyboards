"""Checks what traced.py records of a run's imports: python3 .github/ci/test_traced.py (exit 1 on a miss).

A module the run looked for and didn't find has to be recorded as well as one it loaded: a file added by that
name later (a layout's preroute.py) changes what the run does, and routed.py / affected.py can only see that
through the record."""
import importlib
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import traced  # noqa: E402


def main():
    bad = 0
    with tempfile.TemporaryDirectory() as r:
        pkg = os.path.join(r, "layouts", "kb")
        os.makedirs(pkg)
        for d in (os.path.join(r, "layouts"), pkg):
            open(os.path.join(d, "__init__.py"), "w").close()
        open(os.path.join(pkg, "layout.py"), "w").write("KEYS = 1\n")
        sys.path.insert(0, r)
        sys.addaudithook(traced._hook)
        sys.meta_path.insert(0, traced._Lookups)
        try:
            importlib.import_module("layouts.kb.layout")
            try:
                importlib.import_module("layouts.kb.preroute")
            except ModuleNotFoundError:
                pass
            importlib.import_module("json")                      # not one of the repository's packages
        finally:
            sys.meta_path.remove(traced._Lookups)
            sys.path.remove(r)
    for name, want in (("layouts.kb.layout", True), ("layouts.kb.preroute", True), ("json", False)):
        got = name in traced.seen_imports
        bad += got != want
        print(("ok    " if got == want else "WRONG ") + f"{name}: {'recorded' if got else 'not recorded'}"
              + ("" if got == want else f" (want {'recorded' if want else 'not recorded'})"))
    return bad


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
