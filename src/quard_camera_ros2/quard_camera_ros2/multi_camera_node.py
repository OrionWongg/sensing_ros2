#!/usr/bin/env python3
"""
Multi-camera ROS2 node for SENSING GMSL2 cameras via v4l2.

Reads camera configuration from a YAML file and publishes each enabled camera
as a sensor_msgs/Image topic at /camN/image_raw.

策略：
  GStreamer appsink 只负责搬运原始 YUV 数据（不做任何格式转换），
  颜色空间转换（UYVY → BGR）由 OpenCV cvtColor 完成，
  彻底绕开 nvvidconv / videoconvert 在 Jetson 系统内存路径下的兼容问题。
"""

import os
import subprocess
import threading

import cv2
import rclpy
import yaml
from cv_bridge import CvBridge
from rclpy.node import Node
from sensor_msgs.msg import Image

# OpenCV YUV→BGR 转换常量映射
_YUV_TO_BGR = {
    'UYVY': cv2.COLOR_YUV2BGR_UYVY,   # SENSING GMSL2 相机默认格式
    'Y422': cv2.COLOR_YUV2BGR_UYVY,
    'YUYV': cv2.COLOR_YUV2BGR_YUYV,
    'YUY2': cv2.COLOR_YUV2BGR_YUY2,
    'NV12': cv2.COLOR_YUV2BGR_NV12,
    'NV21': cv2.COLOR_YUV2BGR_NV21,
    'I420': cv2.COLOR_YUV2BGR_I420,
    'YV12': cv2.COLOR_YUV2BGR_YV12,
}


