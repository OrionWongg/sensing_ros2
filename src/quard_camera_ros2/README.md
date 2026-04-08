# quard_camera_ros2

基于 ROS2 的 SENSING GMSL2 多路相机驱动包，运行于 **NVIDIA Jetson AGX Orin**（JetPack 6.2 / L4T R36.4.3）。

通过读取 `cameras.yaml` 配置文件，动态选择启动哪几路相机，将每路相机的视频流封装为 `sensor_msgs/Image` 话题发布。

---

## 硬件环境

| 项目 | 说明 |
|------|------|
| 平台 | NVIDIA Jetson AGX Orin |
| 操作系统 | Ubuntu 22.04 + JetPack 6.2（L4T R36.4.3） |
| 序列化器/反序列化器 | Maxim MAX9295 / MAX9296 |
| 相机接口 | GMSL2，最多同时接入 8 路 |
| 像素格式 | UYVY 4:2:2（由 v4l2 驱动输出） |
| v4l2 设备 | `/dev/video0` ~ `/dev/video7` |

---

## 目录结构

```
quard_camera/                        ← 项目根目录
├── ko/                              ← 内核模块（.ko 文件）
│   ├── max9295.ko
│   ├── max9296.ko
│   ├── sgx-yuv-gmsl2.ko
│   ├── tegra-camera.ko
│   └── nvhost-nvcsi-t194.ko
├── quick_bring_up_auto.sh           ← 一键加载驱动 + 初始化相机寄存器
├── Readme.md                        ← 原始硬件驱动说明
└── ros2_ws/                         ← ROS2 工作空间
    └── src/
        └── quard_camera_ros2/
            ├── package.xml
            ├── setup.py
            ├── config/
            │   └── cameras.yaml     ← 相机配置（选择启动哪几路）
            ├── launch/
            │   └── cameras.launch.py
            └── quard_camera_ros2/
                └── multi_camera_node.py
```

---

## 完整启动流程

### 第一步：加载内核驱动 + 初始化相机

每次**重启系统后**，或**首次使用前**，必须先运行此脚本，否则 `/dev/videoN` 设备不存在或相机寄存器处于未初始化状态。

```bash
cd ~/quard_camera
./quick_bring_up_auto.sh
```

脚本执行的操作：
1. `insmod max9295.ko` — 加载 GMSL2 序列化器驱动
2. `insmod max9296.ko` — 加载 GMSL2 反序列化器驱动
3. `insmod sgx-yuv-gmsl2.ko` — 加载 SENSING YUV 相机驱动
4. `v4l2-ctl -d /dev/video0 -c sensor_mode=0,trig_pin=0xffff0007` — 初始化相机寄存器

> **注意**：若内核模块已加载（显示 `File exists` 错误），属正常现象，脚本会继续执行寄存器初始化步骤。

**验证驱动加载成功：**
```bash
# 查看内核模块是否已加载
lsmod | grep -E "max9295|max9296|sgx"

# 查看 v4l2 设备是否存在
ls /dev/video*

# 用 GStreamer 预览 CAM0 原始画面（窗口正常显示即为成功）
gst-launch-1.0 v4l2src device=/dev/video0 ! xvimagesink -e
```

---

### 第二步：编译 ROS2 包（仅首次或修改代码后需要）

```bash
cd ~/quard_camera/ros2_ws
colcon build --packages-select quard_camera_ros2
source install/setup.bash
```

> 将 `source install/setup.bash` 加入 `~/.bashrc` 可避免每次手动执行：
> ```bash
> echo "source ~/quard_camera/ros2_ws/install/setup.bash" >> ~/.bashrc
> ```

---

### 第三步：配置要启动的相机

编辑 `config/cameras.yaml`，将需要启动的相机 `enabled` 设为 `true`：

```yaml
cameras:
  - id: 0
    device: "/dev/video0"
    sensor_mode: 0
    trig_pin: "0xffff0007"   # ★ 不可修改此值，否则相机寄存器损坏
    frame_id: "cam0"
    topic: "/cam0/image_raw"
    pixel_format: "UYVY"
    width: 1920
    height: 1080
    fps: 30
    enabled: true            # ← 设为 true 启动此路相机

  - id: 1
    ...
    enabled: true            # ← 同时启动 CAM1

  - id: 2
    ...
    enabled: false           # ← 不启动 CAM2
```

修改配置后需重新编译（因为配置文件会被安装到 `install/` 目录）：
```bash
cd ~/quard_camera/ros2_ws
colcon build --packages-select quard_camera_ros2
```

---

### 第四步：启动 ROS2 节点

```bash
# 使用默认配置文件
ros2 launch quard_camera_ros2 cameras.launch.py

# 使用自定义配置文件路径（无需重新编译）
ros2 launch quard_camera_ros2 cameras.launch.py \
    config_file:=/path/to/my_cameras.yaml
```

启动成功后日志示例：
```
[multi_camera_node-1] Config loaded: .../cameras.yaml  |  2/8 camera(s) enabled
[multi_camera_node-1] CAM0: v4l2-ctl OK (sensor_mode=0,trig_pin=0xffff0007)
[multi_camera_node-1] CAM0: pipeline → v4l2src device=/dev/video0 ! video/x-raw,format=UYVY,...
[multi_camera_node-1] CAM0: publishing → /cam0/image_raw
[multi_camera_node-1] CAM0: first frame — shape=(1080, 1920, 2), dtype=uint8, mean=128.x
```

---

### 第五步：验证话题

```bash
# 查看当前所有话题
ros2 topic list

# 检查帧率（正常应接近 30Hz）
ros2 topic hz /cam0/image_raw

# 在 RViz2 中预览图像
rviz2
# → Add → By topic → /cam0/image_raw → Image
```

