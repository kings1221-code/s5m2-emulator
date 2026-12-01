# QEMU 诊断插件

从仓库根目录执行。先用 `./emulator/build.sh` 准备与模拟器相同版本的 QEMU 插件头文件。下面的 macOS 示例编译并实际加载区间跟踪插件。把 `tbwatch` 换为其他源码名即可编译对应的插件。

```sh
mkdir -p work/plugins
cc -shared -fPIC -O2 -undefined dynamic_lookup \
  -Iwork/qemu-s5m2/qemu-9.2.4/include/qemu \
  emulator/plugins/tbwatch.c -o work/plugins/tbwatch.so $(pkg-config --cflags --libs glib-2.0)
./emulator/run.sh --smoke --qemu-args \
  -plugin "$PWD/work/plugins/tbwatch.so,lo=0x403880000,hi=0x403881000"
```

应能看到命中的 `TB` 地址和 `S5M2 MACHINE BOOT OK`。Linux 的共享对象编译命令去掉 `-undefined dynamic_lookup`。使用 `QEMU_SOURCE` 自定义构建时，将头文件路径替换为对应源码目录下的 `include/qemu`。

## 清单

| 文件 | 作用 |
|---|---|
| `tbwatch.c` | 跟踪指定虚拟地址区间的翻译块执行，打印 CPU 编号、地址、块内指令数。 |
| `memwatch.c`、`regwatch.c`、`probe2.c` | 指令命中和寄存器观测探针，入口与参数在各源文件中。 |
| `hist.c` | TB 环形缓冲；执行到 `WATCH_PC` 时 dump 最近 48 个 TB |
| `hot.c` | CPU1 的 TB 地址直方图（结束时输出 top 30） |
| `trace.c` | 记录 CPU1 前 N 个 TB |
| `ktrace.c` | 从内核入口 `0x10F938020` 开始记录 |
| `callers.c` | 记录进入某 TB 时的 `x30`/`x0`/`sp` + 最近历史 |
| `multi.c` | 多点采样 `x30`/`sp` 和 `[sp+0x10]` |
| `tbreg.c` | 进入指定 TB 时读取 `x0`、`x1`、`x29`、`x30`、`sp`、`pc`，并打印最近 12 个 TB |
| `cond.c` | 条件断点：只在 `x30 == 0` 时输出 |
| `svc.c` | **T-Kernel 系统调用追踪**：在 `0x10F95A784`（`blr x16`）记录 `x16` 目标与 `x0..x3`，只在参数变化时输出 |
| `mmiohot.c` | 按物理地址统计 RTOS 的 MMIO 访问次数，定期输出 top 24 |
| `ramw.c` | 按 1 MiB 物理页统计 RTOS 的 RAM 写次数 |
| `tbset.c` | 记录 RTOS 执行过的**唯一** TB 地址集合 |

## 跟踪经验

1. **`WATCH_PC` 必须写**虚拟地址**（VA）**，不是物理地址。
   RTOS 的 VA→PA 是 `PA = VA + 0x3_00000000`。
   写成 PA 会一条记录都没有。

2. **按 TB 地址下断点时要做包含判断**：`qemu_plugin_tb_vaddr(tb)`
   往往不等于你想观察的指令地址（TB 可能从更早的指令开始）。
   要用 `va <= target < va + n_insns*4` 判断，否则一条都命中不了。
   精确到单条指令时用 `qemu_plugin_register_vcpu_insn_exec_cb`
   （`svc.c` 就是这么拿到 `blr x16` 的目标的）。

3. 读取寄存器时，注册执行回调要声明 `QEMU_PLUGIN_CB_R_REGS`。需要精确到一条指令时可参照 [regwatch.c](regwatch.c) 注册指令级回调。QEMU 9.2.4 会把读出的字节追加到 `GByteArray`。连续采样多个寄存器时，每次读取前先清空缓冲区，再按返回的长度取值。

## 参考

固件启动时序、缓冲区和观测方法见[开发经验](../../docs/development-notes.md)。
