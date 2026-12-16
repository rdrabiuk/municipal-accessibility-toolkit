# Install and verify the offline checkout

Start with a checkout of the repository and a working Python installation
that includes the standard library and `venv`. No package downloads are needed.
The application runs from the checkout. There is no package installation step.

## Compatibility

| Environment | Status for the full offline demo |
| --- | --- |
| CPython 3.13.18, macOS 27.2.1, Apple Silicon, tested local filesystem | Verified with a fresh virtual environment |
| CPython 3.13.18, GitHub-hosted Linux x86-64 (ubuntu26) | Verified configuration, 209 tests and demo |
| CPython 3.13.17, GitHub-hosted macOS 26.7.3 arm64 (macos26) | Verified configuration, 209 tests and demo |
| Other combinations of interpreter, OS, architecture or filesystem | Unverified. Similar capabilities alone do not establish compatibility. |

The [hosted verification run](https://github.com/rdrabiuk/municipal-accessibility-toolkit/actions/runs/49893317585)
records these specific environments. Runner images and Python patch versions can change.

| Environment | Limitations |
| --- | --- |
| Non-POSIX systems, including native Windows Python | Unsupported for checkpoint storage and publication by the current platform checks |
| Storage missing required filesystem operations | Unsupported for durable publication and resume |

Use a trusted, writable local checkout. The full demo requires descriptor-relative
directory operations, no-follow opens, exclusive creation, same-directory hard
links, atomic replacement, and file and directory synchronization. Do not assume
equivalent behavior on network or cloud-synchronized drives. Validation alone
requires no output writes. Platform-specific tests may skip on other systems.

## First run

From the repository root in a POSIX shell, check the interpreter and create a
new environment. Use a fresh checkout if `.venv` already exists and you want
to reproduce this setup from scratch.

```sh
python3.13 --version
python3.13 -m venv --without-pip .venv
. .venv/bin/activate
python --version
python municipal_crawler.py --config configs/example.json --validate-only
python examples/offline_demo.py
python -B -m unittest discover -s tests
```

Expect matching Python 3.13 versions, a valid configuration for Town of Alder Brook, a verified
inventory directory and a final test result of `OK`. No change to `PYTHONPATH`
is necessary. In a later shell, repeat only the activation line before running
commands. Close the shell to leave the environment.

For an additional check excluding site packages and user-specific Python
settings, run the suite with an explicit discovery root.

```sh
python -ISB -m unittest discover -s tests -t .
```

If the shell cannot find Python, locate the verified interpreter before
continuing. If the demo fails, follow the [demo troubleshooting guide](offline-demo.md).
The CLI refuses execution without `--validate-only`.

## Dependency boundary

The generalized application, demo and tests use the Python standard library.
The historical browser prototype used Playwright and Chromium. Its source
and dependencies are excluded. No live operational crawling is authorized.
