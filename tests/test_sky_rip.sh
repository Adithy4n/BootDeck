# sky-rip must stop on a bad OTA before it touches anything. Only fake phone commands run.
. tests/lib.sh
fx skyrip
mkdir $t/bin $t/work
printf '#!/bin/sh\necho "${DEVICE:-sky}"\n' > $t/bin/getprop
printf '#!/bin/sh\necho "$*" >> %s/calls\n' $t > $t/bin/imgtool
chmod +x $t/bin/*
export SKY_HERE=$root/tools PATH=$t/bin:$PATH
run() { "$SKYTOOL" sky-rip "$t/skyrip/$1" $t/work /nonexistent/ripper $t/bin/imgtool; }
DEVICE=other stops "this phone is not sky" run unknown.zip
stops "does not know: mi_ext" run unknown.zip
stops "not a payload.bin" run notpayload.zip
stops "not a full OTA" run nosystem.zip
[ ! -e $t/calls ] || die "imgtool ran: $(cat $t/calls)"
[ -z "$(ls $t/work)" ] || die "files were written"
echo "sky rip: ok"