class MultiCameraNode(Node):
    def __init__(self):
        super().__init__('multi_camera_node')

        self.declare_parameter('config_file', '')
        config_file = self.get_parameter('config_file').get_parameter_value().string_value

        if not config_file:
            config_file = os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                '..', '..', '..', '..', 'share', 'quard_camera_ros2', 'config', 'cameras.yaml',
            )

        self.bridge = CvBridge()
        self.cameras = []
        self.running = True

        self._load_config(config_file)
        self._init_cameras()

    # ------------------------------------------------------------------
    # Config
    # ------------------------------------------------------------------

    def _load_config(self, config_file: str):
        try:
            with open(config_file, 'r') as f:
                config = yaml.safe_load(f)
            all_cams = config.get('cameras', [])
            self.camera_configs = [c for c in all_cams if c.get('enabled', True)]
            self.get_logger().info(
                f'Config loaded: {config_file}  |  '
                f'{len(self.camera_configs)}/{len(all_cams)} camera(s) enabled'
            )
        except Exception as exc:
            self.get_logger().error(f'Failed to load config file "{config_file}": {exc}')
            self.camera_configs = []

    # ------------------------------------------------------------------
    # Camera init helpers
    # ------------------------------------------------------------------

    def _apply_v4l2_settings(self, cam_id: int, device: str,
                             sensor_mode, trig_pin, trig_mode=None):
        """
        调用 v4l2-ctl 初始化相机寄存器。
        trig_pin 必须使用正确的十六进制值（如 0xffff0007），
        错误的值（如 0）会破坏相机寄存器状态，导致所有进程都获得绿色画面。
        """
        if sensor_mode is None or trig_pin is None:
            return

        settings = f'sensor_mode={sensor_mode},trig_pin={trig_pin}'
        if trig_mode is not None:
            settings += f',trig_mode={trig_mode}'

        cmd = ['v4l2-ctl', '-d', device, '-c', settings]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                self.get_logger().info(
                    f'CAM{cam_id}: v4l2-ctl OK ({settings})')
            else:
                self.get_logger().warn(
                    f'CAM{cam_id}: v4l2-ctl non-zero — {result.stderr.strip()}')
        except Exception as exc:
            self.get_logger().warn(f'CAM{cam_id}: v4l2-ctl failed — {exc}')

    def _build_pipeline(self, device: str, pixel_format: str,
                        width, height, fps, custom: str) -> str:
        """
        构造 GStreamer pipeline。
        不做任何格式转换，直接把原始 YUV 数据通过 appsink 传给 OpenCV。
        颜色转换由 Python 侧 cv2.cvtColor 完成。
        """
        if custom:
            return custom

        caps = f'video/x-raw,format={pixel_format}'
        if width and height:
            caps += f',width={int(width)},height={int(height)}'
        if fps:
            caps += f',framerate={int(fps)}/1'

        return (
            f'v4l2src device={device} ! '
            f'{caps} ! '
            f'appsink drop=true sync=false max-buffers=1'
        )

    # ------------------------------------------------------------------
    # Camera init
    # ------------------------------------------------------------------

    def _init_cameras(self):
        for cfg in self.camera_configs:
            cam_id = cfg['id']
            device = cfg.get('device', f'/dev/video{cam_id}')
            sensor_mode = cfg.get('sensor_mode')
            trig_pin = cfg.get('trig_pin')
            trig_mode = cfg.get('trig_mode')
            frame_id = cfg.get('frame_id', f'cam{cam_id}')
            topic = cfg.get('topic', f'/cam{cam_id}/image_raw')
            pixel_format = cfg.get('pixel_format', 'UYVY').upper()
            width = cfg.get('width') or None
            height = cfg.get('height') or None
            fps = cfg.get('fps') or None
            custom_pipeline = cfg.get('gst_pipeline', '') or ''

            self._apply_v4l2_settings(cam_id, device, sensor_mode, trig_pin, trig_mode)

            pipeline = self._build_pipeline(
                device, pixel_format, width, height, fps, custom_pipeline)
            self.get_logger().info(f'CAM{cam_id}: pipeline → {pipeline}')

            cap = cv2.VideoCapture(pipeline, cv2.CAP_GSTREAMER)
            if not cap.isOpened():
                self.get_logger().error(f'CAM{cam_id}: cannot open capture, skipping')
                continue

            # 确认 cvtColor 转换码
            cvt_code = _YUV_TO_BGR.get(pixel_format)
            if cvt_code is None:
                self.get_logger().warn(
                    f'CAM{cam_id}: unknown pixel_format "{pixel_format}", '
                    f'assuming output is already BGR')

            publisher = self.create_publisher(Image, topic, 10)
            self.get_logger().info(f'CAM{cam_id}: publishing → {topic}')

            cam_info = {
                'id': cam_id,
                'frame_id': frame_id,
                'cap': cap,
                'publisher': publisher,
                'pixel_format': pixel_format,
                'cvt_code': cvt_code,
                'debug_logged': False,   # 首帧打印 shape 调试信息
            }
            self.cameras.append(cam_info)

            t = threading.Thread(target=self._capture_loop, args=(cam_info,), daemon=True)
            t.start()

    # ------------------------------------------------------------------
    # Capture loop
    # ------------------------------------------------------------------

    def _capture_loop(self, cam_info: dict):
        cam_id = cam_info['id']
        cap: cv2.VideoCapture = cam_info['cap']
        publisher = cam_info['publisher']
        frame_id: str = cam_info['frame_id']
        cvt_code = cam_info['cvt_code']
        MAX_FAILURES = 50

        self.get_logger().info(f'CAM{cam_id}: capture thread started')
        consecutive_failures = 0

        while self.running and rclpy.ok():
            ret, frame = cap.read()
            if not ret:
                consecutive_failures += 1
                if consecutive_failures == 1:
                    self.get_logger().warn(f'CAM{cam_id}: frame grab failed, retrying...')
                elif consecutive_failures % 10 == 0:
                    self.get_logger().warn(
                        f'CAM{cam_id}: still failing ({consecutive_failures}/{MAX_FAILURES})')
                if consecutive_failures >= MAX_FAILURES:
                    self.get_logger().error(
                        f'CAM{cam_id}: {MAX_FAILURES} failures — stopping. '
                        f'Check cable / sensor_mode / trig_pin.')
                    break
                continue

            consecutive_failures = 0

            # 首帧打印调试信息，便于排查格式问题
            if not cam_info['debug_logged']:
                cam_info['debug_logged'] = True
                self.get_logger().info(
                    f'CAM{cam_id}: first frame — '
                    f'shape={frame.shape}, dtype={frame.dtype}, '
                    f'mean={frame.mean():.1f}'
                )

            # 原始 YUV → BGR
            try:
                if cvt_code is not None:
                    bgr = cv2.cvtColor(frame, cvt_code)
                else:
                    bgr = frame  # 自定义 pipeline，假设已是 BGR
            except cv2.error as exc:
                self.get_logger().error(
                    f'CAM{cam_id}: cvtColor failed (shape={frame.shape}, '
                    f'dtype={frame.dtype}) — {exc}')
                continue

            try:
                msg: Image = self.bridge.cv2_to_imgmsg(bgr, encoding='bgr8')
                msg.header.stamp = self.get_clock().now().to_msg()
                msg.header.frame_id = frame_id
                publisher.publish(msg)
            except Exception as exc:
                self.get_logger().error(f'CAM{cam_id}: publish error — {exc}')

        cap.release()
        self.get_logger().info(f'CAM{cam_id}: capture thread stopped')

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def destroy_node(self):
        self.running = False
        for cam_info in self.cameras:
            try:
                cam_info['cap'].release()
            except Exception:
                pass
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = MultiCameraNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
