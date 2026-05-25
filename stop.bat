@echo off
chcp 65001 >nul 2>&1
echo ========================================
echo   Mitmproxy 管理平台 - 停止所有服务
echo ========================================
echo.

cd /d %~dp0

:: 1. 通过 Django 命令停止 mitmdump（同时清理数据库和PID文件）
echo [1/3] 停止 mitmdump 代理进程...
python manage.py stopall 2>nul

:: 2. 用 Python 强制杀掉所有残留的 mitmdump 和 Django 进程
echo [2/3] 强制清理残留进程...
python -c "import psutil; [p.kill() for p in psutil.process_iter(['name']) if 'mitmdump' in (p.info['name'] or '').lower()]" 2>nul

:: 3. 杀掉监听 8000 端口的所有进程
echo [3/3] 停止 Django 服务...
python -c "import psutil; [p.kill() for p in psutil.process_iter() if any(c.laddr.port==8000 and c.status=='LISTEN' for c in p.net_connections())]" 2>nul

echo.
echo 所有服务已停止
timeout /t 2 >nul
