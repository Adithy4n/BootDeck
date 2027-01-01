SECTIONS {
	. = 0;
	.text : { KEEP(*(.text.start)) *(.text*) *(.rodata*) . = ALIGN(16); }
	_stack_top = . + 0x2000;
	/DISCARD/ : { *(.comment) *(.note*) *(.eh_frame) *(.llvm_addrsig) }
}
