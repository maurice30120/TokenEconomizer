"""Path categories shared by Code Memory benchmark diagnostics."""


def category(path, symbol):
    if not path or not symbol:
        return "unknown"
    *dirs, name = path.lower().replace("\\", "/").split("/")
    if (set(dirs) & {"test", "tests", "testing", "spec", "specs", "__tests__"}
            or name in {"tests.py", "test.py", "conftest.py"} or name.startswith("test_")
            or name.endswith(("_test.py", "_tests.py")) or ".test." in name or ".spec." in name):
        return "test"
    return "production"
