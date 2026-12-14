"""Write the scripted #49 diagnostic as fixture JSON to stdout."""
import json


def read(name, size, comment_size):
    start = f"def {name}():\n    return '"
    end = "'\n"
    return {"path": name + ".py", "content": start + "x" * (size - len(start + end)) + end,
            "comment": "y" * comment_size}


cases = {
    "comment evicts code": [read("early", 14309, 2407)],
    "between caps": [read("middle", 12000, 5000)],
    "duplicate contexts": [read("left", 7000, 3000), read("right", 7000, 3000)],
    "code alone overflows": [read("huge", 17000, 20)],
    "long comment": [read("short", 100, 20000)],
}
print(json.dumps({"cycles": [
    {"name": name, "sessions": [{"id": f"s{i}", "reads": reads}]}
    for i, (name, reads) in enumerate(cases.items())]}))
