# 指令级插桩插件

## memwatch.c

在指定 PC 上打点，统计是否执行。

参照[插件编译方法](README.md)，将源文件和输出名换成 `memwatch`。

用法：`-plugin memwatch.so`

## regwatch.c

在指定 PC 上读寄存器（`x19`）和它指向的内存前 32 字节。

需要 `QEMU_PLUGIN_CB_R_REGS` 标志，回调签名是 `void (*)(unsigned int, void*)`，
用 `qemu_plugin_get_registers()` 拿到句柄，再用
`qemu_plugin_read_register(handle, GByteArray*)` 读值。

读内存用 `qemu_plugin_read_memory_vaddr(addr, GByteArray*, len)`。
