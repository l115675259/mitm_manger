#!/bin/bash
# -*- coding: utf-8 -*-
# 停止所有 mitm 服务和进程脚本 (Linux/Mac)

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "=========================================="
echo "  停止所有 mitm 服务和进程"
echo "=========================================="
echo ""

# 1. 停止 Django 管理的 mitmdump 进程（通过 manage.py stopall）
echo "[1/3] 停止 Django 管理的 mitmdump 进程..."
python manage.py stopall || true

# 2. 清理残留的 mitmdump 进程
echo "[2/3] 清理残留的 mitmdump 进程..."

# Mac 系统
if [[ "$(uname)" == "Darwin" ]]; then
    echo "  检测到 Mac 系统..."
    # 查找所有 mitmdump 进程
    PIDS=$(ps -ax | grep mitmdump | grep -v grep | awk '{print $1}')
    if [ -n "$PIDS" ]; then
        echo "  发现以下 mitmdump 进程:"
        echo "$PIDS"
        for pid in $PIDS; do
            echo "  停止进程 $pid..."
            kill -TERM "$pid" 2>/dev/null || true
        done
        sleep 1
        # 强制停止仍未退出的进程
        for pid in $PIDS; do
            if ps -p "$pid" > /dev/null 2>&1; then
                echo "  强制停止进程 $pid..."
                kill -9 "$pid" 2>/dev/null || true
            fi
        done
    else
        echo "  未发现残留的 mitmdump 进程"
    fi
# Linux 系统
elif [[ "$(uname)" == "Linux" ]]; then
    echo "  检测到 Linux 系统..."
    # 使用 pgrep 查找 mitmdump 进程
    PIDS=$(pgrep -f mitmdump 2>/dev/null || true)
    if [ -n "$PIDS" ]; then
        echo "  发现以下 mitmdump 进程:"
        echo "$PIDS"
        for pid in $PIDS; do
            echo "  停止进程 $pid..."
            kill -TERM "$pid" 2>/dev/null || true
        done
        sleep 1
        # 强制停止仍未退出的进程
        for pid in $PIDS; do
            if ps -p "$pid" > /dev/null 2>&1; then
                echo "  强制停止进程 $pid..."
                kill -9 "$pid" 2>/dev/null || true
            fi
        done
    else
        echo "  未发现残留的 mitmdump 进程"
    fi
else
    echo "  不支持的系统：$(uname)"
fi

# 3. 清理 PID 文件
echo "[3/3] 清理 PID 文件..."
PID_FILE="$SCRIPT_DIR/.mitm_pids.json"
if [ -f "$PID_FILE" ]; then
    rm -f "$PID_FILE"
    echo "  已删除 $PID_FILE"
else
    echo "  PID 文件不存在"
fi

echo ""
echo "=========================================="
echo "  所有 mitm 服务已停止"
echo "=========================================="
