# -*- coding: utf-8 -*-
"""启动脚本 - mitm_manager"""
import os
import sys
import subprocess

# 设置 Django 环境
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'mitm_manager.settings')

def main():
    print("=" * 50)
    print("  Mitmproxy 管理平台启动脚本")
    print("=" * 50)
    print()

    # 检查端口是否被占用
    try:
        result = subprocess.run(
            ['netstat', '-ano'], capture_output=True, text=True
        )
        if ':8000' in result.stdout:
            print("[WARNING] 端口 8000 已被占用，服务器可能正在运行")
    except:
        pass

    print("[INFO] 启动 Django 服务器...")
    print()
    print("访问地址:")
    print("  - 网站:    http://127.0.0.1:8000")
    print("  - 登录:    http://127.0.0.1:8000/login/")
    print()
    print("测试账号:")
    print("  - 用户名: test")
    print("  - 密码:   test123")
    print()
    print("-" * 50)

    # 启动服务器
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    subprocess.run([sys.executable, 'manage.py', 'runserver', '0.0.0.0:8000'])

if __name__ == '__main__':
    main()
