@echo off
chcp 65001 >nul 2>&1
echo ========================================
echo   Mitmproxy 管理平台 - 启动服务
echo ========================================
echo.

cd /d %~dp0

:: 先清理残留进程（调用 stop 相同逻辑）
echo 清理残留进程...
python -c "import psutil; [p.kill() for p in psutil.process_iter(['name']) if 'mitmdump' in (p.info['name'] or '').lower()]" 2>nul
python manage.py stopall 2>nul
echo.

:: 启动 Django
echo 启动中... 访问 http://127.0.0.1:8000
echo 账号: admin / admin123
echo 按 Ctrl+C 停止服务
echo.
python manage.py runserver 0.0.0.0:8000

:: Django 退出后自动清理
echo.
echo 正在停止所有代理进程...
python manage.py stopall
echo 所有服务已停止
pause
