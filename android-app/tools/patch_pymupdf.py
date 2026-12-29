"""Prepare the PyMuPDF and MuPDF sources for compiling for Android.

    python patch_pymupdf.py <pymupdf source> <mupdf source>

Both build with a mix of environment variables and checks for "Linux", and
cibuildwheel's cross environment reports "Android". Every edit has to match
exactly once, so a new version fails here instead of building something wrong.
"""

from __future__ import annotations

import sys
from pathlib import Path


def replace(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    if text.count(old) != 1:
        sys.exit(f"{path}: expected once, found {text.count(old)} times: {old!r}")
    path.write_text(text.replace(old, new))


# Python takes this as "running on a phone" and then starts commands with
# /system/bin/sh, which the build machine does not have.
SHELL = '''
import sys
if hasattr(sys, 'getandroidapilevel'):
    del sys.getandroidapilevel
'''

# setup.py runs inside the cross environment, the only place where these can
# still be changed: cibuildwheel overwrites them after reading its own options.
ENVIRONMENT = '''
def _android_environment():
    env = os.environ
    # The C++ parts are linked by calling $CXX or $LD without $LDFLAGS.
    env['CXX'] = f"{env['CXX']} {env['LDFLAGS']} -Wl,-s"
    env['LD'] = env['CXX']
    # Android only loads libraries whose name ends in .so.
    env['USE_SONAME'] = 'no'
    env['XLIB_LDFLAGS'] = '-Wl,-soname,libmupdf.so'
    env['XLIBS'] = '-llog'          # MuPDF writes to Android's log
    # MuPDF's makefile: this is not the build machine's Linux, and what
    # pkg-config finds there does not count.
    env['OS'] = 'Android'
    env['HAVE_LIBCRYPTO'] = 'no'
    env['HAVE_X11'] = 'no'

_android_environment()

import pipcl
'''

# The headers are only for compiling against the wheel, and the app would
# unpack them on the phone. The C++ library has to be inside the package,
# because Chaquopy does not unpack auditwheel's pymupdf.libs folder.
CONTENTS = '''
        ret = [item for item in ret if 'mupdf-devel' not in item[1]]
        ret.append( (os.environ['INKPDF_LIBCXX'], to_dir) )
'''


def main() -> None:
    pymupdf, mupdf = map(Path, sys.argv[1:])
    setup = pymupdf / "setup.py"
    replace(setup, "\nimport pipcl\n", SHELL + ENVIRONMENT)
    start = "\nimport wrap.__main__\n"
    replace(mupdf / "scripts/mupdfwrap.py", start, SHELL + start)
    info = "        ret.append( (code.encode(), 'pymupdf/mupdf_info.py') )\n"
    replace(setup, info, info + CONTENTS)

    # Same integer sizes as on 64-bit Linux, which the generated code needs.
    replace(mupdf / "scripts/wrap/state.py",
            "self.linux = self.os_name == 'Linux'",
            "self.linux = self.os_name in ('Linux', 'Android')")
    # The Python module calls libmupdf directly. MuPDF only links it when the
    # folder starts with "shared-", but PyMuPDF puts the processor in front.
    replace(mupdf / "scripts/wrap/__main__.py",
            "if os.path.basename( build_dirs.dir_so).startswith( 'shared-'):",
            "if 'shared-' in os.path.basename( build_dirs.dir_so):")
    # The NDK's C++ library has its own name; "stdc++" is a stub there.
    replace(mupdf / "Makelists",
            "ZXINGCPP_LIBS += -lstdc++", "ZXINGCPP_LIBS += -lc++_shared")


if __name__ == "__main__":
    main()
