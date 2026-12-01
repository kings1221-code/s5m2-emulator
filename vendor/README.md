# QEMU 构建输入

首次运行 `./emulator/build.sh` 会用 SHA-256 校验本目录的四个源码包，再解压到 `work/qemu-s5m2/qemu-9.2.4/`。子项目的 Meson 配置由 QEMU 自带的 `subprojects/packagefiles/` 提供。配置和编译都使用本地文件。宿主需先具备 C/Objective-C 工具链、Python、Ninja、pkg-config、GLib、Pixman、libfdt 和 libjpeg-turbo，操作步骤见[项目文档](../README.md)。

| 源码归档 | 上游提交 | 版本与许可文件 |
| --- | --- | --- |
| `qemu-9.2.4.tar.gz` | `b2995afed254e4804611df52210067a4d5dbdf0b` | QEMU 9.2.4，见归档中的 `LICENSE`、`COPYING`、`COPYING.LIB` 与各源文件。[上游项目](https://gitlab.com/qemu-project/qemu) |
| `berkeley-softfloat-3.tar.gz` | `b64af41c3276f97f0e181920400ee056b9c88037` | 由 QEMU 同名 wrap 固定，见 `COPYING.txt`。[上游项目](https://gitlab.com/qemu-project/berkeley-softfloat-3) |
| `berkeley-testfloat-3.tar.gz` | `e7af9751d9f9fd3b47911f51a5cfd08af256a9ab` | 由 QEMU 同名 wrap 固定，见 `COPYING.txt`。[上游项目](https://gitlab.com/qemu-project/berkeley-testfloat-3) |
| `keycodemapdb.tar.gz` | `f5772a62ec52591ff6870b7e8ef32482371f22c6` | 由 QEMU 同名 wrap 固定，见 `LICENSE.BSD` 与 `LICENSE.GPL2`。[上游项目](https://gitlab.com/qemu-project/keycodemapdb) |

四个归档都保留上游源码、许可证和标记提交 ID 的 tar 扩展头。三个子项目从固定提交执行 `git archive` 生成。[SHA-256 清单](SHA256SUMS)记录本仓库实际使用的文件。

板级改动保存在 `emulator/qemu/`。每次构建时脚本会把变化的文件复制到解压树中的 `hw/arm/` 并注册到 Meson，同时应用板级 SMC 回调补丁。开发时直接编辑仓库里的板级源码，重新执行构建即可。自备 QEMU 树时将 `QEMU_SOURCE` 设成其绝对路径，并准备好上述版本和 Meson 子项目。用 `BUILD_DIR` 可指定单独的构建目录，启动对应的可执行文件时设置 `QEMU`。
