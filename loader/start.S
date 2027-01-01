/* Keeps x0-x3 (device tree and boot args) for the kernel. */
.section .text.start, "ax"
.global _start
_start:
	adr	x9, _stack_top
	mov	sp, x9
	stp	x0, x1, [sp, #-32]!
	stp	x2, x3, [sp, #16]
	bl	stub_main
	ldp	x2, x3, [sp, #16]
	ldp	x0, x1, [sp], #32
	b	.		/* offset 28: skytool patch-boot points this at the kernel */
