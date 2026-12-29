#!/usr/bin/env bash
# Compiles PyMuPDF for Android phones (arm64), because nobody publishes it.
#
#   tools/build_engine.sh fetch    download the three big files; run it again
#                                  after a broken connection, it continues
#   tools/build_engine.sh build    compile; loads a few smaller pieces itself
#
# The result goes to android-app/engine/. The next Gradle build then includes
# the engine (see app/engine.gradle). Needs uv, unzip and a C compiler.
# GitHub runs the same script: .github/workflows/android.yml.
# INKPDF_ABI=x86_64 builds it for virtual phones on Intel computers instead.
set -euo pipefail

abi=${INKPDF_ABI:-arm64_v8a}
case $abi in
    arm64_v8a) triplet=aarch64-linux-android ;;
    x86_64) triplet=x86_64-linux-android ;;
    *) echo "Unknown INKPDF_ABI $abi" >&2; exit 2 ;;
esac

app=$(cd "$(dirname "$0")/.." && pwd)
work=${INKPDF_ENGINE_WORK:-${XDG_CACHE_HOME:-$HOME/.cache}/inkpdf-engine}

# The version the desktop app is tested with.
pymupdf=2.1
pymupdf_sha=9ac95f98016e83eafb8f1d786396f9c60e400d559590596e5b2df9eb6384948b
source=$work/pymupdf-$pymupdf.tar.gz

# The MuPDF that PyMuPDF asks for in its setup.py.
mupdf=1.28.6
mupdf_sha=dc85000640a45d90ca9b77b061f6ca67cce0c4d4fbecf8819647baf573eef101
mupdf_source=$work/mupdf-$mupdf-source.tar.gz

# Python 3.13's own Android build asks for exactly this NDK.
ndk_zip=$work/android-ndk-r27d-linux.zip
ndk_size=663956036
sdk=$work/sdk
if [ -e "${ANDROID_HOME:-}/ndk/27.3.13750724/package.xml" ]; then
    sdk=$ANDROID_HOME                   # already installed, as on GitHub
fi
ndk=$sdk/ndk/27.3.13750724

verified() {    # sha256 file
    echo "$1  $2" | sha256sum -c --status 2>/dev/null
}

download() {    # sha256 file url
    curl -fL --retry 20 --retry-delay 5 -C - -o "$2" "$3"
    if ! verified "$1" "$2"; then
        rm -f "$2"
        echo "That was not the expected file. Please run this again." >&2
        exit 1
    fi
}

fetch() {
    mkdir -p "$work"
    if ! [ -e "$ndk/package.xml" ] &&
        [ "$(stat -c %s "$ndk_zip" 2>/dev/null)" != "$ndk_size" ]; then
        echo "Android NDK r27d, 664 MB"
        curl -fL --retry 20 --retry-delay 5 -C - -o "$ndk_zip" \
            https://dl.google.com/android/repository/android-ndk-r27d-linux.zip
    fi
    if ! verified "$pymupdf_sha" "$source"; then
        echo "PyMuPDF $pymupdf source, 89 MB"
        download "$pymupdf_sha" "$source" "$(
            curl -fsSL "https://pypi.org/pypi/pymupdf/$pymupdf/json" |
                grep -o 'https://[^"]*\.tar\.gz' | head -1)"
    fi
    if ! verified "$mupdf_sha" "$mupdf_source"; then
        echo "MuPDF $mupdf source, 69 MB"
        download "$mupdf_sha" "$mupdf_source" \
            "https://github.com/ArtifexSoftware/mupdf-downloads/releases/download/$mupdf/$(basename "$mupdf_source")"
    fi
    echo "Everything big is here: $work"
}

build() {
    fetch
    if ! [ -e "$ndk/package.xml" ]; then
        rm -rf "$work/unpack" "$ndk"
        mkdir -p "$work/unpack" "$(dirname "$ndk")"
        unzip -q "$ndk_zip" -d "$work/unpack"
        mv "$work"/unpack/android-ndk-* "$ndk"
        touch "$ndk/package.xml"        # tells Python's scripts it is installed
    fi
    rm -rf "$work/source" "$work/mupdf" "$work/wheels"
    mkdir -p "$work/source" "$work/mupdf" "$app/engine"
    tar -xf "$source" -C "$work/source" --strip-components=1
    tar -xf "$mupdf_source" -C "$work/mupdf" --strip-components=1
    python3 "$app/tools/patch_pymupdf.py" "$work/source" "$work/mupdf"

    # The build asks python-config for flags and would get this computer's.
    cat > "$work/python-config" <<'SCRIPT'
#!/bin/sh
case $1 in
    --includes) echo "-I$PYO3_CROSS_LIB_DIR/../include/python3.13" ;;
    --ldflags) echo "-L$PYO3_CROSS_LIB_DIR -lpython3.13" ;;
esac
SCRIPT
    chmod +x "$work/python-config"
    libcxx=$(echo "$ndk"/toolchains/llvm/prebuilt/*/sysroot/usr/lib/$triplet/libc++_shared.so)

    # No Tesseract: it would add its language data, and OCR is desktop-only.
    export ANDROID_HOME=$sdk
    export CIBW_PLATFORM=android CIBW_ARCHS=$abi CIBW_BUILD='cp313-*' CIBW_TEST_SKIP='*'
    export CIBW_REPAIR_WHEEL_COMMAND='cp {wheel} {dest_dir}'
    export CIBW_ENVIRONMENT="ANDROID_API_LEVEL=26 PYMUPDF_SETUP_MUPDF_TESSERACT=0
        PYMUPDF_SETUP_PY_LIMITED_API=0 PYMUPDF_SETUP_MUPDF_BUILD=$work/mupdf
        PIPCL_PYTHON_CONFIG=$work/python-config INKPDF_LIBCXX=$libcxx"
    (cd "$work/source" && uvx cibuildwheel@4.4.0 --output-dir "$work/wheels" .)

    rm -f "$app"/engine/*.whl
    cp "$work"/wheels/*android*"$abi".whl "$app/engine/"
    ls -lh "$app/engine"
}

case ${1:-} in
    fetch) fetch ;;
    build) build ;;
    *) sed -n '2,12s/^# \{0,1\}//p' "$0"; exit 2 ;;
esac
