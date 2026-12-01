# Local Python build environment

Date: 2026-10-30

## Failure

An editable install in a newly created virtual environment with `--no-build-isolation` failed because the environment could not import `setuptools.build_meta`. Setuptools was installed in the user's Python site directory but not in the virtual environment.

## Fix

For the local smoke setup, expose the already-installed setuptools path to the build process, then install the project editable without downloading runtime dependencies. The documented fresh setup uses the normal pip build-isolation flow and installs the optional test extra.

## Verification

The installed `companion` entry point displayed help and provider inventory, then completed init/sweep/quest/export against the disposable fixture twice. The fixture contents were identical before and after.

