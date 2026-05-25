@echo off
chcp 65001 >nul
echo ===== 重启 MitmManager 服务 =====

:: 停止所有服务
echo [1/5] 停止所有服务...
call stop.bat

:: 等待进程完全退出
echo [2/5] 等待进程退出...
timeout /t 2 >nul

:: 清理残留
echo [3/5] 清理残留进程...
taskkill /F /FI "IMAGENAME eq python.exe" /FI "WINDOWTITLE eq *MitmManager*" 2>nul

:: 检查虚拟环境
if exist venv\Scripts\activate.bat (
    echo [4/5] 激活虚拟环境...
    call venv\Scripts\activate.bat
)

:: 启动服务
echo [5/5] 启动服务...
echo.
echo ===== 服务已启动 =====
echo 管理平台: http://127.0.0.1:8000/
echo 抓包界面: http://127.0.0.1:8004/
echo 代理地址: 127.0.0.1:8003
echo.
start "MitmManager Server" cmd /k "chcp 65001 >nul && python manage.py runserver 0.0.0.0:8000"

timeout /t 2 >nul
