#!/bin/bash

set -euo pipefail

red_print() {
    echo -e "\e[1;31m$1\e[0m"
}

green_print() {
    echo -e "\e[1;32m$1\e[0m"
}

# Usage:
#   ./quick_bring_up_auto.sh [sudo_password] [camera_type] [port]
# Default values follow the provided bring-up flow.
SUDO_PASSWORD="${1:-turing}"
YUV_CAM_TYPE="${2:-1}"
PORT="${3:-0}"

KEY1=0
KEY2=0
KEY3=0
KEY4=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KO_DIR="${SCRIPT_DIR}/ko"

sudo_run() {
    printf '%s\n' "${SUDO_PASSWORD}" | sudo -S "$@"
}

red_print "This package is use for AGX Orin & Jetson_Linux_R36.4.3"
green_print "Auto select cam0~cam7 type: 0,0,0,0"
green_print "Auto select camera type: ${YUV_CAM_TYPE}"
green_print "Auto select camera port: ${PORT}"

cd "${KO_DIR}"

if ! lsmod | grep -q "^max9295"; then
    sudo_run insmod max9295.ko || true
fi

if ! lsmod | grep -q "^max9296"; then
    sudo_run insmod max9296.ko || true
fi

if ! lsmod | grep -Eq "^sgx_yuv_gmsl2|^sgx-yuv-gmsl2"; then
    sudo_run insmod sgx-yuv-gmsl2.ko "enable_3G=${KEY1},${KEY2},${KEY3},${KEY4}" || true
fi

green_print "Start bring up camera!"

# If you run this script on remote terminal, export DISPLAY first.
export DISPLAY="${DISPLAY:-:1}"

case "${YUV_CAM_TYPE}" in
    0|1|2|4)
        v4l2-ctl -d "/dev/video${PORT}" -c sensor_mode=0,trig_pin=0xffff0007
        ;;
    3|5|6)
        v4l2-ctl -d "/dev/video${PORT}" -c sensor_mode=1,trig_pin=0xffff0007
        ;;
    7)
        v4l2-ctl -d "/dev/video${PORT}" -c sensor_mode=2,trig_pin=0xffff0008,trig_mode=1
        ;;
    8|10)
        v4l2-ctl -d "/dev/video${PORT}" -c sensor_mode=3,trig_pin=0xffff0007
        ;;
    9|11)
        v4l2-ctl -d "/dev/video${PORT}" -c sensor_mode=3,trig_pin=0xffff0008
        ;;
    12)
        v4l2-ctl -d "/dev/video${PORT}" -c sensor_mode=5,trig_pin=0xffff0007,trig_mode=3
        ;;
    13)
        v4l2-ctl -d "/dev/video${PORT}" -c sensor_mode=4,trig_pin=0xffff0007,trig_mode=3
        ;;
    14)
        v4l2-ctl -d "/dev/video${PORT}" -c sensor_mode=6,trig_pin=0xffff0007
        ;;
    *)
        red_print "Invalid camera type: ${YUV_CAM_TYPE} (expected 0~14)"
        exit 1
        ;;
esac

