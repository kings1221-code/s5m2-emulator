# 在 QEMU 里验证固件改动

命令在仓库根目录执行。完成构建后先准备原厂基线。准备工具校验项目自带分片并还原 V3.7 更新包，生成 `work/nand/v37-rebuilt.raw` 和 `work/dec/all/06_compress_pr.bin`。也可以直接启动原厂界面，让启动器完成这一步。

```sh
python3 emulator/tools/prepare-runtime.py
./emulator/run.sh --camera-ui
```

首次设置应显示 `Please set the time zone`。完成首次设置后，在扳手分类的 `Card/File` 页面可以看到 `Double Card Slot Function`。退出这个实例，再用相同配置运行补丁版。两次运行可附加相同的 `--preview-rgb` 和 `--sd-image` 参数。 [原版时区页](img/s5m2-timezone-stock.png)

## 在原厂菜单验证机身电量

`--camera-ui` 默认模拟装有一块电池、不带手柄的机身。原厂 V3.7 报告五格电。用同一张卡分别启动下面两次，输入是归一化 ADC 计数，范围为 0–1023。测量真机端电压或剩余容量需要另外标定。

```sh
./emulator/run.sh --camera-ui --sd-image /path/to/v37-card.raw
S5M2_BATTERY_ADC=800 ./emulator/run.sh --camera-ui --sd-image /path/to/v37-card.raw
```

默认计数 840 在 SoC ADC2 上读为 840，UART5 副控制器的 ADC3 原始读数为 3100。V3.7 从 `0x4c` 回复读取大端 16 位数，再按 `floor(raw × 271 / 1000)` 换算。800 对应 2953，实测显示四格。研发时可直接检查两路外设的读数和空手柄通道。

```sh
python3 emulator/tests/body-battery.py
```

将原版 `S5m2_V37.bin` 放在卡根目录，从 Setup → Others → Firmware Version 进入 Firmware Update。用随库机身和同版本包复测，已在四格、五格两组看到 `Firmware version on the memory card is already installed.`，随后自动返回版本页。五格时也观察到 `File for firmware update cannot be found.`。该次完整读回卡上的包与原版相同。两类结果都只请求了更新文件的首个扇区。旧模型只有 SoC 端有电池读数，副控制器返回零，同一操作显示充电警告。

## 在两张原厂页面验证 NAND 资源补丁

示例修改上述 V3.7 重建镜像中特定偏移的等长 UTF-16LE 资源，并将结果写入单独文件。其他 NAND 布局需要重新定位资源。

```sh
python3 tools/patch_image.py work/nand/v37-rebuilt.raw work/nand/v37-menu.raw \
  --patch 0x74c77d8=510045004d005500200074006500730074003a0020007300650074002000740069006d00650020007a006f006e006500 \
  --patch 0x74bd51a=510045004d005500200054006500730074003a0020004300610072006400200053006c006f00740020004d0065006e007500
./emulator/run.sh --camera-ui --nand-raw work/nand/v37-menu.raw
```

首次提示应变为 `QEMU test: set time zone`。完成首次设置，进入 `Card/File` 后，原来的双卡槽菜单项应变为 `QEMU Test: Card Slot Menu`。这两处一处是启动提示，一处需要实际进入菜单，均可通过当前 LCD 输出验证。 [补丁时区页](img/s5m2-timezone-patched.png) · [补丁卡槽菜单](img/s5m2-card-menu-patched.png)

迁移验收使用同一组八色色条分别冷启动上述两张 NAND。QMP 取得的两张 960×640 首屏分别与随库的原版、补丁参考图逐像素一致，两次实际输出之间有 10,883 个像素不同。复测时使用项目首页的色条顺序与格式，再比较相同页面。

## 在客户机物理内存验证 RTOS 补丁

```sh
python3 emulator/tools/verify-rtos-patch.py
```

工具解包 `compress_pr`，把 `IM_RDMA_Init` 替换为 `IM_RDMA_Test`，重打包后启动单独的无窗口实例。它通过 QMP 在客户机物理内存读取对应字节才输出 `PASS`。本版本的默认字符串命中地址为 `0x41ec78a46`。原始解压镜像、修改镜像及新 LZ4 块默认保留在 `work/rtos-patch/`。用 `--old`、`--new` 指定另一对等长 ASCII 文本，或用 `--workdir` 分开保存实验。

要在带界面的配置里运行刚验证过的替换件，执行下列命令。新增功能的验收还需操作对应页面并记录其行为。

```sh
./emulator/run.sh --camera-ui --rtos-lz4 work/rtos-patch/patched.lz4
```

手工修改组件时，可以先执行 `rtos-lz4.py unpack`，在解压镜像的副本上操作，再用 `pack` 导出可供 `--rtos-lz4` 载入的块。下列命令复现同一诊断字符串的替换。

```sh
mkdir -p work/rtos-manual
python3 emulator/tools/rtos-lz4.py unpack work/dec/all/06_compress_pr.bin work/rtos-manual/base.bin
python3 tools/patch_image.py work/rtos-manual/base.bin work/rtos-manual/modified.bin \
  --string IM_RDMA_Init=IM_RDMA_Test
python3 emulator/tools/rtos-lz4.py pack work/rtos-manual/modified.bin work/rtos-manual/modified.lz4
./emulator/run.sh --camera-ui --rtos-lz4 work/rtos-manual/modified.lz4
```

## 获取运行状态、屏幕和固件日志

在第一个终端启动带本地 QMP 套接字的实例。这里单独保存串口输出，每次实验可更换日志和套接字名。Unix 套接字路径有长度限制，使用短路径可以避免长项目路径影响启动。

```sh
mkdir -p work/observe
S5M2_LOG="$PWD/work/observe/uart.log" ./emulator/run.sh --camera-ui \
  --qemu-args -monitor none -qmp "unix:/tmp/s5m2-ui-$UID.sock,server=on,wait=off"
```

第二个终端进入同一仓库。下面的命令读取 CPU 1 寄存器、V3.7 的应用与 OSD 状态字，同时保存当前 LCD 为 PPM。

```sh
python3 emulator/tools/observe-camera.py "/tmp/s5m2-ui-$UID.sock" \
  --cpu 1 --osd --screen work/observe/lcd.ppm
```

进入待机或回放后应可看到 `QEMU running, 4 CPUs`。已观测到正常应用状态 `0x5ac`，OSD 页号 `0x1001` 对应取景，`0x3001` 对应回放。macOS 可以用 `open work/observe/lcd.ppm` 查看截图。如果提示 QMP greeting 超时，先检查是否有另一个客户端占用同一连接，再连接正在运行的实例。

要观察影像管线，在第一个终端的启动命令前另设 `S5M2_FW_TRACE=isp S5M2_ISP_EXPERIMENTAL=1`，再读取固件跟踪。

```sh
python3 emulator/tools/observe-camera.py "/tmp/s5m2-ui-$UID.sock" \
  --isp-wait --isp-log work/observe/isp.log
```

`required`、`received`、`missing` 分别显示影像任务要求、已收到和仍缺的回调位。`isp.log` 来自原厂 IEFW 环形缓冲，核对事件先后时按固件消息内的时间排列。上述地址和字符串用于随库 V3.7 输入，运行观测覆盖模拟器中实际执行到的路径。
