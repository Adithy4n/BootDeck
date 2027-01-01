#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "cfg.h"
static int p(const char *s, struct cfg *c){ return cfg_parse(s, strlen(s), c); }
int main(void){
    static char buf[4096]; struct cfg c;
    FILE *f = fopen("config/boot.cfg","r"); size_t n = fread(buf,1,sizeof buf,f); fclose(f);
    assert(!cfg_parse(buf,n,&c) && c.n==2 && c.def==0 && c.timeout==5 && c.e[1].files);
    assert(p("", &c) < 0);
    assert(p("default x\nentry y\n type slot\n", &c) < 0);
    assert(p("default t\nentry t\n type files\n boot /b\n", &c) < 0);
    assert(p("default t\nentry t\n bogus 1\n", &c) < 0);
    assert(!p("default t\nmenu direct\ntimeout 0\nentry t\n type slot\n sum_kernel 1aF0\n", &c));
    assert(c.direct && !c.timeout && c.e[0].has == 1 && c.e[0].sum[0] == 0x1af0);
    assert(p("default t\nmenu maybe\nentry t\n type slot\n", &c) < 0);
    assert(p("default t\nentry t\n sum_ramdisk 123456789\n", &c) < 0);
    assert(p("default t\nentry t\n sum_ramdisk xyz\n", &c) < 0);
    puts("cfg: ok");
}
