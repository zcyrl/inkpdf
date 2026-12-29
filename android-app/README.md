# InkPDF for Android

The phone edition runs the desktop app's own Python code (`inkipdf/`), so
writing, annotations, undo, saving and search behave the same. Kotlin draws the
screen and passes on touches and the keyboard.

| Part | Where |
| --- | --- |
| Phone version of the desktop window, stand-ins for Qt | `inkipdf/mobile/` |
| Screen, touch, keyboard, files | `app/src/main/java/com/inkpdf/android/` |
| Python bridge (Chaquopy) | `app/src/engine/`, `app/engine.gradle` |
| Toolbar icons, generated from `inkipdf/icons.py` | `tools/export_icons.py` |

The two halves exchange JSON messages. `inkipdf/mobile/app.py` receives them in
its `_get_…` methods; `InkApp.receive` handles the answers.

## Building

    tools/build_engine.sh fetch     # about 820 MB, continues where it stopped
    tools/build_engine.sh build     # compiles PyMuPDF for Android
    ./gradlew installDebug          # with the phone plugged in

Gradle needs a Python 3.13; if `python3.13` is not on the path, name it in
`INKPDF_PYTHON`. Without the engine the app still builds, but only shows a
message.

GitHub does all of this on every push that touches the app, see
`.github/workflows/android.yml`. The finished app is attached to the run as
`inkpdf-android` for five days. It is signed with a throwaway key, so sign it
with your own before installing it over an earlier version.

## Tests

    python -m pytest tests/test_mobile.py tests/test_android_contract.py
    cd android-app && ./gradlew testDebugUnitTest

The first drives the phone's logic without PyQt6. The second checks that Kotlin
and Python use the same message names.

`python android-app/tools/try_app.py <apk> <folder> [part ...]` uses the built app
on a phone or emulator, looks into the PDFs it saves and leaves screenshots.
GitHub runs all of its parts on Android 8 to 16 after each build.

## Different from the desktop

- OCR is missing: Tesseract is not available on the phone.
- A PDF opened from another app is edited in a private copy, which is written
  back when you save. If Android refuses, use *Save a copy…*.
