#!/bin/bash
# 完整测试脚本 - Windows Git Bash / WSL / Linux/Mac

echo "===== MitmManager 完整测试 ====="
echo ""

BASE_URL="http://127.0.0.1:8000"

# 1. 检查登录页面
echo "[1/6] 检查登录页面..."
LOGIN_STATUS=$(curl -s -c cookies.txt "$BASE_URL/login/" -o /dev/null -w "%{http_code}")
if [ "$LOGIN_STATUS" = "200" ]; then
    echo "  ✓ 登录页面可访问 (HTTP 200)"
else
    echo "  ✗ 登录页面返回 HTTP $LOGIN_STATUS"
    exit 1
fi

# 2. 登录
echo "[2/6] 登录中..."
CSRF=$(curl -s -c cookies.txt "$BASE_URL/login/" | grep -oP 'csrfmiddlewaretoken" value="\K[^"]+' 2>/dev/null || echo "")
if [ -z "$CSRF" ]; then
    # 尝试另一种方式获取 CSRF
    CSRF=$(curl -s -c cookies.txt "$BASE_URL/login/" | grep -o 'value="[^"]*"' | head -1 | sed 's/value="//;s/"$//')
fi

curl -s -b cookies.txt -c cookies.txt \
  -d "username=test&password=test123&csrfmiddlewaretoken=$CSRF" \
  "$BASE_URL/login/" -L -o /tmp/login_result.html

if grep -q "dashboard\|仪表板\|Dashboard" /tmp/login_result.html 2>/dev/null; then
    echo "  ✓ 登录成功"
else
    echo "  ! 登录响应: $(cat /tmp/login_result.html | head -20)"
    echo "  ! 尝试继续测试..."
fi

# 3. 检查仪表板 API
echo "[3/6] 检查 API 状态..."
API_STATUS=$(curl -s -b cookies.txt "$BASE_URL/api/status/" -o /dev/null -w "%{http_code}")
if [ "$API_STATUS" = "200" ]; then
    echo "  ✓ API 状态正常 (HTTP 200)"
    curl -s -b cookies.txt "$BASE_URL/api/status/" | head -100
else
    echo "  ✗ API 返回 HTTP $API_STATUS"
fi

# 4. 启动实例
echo ""
echo "[4/6] 启动 mitmproxy 实例..."
curl -s -b cookies.txt -c cookies.txt "$BASE_URL/start/" -L -o /tmp/start_result.html
if grep -q "已启动\|success\|运行中" /tmp/start_result.html 2>/dev/null; then
    echo "  ✓ 实例启动成功"
else
    echo "  ! 启动响应:"
    grep -o "alert-[^>]*>[^<]*" /tmp/start_result.html | head -3
fi

# 等待服务启动
sleep 3

# 5. 检查 mitmweb
echo ""
echo "[5/6] 检查 mitmweb 界面..."
MITM_STATUS=$(curl -s http://127.0.0.1:8004/ -o /dev/null -w "%{http_code}")
if [ "$MITM_STATUS" = "200" ]; then
    echo "  ✓ mitmweb 无需认证即可访问 (HTTP 200)"
elif [ "$MITM_STATUS" = "403" ]; then
    echo "  ✗ mitmweb 需要认证 (HTTP 403)"
else
    echo "  ! mitmweb 返回 HTTP $MITM_STATUS"
fi

# 6. 输出访问信息
echo ""
echo "===== 访问地址 ====="
echo "  管理平台: http://127.0.0.1:8000/"
echo "  抓包界面: http://127.0.0.1:8004/"
echo "  代理地址: 127.0.0.1:8003"
echo ""
echo "  测试账号: test / test123"
echo ""
echo "===== 测试完成 ====="
