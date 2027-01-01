# Build
Copy this folder into an AOSP tree matching your Android version, then `m imgtool`.
# First test (back up first)
    head -c 64M /dev/urandom > /data/local/tmp/t.bin
    ./imgtool write test64 /data/local/tmp/t.bin
    # reboot normally
    ./imgtool verify test64 /data/local/tmp/t.bin    # must print OK
    ./imgtool delete test64
If denied, check `dmesg | grep avc` and allow the rule with magiskpolicy.