---

## cameras.yaml 配置字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | int | 相机编号（0~7），对应 `/dev/videoN` |
| `device` | string | v4l2 设备路径 |
| `sensor_mode` | int / null | v4l2-ctl 的 sensor_mode 参数；`null` 则跳过 v4l2-ctl 初始化 |
| `trig_pin` | string | v4l2-ctl 的 trig_pin 参数，**必须为十六进制字符串** |
| `trig_mode` | int / null | v4l2-ctl 的 trig_mode 参数，仅部分型号需要 |
| `frame_id` | string | 图像消息的 TF 坐标系名称 |
| `topic` | string | 发布的 ROS2 话题名 |
| `pixel_format` | string | 相机原始输出格式，通过 `v4l2-ctl --list-formats-ext` 查询 |
| `width` / `height` | int / null | 采集分辨率，`null` 使用驱动默认值 |
| `fps` | int / null | 帧率，`null` 使用驱动默认值 |
| `gst_pipeline` | string | 完全自定义 GStreamer pipeline（留空则自动生成） |
| `enabled` | bool | `true` 启动该路相机，`false` 跳过 |

### sensor_mode / trig_pin 对照表

根据 `quick_bring_up_auto.sh` 整理，按相机型号选择对应参数：

| YUV_CAM_TYPE | 适用相机型号 | sensor_mode | trig_pin | trig_mode |
|:---:|---|:---:|---|:---:|
| 0 / 1 / 2 / 4 | SG2-xxx / SG3-ISX031C 系列 | 0 | `"0xffff0007"` | — |
| 3 / 5 / 6 | SG3S-OX03JC / SG5-IMX490C 系列 | 1 | `"0xffff0007"` | — |
| 7 | DMSBBFAN | 2 | `"0xffff0008"` | 1 |
| 8 / 10 | SG8-OX08BC（4 路）| 3 | `"0xffff0007"` | — |
| 9 / 11 | SG8S-AR0820C（6 路）| 3 | `"0xffff0008"` | — |
| 12 | OMSBDAAN-AB | 5 | `"0xffff0007"` | 3 |
| 13 | OMSBDAAN-AA | 4 | `"0xffff0007"` | 3 |
| 14 | SG8-OX08BC（另一型号）| 6 | `"0xffff0007"` | — |

---

## 技术实现说明

### GStreamer pipeline 设计

```
v4l2src device=/dev/videoN
  ! video/x-raw,format=UYVY,width=1920,height=1080,framerate=30/1
  ! appsink drop=true sync=false max-buffers=1
```

- **不使用 `nvvidconv` / `videoconvert` 做格式转换**：在 Jetson 系统内存路径下，这两个元件对 GMSL2 相机输出的 UYVY 格式转换结果异常（绿色画面）
- **`appsink` 直接输出原始 UYVY 字节**，交由 OpenCV `cv2.cvtColor(frame, cv2.COLOR_YUV2BGR_UYVY)` 在 Python 侧完成转换
- **`drop=true`**：丢弃积压旧帧，始终取最新帧，保证帧率不因处理延迟而下降
- **`max-buffers=1`**：限制缓冲区深度，降低延迟

### 多相机线程模型

每路相机启动独立的采集线程，互不阻塞：

```
主线程（ROS2 spin）
  ├── CAM0 采集线程：v4l2 → UYVY → BGR → /cam0/image_raw
  ├── CAM1 采集线程：v4l2 → UYVY → BGR → /cam1/image_raw
  └── ...
```

---

## 常见问题

### 图像显示为纯绿色

**原因**：`trig_pin` 参数设置错误，破坏了 MAX9295/MAX9296 硬件寄存器。

**修复**：
```bash
# 重新运行脚本恢复寄存器
cd ~/quard_camera
./quick_bring_up_auto.sh
```

然后确认 `cameras.yaml` 中 `trig_pin: "0xffff0007"`（**字符串格式，含引号**）。

---

### 帧率极低（< 2 Hz）

可能原因及解决方法：

1. **相机未接线或接触不良** → 检查 GMSL2 线缆连接
2. **驱动未加载** → 重新运行 `./quick_bring_up_auto.sh`
3. **分辨率/格式不匹配** → 运行以下命令查询相机支持的格式：
   ```bash
   v4l2-ctl -d /dev/video0 --list-formats-ext
   ```
   根据输出调整 `cameras.yaml` 中的 `pixel_format`、`width`、`height`、`fps`

---

### 节点启动后 `/dev/videoN` 打不开

```bash
# 检查设备是否存在
ls -la /dev/video*

# 检查当前用户是否有权限访问
groups | grep video
# 若不在 video 组，执行：
sudo usermod -aG video $USER
# 重新登录后生效
```

---

### 重启后相机不可用

内核模块不会在重启后自动加载，每次重启后需重新执行：
```bash
cd ~/quard_camera && ./quick_bring_up_auto.sh
```

如需开机自动加载，可将其添加到 systemd 服务或 `/etc/rc.local`。

---

## 依赖

| 依赖 | 版本要求 | 说明 |
|------|---------|------|
| ROS2 | Humble | 推荐 |
| Python | 3.10 | 系统自带 |
| OpenCV (`python3-opencv`) | ≥ 4.5 | 需包含 GStreamer 支持 |
| `cv_bridge` | ROS2 Humble | ROS 图像消息转换 |
| NumPy | < 2.0 | `cv_bridge` 与 NumPy 2.x 不兼容，需降级 |
| GStreamer | 1.x | 系统自带（JetPack 内置） |

安装 NumPy 兼容版本：
```bash
pip3 install "numpy<2"
```
