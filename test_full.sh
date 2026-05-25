#!/bin/bash
# 完整测试脚本

echo "===== MitmManager 完整测试 ====="

# 1. 登录
TOKEN=$(curl -s -c cookies.txt http://127.0.0.1:8000/login/ | grep -oP 'csrfmiddlewaretoken" value="\K[^"]+')
echo "[1/5] 登录中..."
curl -s -b cookies.txt -c cookies.txt \
  -d "username=test&password=test123&csrfmiddlewaretoken=$TOKEN" \
  http://127.0.0.1:8000/login/ -L -o /dev/null

# 2. 检查仪表板
echo "[2/5] 检查仪表板..."
STATUS=$(curl -s -b cookies.txt http://127.0.0.1:8000/api/status/)
echo "  状态: $STATUS"

# 3. 启动实例
echo "[3/5] 启动实例..."
curl -s -b cookies.txt -c cookies.txt \
  http://127.0.0.1:8000/start/ -L -o /tmp/result.html -w "  HTTP: %{http_code}\n"
sleep 3

# 检查启动结果
grep -o "运行中\|PID\|alert-success" /tmp/result.html | head -3

# 4. 检查 mitmweb 是否可访问
echo "[4/5] 检查 mitmweb..."
MITM_STATUS=$(curl -s http://127.0.0.1:8004/ -o /dev/null -w "%{http_code}")
echo "  Mitmweb HTTP: $MITM_STATUS"

if [ "$MITM_STATUS" = "200" ]; then
    echo "  ✅ 成功！mitmweb 无需认证即可访问"
elif [ "$MITM_STATUS" = "403" ]; then
    echo "  ❌ 失败：mitmweb 仍需要认证"
else
    echo "  ⚠️  未知状态: $MITM_STATUS"
fi

# 5. 生成访问链接
echo "[5/5] 访问链接："
echo "  管理平台: http://127.0.0.1:8000/"
echo "  抓包界面: http://127.0.0.1:8004/"
echo "  代理地址: 127.0.0.1:8003"

echo ""
echo "===== 测试完成 ====="
