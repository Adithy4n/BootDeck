"""Every skytool command the app's scripts call exists in skytool, and app.sh sets SKYTOOL."""
import pathlib, re

root = pathlib.Path(__file__).parent.parent
main = (root / "skytool/src/main.rs").read_text()
have = set(re.findall(r'\[\s*"([a-z0-9-]+)"', main))
used = {}
for f in (root / "app/sky").glob("*.sh"):
    for cmd in re.findall(r'"\$(?:SKYTOOL|\{SKYTOOL:-skytool\})" ([a-z0-9-]+)', f.read_text()):
        used.setdefault(cmd, f.name)
assert used and set(used) <= have, {c: f for c, f in used.items() if c not in have}
assert "export SKYTOOL=$lib/libskytool.so" in (root / "app/sky/app.sh").read_text()
ci = (root / ".github/workflows/build-app.yml").read_text()
assert 'cp skytool-bin/skytool "$J/libskytool.so"' in ci
print("skytool wiring: ok (%d commands)" % len(used))
