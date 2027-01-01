Static ARM64 erofs-utils 1.9.1 with lz4 1.10.0. Built with aarch64-linux-gnu-gcc.
Tested under qemu on a PC only, NOT on the phone. SELinux labels and file
capabilities after a rebuild are NOT tested.
Source: github.com/erofs/erofs-utils (v1.9.1), github.com/lz4/lz4 (v1.10.0).

On the phone, as root (su). Unzip into /data/local/tmp. Work only on a COPY.
  cd /data/local/tmp/erofs && chmod 755 *.erofs
  ./dump.erofs -s ../vendor.img                  # note compression and features
  ./fsck.erofs --extract=v --xattrs --preserve ../vendor.img
  (edit the fstab inside v/)
  ./mkfs.erofs -zlz4hc ../vendor_patched.img v
Before using it, compare `ls -lZR` of the old and new image contents.
