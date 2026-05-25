@echo off
chcp 65001 >nul
set DJANGO_SETTINGS_MODULE=mitm_manager.settings

echo ===== mitm_manager 管理脚本 =====
echo.
echo 请选择一个操作:
echo 1. 创建超级用户
echo 2. 创建普通用户
echo 3. 启动 Django 服务器
echo 4. 创建测试用户并启动
echo.

set /p choice="请输入选项 (1-4): "

if "%choice%"=="1" goto create_superuser
if "%choice%"=="2" goto create_user
if "%choice%"=="3" goto start_server
if "%choice%"=="4" goto create_and_start

echo 无效选项
pause
exit /b 1

:create_superuser
echo 创建超级用户...
python manage.py createsuperuser
goto end

:create_user
echo 创建普通用户...
python -c "import django; django.setup(); from django.contrib.auth.models import User; from apps.core.models import create_mitm_instance_for_user; u=input('用户名: '); p=input('密码: '); user=User.objects.create_user(username=u, password=p); create_mitm_instance_for_user(user); print(f'用户 {u} 已创建，实例已分配')"
goto end

:start_server
echo 启动服务器...
python manage.py runserver 0.0.0.0:8000
goto end

:create_and_start
echo 创建测试用户...
python -c "import django; django.setup(); from django.contrib.auth.models import User; from apps.core.models import create_mitm_instance_for_user; user,created=User.objects.get_or_create(username='test', defaults={'password': 'test123'}); [setattr(user,'password',''),user.set_password('test123'),user.save()] if created else None; MitmInstance=user.mitm_instance if hasattr(user, 'mitm_instance') else create_mitm_instance_for_user(user); print(f'用户: test / 密码: test123, 代理端口: {MitmInstance.proxy_port}, Web端口: {MitmInstance.web_port}')"
echo.
echo 正在启动服务器...
python manage.py runserver 0.0.0.0:8000
goto end

:end
