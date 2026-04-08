"""
Launch file for quard_camera_ros2.

Usage:
  # 使用默认配置文件
  ros2 launch quard_camera_ros2 cameras.launch.py

  # 指定自定义配置文件
  ros2 launch quard_camera_ros2 cameras.launch.py config_file:=/path/to/my_cameras.yaml
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    pkg_share = get_package_share_directory('quard_camera_ros2')
    default_config = os.path.join(pkg_share, 'config', 'cameras.yaml')

    config_arg = DeclareLaunchArgument(
        'config_file',
        default_value=default_config,
        description='相机配置 YAML 文件路径（绝对路径）',
    )

    camera_node = Node(
        package='quard_camera_ros2',
        executable='multi_camera_node',
        name='multi_camera_node',
        output='screen',
        parameters=[{
            'config_file': LaunchConfiguration('config_file'),
        }],
    )

    return LaunchDescription([
        config_arg,
        camera_node,
    ])
