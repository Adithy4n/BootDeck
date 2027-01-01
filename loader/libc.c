/* SPDX-License-Identifier: GPL-2.0 */
/*
 * What the loader and libfdt need from libc. The MMU is off, so no access may
 * be unaligned; words are used where both sides allow it, for speed.
 */
#include <libfdt_env.h>

void *memmove(void *d, const void *s, size_t n)
{
	unsigned char *p = d;
	const unsigned char *q = s;
	int words = !(((uintptr_t)p ^ (uintptr_t)q) & 3);

	if (p <= q) {
		for (; n && (!words || ((uintptr_t)p & 3)); n--)
			*p++ = *q++;
		for (; n >= 4; n -= 4, p += 4, q += 4)
			*(uint32_t *)(void *)p = *(const uint32_t *)(const void *)q;
		while (n--)
			*p++ = *q++;
	} else {
		p += n;
		q += n;
		for (; n && (!words || ((uintptr_t)p & 3)); n--)
			*--p = *--q;
		for (; n >= 4; n -= 4) {
			p -= 4;
			q -= 4;
			*(uint32_t *)(void *)p = *(const uint32_t *)(const void *)q;
		}
		while (n--)
			*--p = *--q;
	}
	return d;
}

void *memcpy(void *d, const void *s, size_t n)
{
	return memmove(d, s, n);
}

void *memset(void *d, int c, size_t n)
{
	unsigned char *p = d;
	while (n--)
		*p++ = (unsigned char)c;
	return d;
}

int memcmp(const void *a, const void *b, size_t n)
{
	const unsigned char *p = a, *q = b;
	for (; n; n--, p++, q++)
		if (*p != *q)
			return *p - *q;
	return 0;
}

void *memchr(const void *s, int c, size_t n)
{
	const unsigned char *p = s;
	for (; n; n--, p++)
		if (*p == (unsigned char)c)
			return (void *)p;
	return 0;
}

size_t strnlen(const char *s, size_t max)
{
	size_t n = 0;
	while (n < max && s[n])
		n++;
	return n;
}

size_t strlen(const char *s)
{
	return strnlen(s, (size_t)-1);
}

char *strchr(const char *s, int c)
{
	for (;; s++) {
		if (*s == (char)c)
			return (char *)s;
		if (!*s)
			return 0;
	}
}

char *strrchr(const char *s, int c)
{
	const char *last = 0;
	for (;; s++) {
		if (*s == (char)c)
			last = s;
		if (!*s)
			return (char *)last;
	}
}

int strncmp(const char *a, const char *b, size_t n)
{
	for (; n; n--, a++, b++)
		if (*a != *b || !*a)
			return (unsigned char)*a - (unsigned char)*b;
	return 0;
}

int strcmp(const char *a, const char *b)
{
	return strncmp(a, b, (size_t)-1);
}

/* Only libfdt's overlay code uses it, which the loader does not include. */
unsigned long strtoul(const char *s, char **end, int base)
{
	(void)base;
	if (end)
		*end = (char *)s;
	return 0;
}
