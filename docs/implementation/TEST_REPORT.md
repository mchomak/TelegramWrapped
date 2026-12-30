# Test report - Stage 02B

## Analytics pytest

Exact PowerShell command run after the latest code changes:

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -c "import sys, glob; sys.path.append(r'vendor/.audit-telelens-venv/Lib/site-packages'); import pytest; raise SystemExit(pytest.main(glob.glob('tests/test_analytics_*.py') + ['-q', '--tb=short']))"
```

Result: **94 passed**. These are project analytics tests, not upstream TeleLens/TelAnalysis suites.

## Full project pytest

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -c "import sys; sys.path.append(r'vendor/.audit-telelens-venv/Lib/site-packages'); import pytest, numpy, av; print('pytest', pytest.__version__, 'numpy', numpy.__version__, 'av', av.__version__); raise SystemExit(pytest.main(['tests', '-q', '--tb=short']))"
```

Result: **137 passed, 1 skipped, 4 passing subtests**. Environment printed: pytest 9.2.0, numpy 2.4.6, av 18.1.1.

## Project unittest

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

Result: **118 tests, 1 skipped, OK**.

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_analytics_*.py' -q
```

Result: **74 analytics tests, OK**. This runner collects `unittest.TestCase`; use pytest for pytest-style functions.

## Scope limits

The test files reference all 110 active metric IDs, and the latest analytics pytest run is green. This does not prove every formula branch or edge case independently. Deferred-level registry checks are not algorithm tests. The latest benchmark snapshot is recorded separately; performance results do not constitute formula verification.
