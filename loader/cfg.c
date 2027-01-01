/* Freestanding: no libc. */
#include "cfg.h"
static int eq(const char *a, const char *b){ while(*a && *a==*b){a++;b++;} return *a==*b; }
static void copy(char *d, const char *s){ while((*d++=*s++)); }
static int hex(const char *s, unsigned *v){
    int n = 0; *v = 0;
    for (; *s; s++, n++) {
        char k = *s; unsigned d;
        if (k >= '0' && k <= '9') d = k - '0';
        else if (k >= 'a' && k <= 'f') d = k - 'a' + 10;
        else if (k >= 'A' && k <= 'F') d = k - 'A' + 10;
        else return -1;
        *v = *v << 4 | d;
    }
    return n && n <= 8 ? 0 : -1;
}
static int put_sum(struct entry *e, int i, const char *s){ e->has |= 1 << i; return hex(s, &e->sum[i]); }

int cfg_parse(const char *s, unsigned long len, struct cfg *c)
{
    char def[CFG_STR] = "";
    unsigned long i = 0;
    struct entry *e = 0;
    for (unsigned long k = 0; k < sizeof *c; k++) ((char *)c)[k] = 0;
    while (i < len) {
        char w[2][CFG_STR] = {"", ""};
        int word = 0, n = 0;
        for (; i < len && s[i] != '\n'; i++) {
            char ch = s[i];
            if (ch == '#') { while (i < len && s[i] != '\n') i++; break; }
            if (ch == ' ' || ch == '\t' || ch == '\r') { if (n) { word++; n = 0; } continue; }
            if (word > 1 || n >= CFG_STR - 1) return -1;
            w[word][n++] = ch; w[word][n] = 0;
        }
        i++;
        if (!w[0][0]) continue;
        if (!w[1][0]) return -1;
        if (eq(w[0], "default")) copy(def, w[1]);
        else if (eq(w[0], "timeout")) {
            int t = 0;
            for (char *p = w[1]; *p; p++) { if (*p < '0' || *p > '9' || t > 99) return -1; t = t*10 + *p-'0'; }
            c->timeout = t;
        } else if (eq(w[0], "menu")) {
            if (eq(w[1], "direct")) c->direct = 1; else if (eq(w[1], "ask")) c->direct = 0; else return -1;
        } else if (eq(w[0], "entry")) {
            if (c->n == CFG_MAX) return -1;
            e = &c->e[c->n++]; copy(e->name, w[1]);
        } else if (!e) return -1;
        else if (eq(w[0], "type")) {
            if (eq(w[1], "files")) e->files = 1; else if (!eq(w[1], "slot")) return -1;
        }
        else if (eq(w[0], "boot")) copy(e->boot, w[1]);
        else if (eq(w[0], "vendor_boot")) copy(e->vendor_boot, w[1]);
        else if (eq(w[0], "dtbo")) copy(e->dtbo, w[1]);
        else if (eq(w[0], "image_set")) {
            copy(e->image_set, w[1]);
            for (char *p = e->image_set; *p; p++) if (*p == '_') *p = ' ';
        }
        else if (eq(w[0], "dtb")) copy(e->dtb, w[1]);
        else if (eq(w[0], "sum_dtb")) { if (hex(w[1], &e->sum_dtb)) return -1; e->has_sum_dtb = 1; }
        else if (eq(w[0], "drop")) copy(e->drop, w[1]);
        else if (eq(w[0], "sum_drop")) { if (hex(w[1], &e->sum_drop)) return -1; e->has_sum_drop = 1; }
        else if (eq(w[0], "sum_kernel")) { if (put_sum(e, 0, w[1])) return -1; }
        else if (eq(w[0], "sum_vramdisk")) { if (put_sum(e, 1, w[1])) return -1; }
        else if (eq(w[0], "sum_ramdisk")) { if (put_sum(e, 2, w[1])) return -1; }
        else return -1;
    }
    c->def = -1;
    for (int k = 0; k < c->n; k++) {
        e = &c->e[k];
        if (e->files && !(e->boot[0] && e->vendor_boot[0] && e->dtbo[0] && e->image_set[0])) return -1;
        if (eq(e->name, def)) c->def = k;
    }
    return c->def < 0 ? -1 : 0;
}
