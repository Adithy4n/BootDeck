# Source checks: the skytool commands the scripts call exist, and the ripper options they pass exist.
. tests/lib.sh
main=skytool/src/main.rs
used=$(cat app/sky/*.sh tools/*.sh | grep -oE '"\$SKYTOOL" [a-z0-9-]+' | awk '{print $2}' | sort -u)
[ -n "$used" ] || die "no skytool calls found"
for c in $used; do
    grep -qE "\[\"$c\"| \"$c\" \| " $main && grep -q "\"$c\"" $main || die "skytool has no command $c"
done
grep -q 'export SKYTOOL=$lib/libskytool.so' app/sky/app.sh
grep -qF 'cp skytool-bin/skytool "$J/libskytool.so"' .github/workflows/build-app.yml
[ -z "$(find app/sky tools ramdisk loader tests skytool -name '*.py')" ] || die "Python is back"

# the app and the loader carry one version
app=$(sed -n 's/.*versionName = "\([0-9.]*\)".*/\1/p' app/build.gradle.kts)
[ "$app" = "$(sed -n 's/.*versionName = "\([0-9.]*\)".*/\1/p' kernelapp/build.gradle.kts)" ] || die "the kernel app has another version"
[ -n "$app" ] && grep -q "^#define BUILD[[:space:]]*\"v$app\"" loader/stub.c && grep -q "build=\${1:-v$app}" tools/flash_loader.sh || die "the app is $app, the loader or flash_loader.sh is not"

cmd=ripper/source/src/cmd/mod.rs
for o in aera strict aera-manifest aera-block-fd; do
    grep -q "pub(super) $(echo $o | tr - _):" $cmd || die "the ripper has no --$o"
done
for o in $( (grep -h 'libripper.so.*--aera' app/sky/app.sh | sed 's/.*libripper\.so"//'
             grep -hE 'let base = \[ripper|cmd\.extend' skytool/src/port.rs) |
           grep -oE '(^|[^A-Za-z0-9_])--[a-z][a-z-]*' | grep -oE -- '--.*' | sort -u); do
    grep -q "pub(super) $(echo ${o#--} | tr - _):" $cmd || die "a script passes $o to the ripper"
done
! grep -qE '^serde[[:space:]]*=|musl' ripper/source/Cargo.toml || die "ripper Cargo.toml"
! grep -q 'target_os = "windows"' ripper/source/src/cmd/extractor.rs || die "windows code is back"
# every script, workflow and folder knows the same phones as skytool
names=$(sed -n 's/^    device!("\([a-z0-9]*\)", [0-9]*),/\1/p' skytool/src/device.rs)
[ -n "$names" ] || die "no device table"
list=$(echo $names | tr ' ' '|')
for n in $names; do
    for f in loader.h stub.bin; do [ -f devices/$n/$f ] || die "devices/$n has no $f"; done
    grep -q "^## Facts: $n$" docs/PORTING.md || die "docs/PORTING.md has no facts for $n"
done
[ "$(ls -d devices/*/ | wc -l)" = "$(echo $names | wc -w)" ] || die "devices/ has a folder skytool does not know"
for w in all app loader skytool; do
    got=$(sed -n '/^  workflow_dispatch:/,/^permissions:/{/^      device:/,/default:/s/^          - //p}' .github/workflows/build-$w.yml)
    [ "$(echo $got)" = "all $(echo $names)" ] || die "build-$w.yml offers: $got"
done
# addresses of one phone belong in its folder
no grep -nE "sky\.h|pipa\.h|DEVICE_PIPA" loader/*.c loader/*.h
for f in $(grep -l "ro\.product\.device" tools/*.sh app/sky/*.sh magisk/recovery/update-binary); do
    grep -qF " in $list) ;; *)" "$f" || die "$f does not check for $list"
done
echo "wiring: ok"
