Abandoned. From docs/flashing.md.

## Boot the test ROM once (NOT yet run on a phone)
First check that RAM survives a reboot (no flashing, run in Termux):

    su -c 'echo SKYTEST > /dev/pmsg0; reboot sky-once'
    # after it has booted again:
    su -c 'grep -a -o SKYTEST /sys/fs/pstore/pmsg-ramoops-0'

It must print SKYTEST. Then install the current loader with the app (Loader, Install loader, pick the stock boot.img) and use
"Boot test ROM once". Keep the stock boot.img on a PC: `fastboot flash boot stock_boot.img` undoes a bad loader.
/multiboot/once stays on cust after use and does nothing: only the RAM note counts, and the loader erases it.

