# vendor-log with a fake test super
. tests/lib.sh
. tests/fake_phone.sh
go() { "$SKYTOOL" vendor-log $c/bin/imgtool "$@"; }
last_unmaps() { [ ! -e $c/calls ] || [ "$(tail -n 1 $c/calls)" = "unmap-image super" ] || die "super left mapped"; }

new_case
go >/dev/null
is $pol 'POLICYPERMISSIVE'; is $ctx "$CTX
$MISC"
go >/dev/null; [ "$(grep -o PERMISSIVE $pol | wc -l)" = 1 ] || die "patched twice"
go --undo >/dev/null
is $pol POLICY; is $ctx "$CTX"; [ ! -e $pol.sky_orig ]; [ ! -e $c/work ]
no go --undo

ODM=1 new_case
go > $t/out; grep -q odm_a $t/out; is $odmpol ODMPOLPERMISSIVE; is $pol POLICY
go --undo >/dev/null; is $odmpol ODMPOL

for kind in PLAT=bb BROKEN=1 TOOL_FAILS=1 DEVICE=other REAL=1; do
    export "$kind"; new_case; unset "${kind%=*}"
    stops STOP go
    case $out in *"could not unmount"*) die "$kind: could not unmount" ;; esac
    is $pol POLICY; [ ! -e $c/work ] || die "$kind: work left"; last_unmaps
done

new_case; BADMOUNT=1; export BADMOUNT; stops "I/O error" go; unset BADMOUNT; [ ! -e $c/work ]

# erofs odm: read by the checks, but a policy inside it is never written
EROFSODM=1; export EROFSODM
new_case; go > $t/out; grep -q vendor_a $t/out
ODM=1 new_case; stops "odm_a is not writable ext4" go
is $odmpol ODMPOL; is $pol POLICY; is $ctx "$CTX"; [ ! -e $c/work ]
# --label-only: enforcing boot, erofs odm and no magiskpolicy needed
ODM=1 TOOL_FAILS=1 new_case
go --label-only >/dev/null
is $ctx "$CTX
$MISC"
is $pol POLICY; is $odmpol ODMPOL; [ ! -e $c/work ]
go --label-only --undo >/dev/null; is $ctx "$CTX"
unset EROFSODM
REAL=1 new_case; stops REAL go --label-only; is $ctx "$CTX"
echo "vendor log: ok"
