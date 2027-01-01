"""Every option the scripts pass to the ripper exists in its source. No Rust needed."""
import pathlib, re

root = pathlib.Path(__file__).parent.parent
cmd = (root / "ripper/source/src/cmd/mod.rs").read_text().split("#[cfg(test)]")[0]
long_names, short_names = set(), set()
for attr, field in re.findall(r"#\[clap\(((?:[^\]])*?)\)\]\s*(?:#\[[^\]]*\]\s*)*pub\(super\) (\w+):", cmd):
    words = [w.strip() for w in attr.split(",")]
    if "long" in words:
        long_names.add("--" + field.replace("_", "-"))
    if "short" in words or any(w.startswith("short =") for w in words):
        m = re.search(r"short = '(\w)'", attr)
        short_names.add("-" + (m.group(1) if m else field[0]))
known = long_names | short_names
assert {"--aera", "--strict", "-t", "-o", "-p"} <= known, known

def used(text):
    return set(re.findall(r"(?<![\w-])(--?[a-z][a-z-]*)", text))

lines = (root / "app/sky/app.sh").read_text().splitlines()
calls = [l for l in lines if "libripper.so" in l and "--aera" in l]
assert calls, "app.sh no longer calls the ripper"
found = [l for l in (root / "skytool/src/port.rs").read_text().splitlines()
         if re.search(r"let base = \[ripper|&base\[\.\.\]|cmd\.extend|cmd\.push", l)]
assert len(found) >= 3, found
calls += found
for line in calls:
    args = used(line.split("libripper.so\"")[-1])
    assert args <= known, (args - known, line)

toml = (root / "ripper/source/Cargo.toml").read_text()
assert not re.search(r"^serde\s*=", toml, re.M) and "musl" not in toml
for f in ("ripper/source/Cargo.lock", "skytool/Cargo.lock"):
    block = (root / f).read_text().split('name = "otaripper"')[1].split("[[package]]")[0]
    assert '"serde",' not in block and '"serde_json",' in block, f
assert 'target_os = "windows"' not in (root / "ripper/source/src/cmd/extractor.rs").read_text()
print("ripper args: ok")
