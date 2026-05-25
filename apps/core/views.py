import os
import json
import subprocess
import datetime
import logging

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.http import HttpResponse, JsonResponse, FileResponse, Http404
from django.conf import settings
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import MitmInstance
from .mitm_controller import start_instance, stop_instance, restart_instance, get_instance_status
from .crypto.mexdin_decrypt import decrypt_mexdin

logger = logging.getLogger(__name__)


def _read_flows_from_file(flow_path, cleared_at=None):
    """从 .mitm 文件读取 HTTP flow，跳过 cleared_at 之前的请求"""
    from mitmproxy import io as mio, http

    flows = []
    if not os.path.exists(flow_path) or os.path.getsize(flow_path) == 0:
        return flows

    try:
        with open(flow_path, 'rb') as f:
            reader = mio.FlowReader(f)
            for flow in reader.stream():
                if not isinstance(flow, http.HTTPFlow):
                    continue
                # 跳过清空时间之前的请求
                if cleared_at and flow.request.timestamp_start:
                    import datetime
                    flow_time = datetime.datetime.fromtimestamp(
                        flow.request.timestamp_start, tz=datetime.timezone.utc
                    )
                    if flow_time <= cleared_at:
                        continue
                index = len(flows)
                entry = {
                    'index': index,
                    'method': flow.request.method,
                    'url': flow.request.pretty_url,
                    'status_code': flow.response.status_code if flow.response else None,
                    'content_type': flow.response.headers.get('Content-Type', '') if flow.response else '',
                    'size': len(flow.response.content) if flow.response and flow.response.content else 0,
                    'host': flow.request.pretty_host,
                    'path': flow.request.path,
                    'timestamp_start': flow.request.timestamp_start,
                }
                flows.append(entry)
    except Exception as e:
        import logging
        logging.getLogger(__name__).error(f'Failed to read flows: {e}')

    return flows


def _safe_body_text(content, content_type=''):
    """安全地将 body 内容转为文本，处理二进制情况"""
    if content is None:
        return None, 0
    size = len(content)
    try:
        text = content.decode('utf-8', errors='replace')
        return text, size
    except Exception:
        return f'[二进制数据, {size} bytes]', size


def _try_format_json(text):
    """尝试格式化 JSON 字符串"""
    if not text:
        return text
    try:
        obj = json.loads(text)
        return json.dumps(obj, indent=2, ensure_ascii=False)
    except (json.JSONDecodeError, TypeError):
        return text


def _is_weicai_url(url):
    """检查 URL 是否包含 weicai 域名"""
    if not url:
        return False
    return 'weicai' in url.lower()


def _try_decrypt_mexdin(body_text, app_version=None):
    """尝试使用 MexDin 解密请求/响应体"""
    if not body_text:
        return None
    return decrypt_mexdin(body_text, app_version=app_version)


# ──────────────── 认证 ────────────────

def login_view(request):
    if request.method == 'POST':
        username = request.POST.get('username', '')
        password = request.POST.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            return redirect('dashboard')
        else:
            return render(request, 'login.html', {'error': '用户名或密码错误'})
    return render(request, 'login.html')


def logout_view(request):
    logout(request)
    return redirect('login')


# ──────────────── 仪表盘 ────────────────

@login_required
def dashboard(request):
    instances = MitmInstance.objects.filter(user=request.user)
    for inst in instances:
        inst.sync_status()
    return render(request, 'dashboard.html', {'instances': instances})


# ──────────────── 实例管理 ────────────────

@login_required
@require_POST
def create_instance(request):
    name = request.POST.get('name', '').strip() or '默认实例'

    used_ports = set(MitmInstance.objects.values_list('proxy_port', flat=True))
    used_web_ports = set(MitmInstance.objects.values_list('web_port', flat=True))
    all_used = used_ports | used_web_ports

    proxy_port = settings.BASE_PROXY_PORT
    while proxy_port in all_used:
        proxy_port += 2

    web_port = proxy_port + 1
    while web_port in all_used:
        web_port += 1

    import time
    flow_file = f'{request.user.username}_{int(time.time())}.mitm'

    instance = MitmInstance.objects.create(
        user=request.user,
        name=name,
        proxy_port=proxy_port,
        web_port=web_port,
        flow_file=flow_file,
    )
    return redirect('dashboard')


@login_required
@require_POST
def start_instance_view(request, instance_id):
    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)
    start_instance(instance)
    return redirect('dashboard')


@login_required
@require_POST
def stop_instance_view(request, instance_id):
    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)
    stop_instance(instance)
    return redirect('dashboard')


@login_required
@require_POST
def restart_instance_view(request, instance_id):
    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)
    restart_instance(instance)
    return redirect('dashboard')


@login_required
@require_POST
def delete_instance(request, instance_id):
    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)

    if instance.status == 'running':
        stop_instance(instance)

    flow_path = instance.get_flow_path()
    if os.path.exists(flow_path):
        try:
            os.remove(flow_path)
        except OSError:
            pass

    instance.remove_throttle_config()

    # Clean up status file
    status_path = instance.get_throttle_config_path().replace('.json', '_status.json')
    if os.path.exists(status_path):
        try:
            os.remove(status_path)
        except OSError:
            pass

    # Clean up log file
    log_path = instance.get_log_path()
    if os.path.exists(log_path):
        try:
            os.remove(log_path)
        except OSError:
            pass

    # Clean up per-instance mitmproxy confdir
    import shutil
    confdir = os.path.join(settings.BASE_DIR, '.mitmproxy_conf', str(instance.id))
    if os.path.exists(confdir):
        try:
            shutil.rmtree(confdir, ignore_errors=True)
        except OSError:
            pass

    instance.delete()
    return redirect('dashboard')


# ──────────────── 带宽限制 ────────────────

@login_required
def get_throttle(request, instance_id):
    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)
    return JsonResponse({
        'id': instance.id,
        'throttle_enabled': instance.throttle_enabled,
        'throttle_upload_kbps': instance.throttle_upload_kbps,
        'throttle_download_kbps': instance.throttle_download_kbps,
        'packet_loss_enabled': instance.packet_loss_enabled,
        'upload_loss_rate': instance.upload_loss_rate,
        'download_loss_rate': instance.download_loss_rate,
    })


@login_required
@require_POST
def set_throttle(request, instance_id):
    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)

    try:
        data = json.loads(request.body) if request.body else {}
    except json.JSONDecodeError:
        return JsonResponse({'error': '无效的JSON'}, status=400)

    update_fields = []

    def _parse_bool(val):
        if isinstance(val, str):
            return val.lower() in ('true', '1', 'yes')
        return bool(val)

    def _parse_int(val, min_val=0, max_val=1048576):
        v = int(val)
        if v < min_val:
            raise ValueError(f'不能小于{min_val}')
        if v > max_val:
            raise ValueError(f'超过最大限制')
        return v

    def _parse_float(val, min_val=0.0, max_val=1.0):
        v = float(val)
        if v < min_val or v > max_val:
            raise ValueError(f'范围{min_val}~{max_val}')
        return v

    enabled = data.get('enabled')
    if enabled is not None:
        instance.throttle_enabled = _parse_bool(enabled)
        update_fields.append('throttle_enabled')

    upload_kbps = data.get('upload_kbps')
    if upload_kbps is not None:
        try:
            instance.throttle_upload_kbps = _parse_int(upload_kbps)
            update_fields.append('throttle_upload_kbps')
        except (ValueError, TypeError) as e:
            return JsonResponse({'error': f'无效的上行速率: {e}'}, status=400)

    download_kbps = data.get('download_kbps')
    if download_kbps is not None:
        try:
            instance.throttle_download_kbps = _parse_int(download_kbps)
            update_fields.append('throttle_download_kbps')
        except (ValueError, TypeError) as e:
            return JsonResponse({'error': f'无效的下行速率: {e}'}, status=400)

    pl_enabled = data.get('packet_loss_enabled')
    if pl_enabled is not None:
        instance.packet_loss_enabled = _parse_bool(pl_enabled)
        update_fields.append('packet_loss_enabled')

    upload_loss = data.get('upload_loss_rate')
    if upload_loss is not None:
        try:
            instance.upload_loss_rate = _parse_float(upload_loss)
            update_fields.append('upload_loss_rate')
        except (ValueError, TypeError) as e:
            return JsonResponse({'error': f'无效的上行丢包率: {e}'}, status=400)

    download_loss = data.get('download_loss_rate')
    if download_loss is not None:
        try:
            instance.download_loss_rate = _parse_float(download_loss)
            update_fields.append('download_loss_rate')
        except (ValueError, TypeError) as e:
            return JsonResponse({'error': f'无效的下行丢包率: {e}'}, status=400)

    if update_fields:
        instance.save(update_fields=update_fields)

    instance.write_throttle_config()

    return JsonResponse({
        'success': True,
        'id': instance.id,
        'throttle_enabled': instance.throttle_enabled,
        'throttle_upload_kbps': instance.throttle_upload_kbps,
        'throttle_download_kbps': instance.throttle_download_kbps,
        'packet_loss_enabled': instance.packet_loss_enabled,
        'upload_loss_rate': instance.upload_loss_rate,
        'download_loss_rate': instance.download_loss_rate,
    })


# ──────────────── 限速状态 & 日志 ────────────────

@login_required
def get_throttle_status(request, instance_id):
    """返回弱网传输实时状态"""
    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)
    status_path = instance.get_throttle_config_path().replace('.json', '_status.json')
    if not os.path.exists(status_path):
        return JsonResponse({'active': False})

    try:
        with open(status_path, 'r') as f:
            data = json.load(f)
        return JsonResponse(data)
    except (json.JSONDecodeError, OSError):
        return JsonResponse({'active': False})


@login_required
def view_log(request, instance_id):
    """返回实例日志的最后 N 行"""
    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)
    log_path = instance.get_log_path()

    if not os.path.exists(log_path):
        return JsonResponse({'lines': [], 'size_kb': 0})

    try:
        lines = request.GET.get('lines', 200)
        try:
            lines = int(lines)
        except (ValueError, TypeError):
            lines = 200
        lines = max(1, min(lines, 1000))

        file_size_kb = os.path.getsize(log_path) / 1024

        with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
            all_lines = f.readlines()

        recent = all_lines[-lines:] if len(all_lines) > lines else all_lines

        return JsonResponse({
            'lines': [l.rstrip('\n\r') for l in recent],
            'total_lines': len(all_lines),
            'size_kb': round(file_size_kb, 1),
        })
    except OSError as e:
        return JsonResponse({'error': str(e)}, status=500)


# ──────────────── 流量 ────────────────

@login_required
def view_flows(request, instance_id):
    """查看实例的流量列表"""
    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)
    flow_path = instance.get_flow_path()

    flows = _read_flows_from_file(flow_path, cleared_at=instance.flow_cleared_at)

    # 搜索过滤
    search = request.GET.get('search', '').strip()
    if search:
        flows = [f for f in flows if search.lower() in f['url'].lower()]

    status_filter = request.GET.get('status_code', '').strip()
    if status_filter:
        flows = [f for f in flows if str(f.get('status_code') or '') == status_filter]

    method_filter = request.GET.get('method', '').strip()
    if method_filter:
        flows = [f for f in flows if f['method'] == method_filter]

    return render(request, 'flows.html', {
        'instance': instance,
        'flows': flows,
        'search': search,
        'status_filter': status_filter,
        'method_filter': method_filter,
        'flow_file_exists': os.path.exists(flow_path),
        'flow_size_mb': instance.get_flow_size_mb(),
    })


@login_required
def flow_detail(request, instance_id, flow_index):
    """获取单个 flow 的完整详情（JSON API）"""
    from mitmproxy import io as mio, http

    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)
    flow_path = instance.get_flow_path()

    if not os.path.exists(flow_path) or os.path.getsize(flow_path) == 0:
        raise Http404('Flow file not found')

    target_flow = None
    try:
        with open(flow_path, 'rb') as f:
            reader = mio.FlowReader(f)
            current_index = 0
            for flow in reader.stream():
                if not isinstance(flow, http.HTTPFlow):
                    continue
                # 跳过清空时间之前的数据
                if instance.flow_cleared_at and flow.request.timestamp_start:
                    import datetime as _dt
                    flow_time = _dt.datetime.fromtimestamp(
                        flow.request.timestamp_start, tz=_dt.timezone.utc
                    )
                    if flow_time <= instance.flow_cleared_at:
                        continue
                if current_index == flow_index:
                    target_flow = flow
                    break
                current_index += 1
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)

    if target_flow is None:
        raise Http404('Flow not found')

    flow = target_flow
    req = flow.request
    resp = flow.response

    # 请求体
    req_body_text, req_body_size = _safe_body_text(
        req.content,
        req.headers.get('Content-Type', '')
    )

    # 响应体
    resp_body_text = None
    resp_body_size = 0
    if resp:
        resp_body_text, resp_body_size = _safe_body_text(
            resp.content,
            resp.headers.get('Content-Type', '')
        )

    # 耗时
    duration_ms = 0
    if resp and resp.timestamp_end and req.timestamp_start:
        duration_ms = int((resp.timestamp_end - req.timestamp_start) * 1000)

    # 请求 Cookie
    req_cookies = {}
    for k, v in req.cookies.items():
        req_cookies[k] = v.value if hasattr(v, 'value') else str(v)

    # 响应 Set-Cookie
    resp_cookies = {}
    if resp:
        for k, v in resp.cookies.items():
            # mitmproxy response cookies: (value, CookieAttrs)
            if isinstance(v, tuple):
                resp_cookies[k] = v[0]
            elif hasattr(v, 'value'):
                resp_cookies[k] = v.value
            else:
                resp_cookies[k] = str(v)

    # 查询参数
    query_params = {}
    for k, v in req.query.items():
        query_params[k] = v

    # URL-encoded form data
    req_form = {}
    if req.urlencoded_form:
        for k in req.urlencoded_form:
            req_form[k] = req.urlencoded_form[k]

    # 获取 App-Version header 用于选择解密密钥
    app_version = req.headers.get('App-Version')

    # 检查是否是 weicai 域名，尝试解密
    is_weicai = _is_weicai_url(req.pretty_url)
    req_body_decrypted = None
    resp_body_decrypted = None

    if is_weicai and req_body_text:
        req_body_decrypted = _try_decrypt_mexdin(req_body_text, app_version=app_version)

    if is_weicai and resp_body_text:
        resp_body_decrypted = _try_decrypt_mexdin(resp_body_text, app_version=app_version)

    result = {
        'index': flow_index,
        'method': req.method,
        'url': req.pretty_url,
        'status_code': resp.status_code if resp else None,
        'reason': resp.reason if resp else None,
        'duration_ms': duration_ms,
        'timestamp_start': datetime.datetime.fromtimestamp(
            req.timestamp_start, tz=datetime.timezone.utc
        ).isoformat() if req.timestamp_start else None,
        'is_weicai': is_weicai,
        'request': {
            'http_version': req.http_version,
            'headers': dict(req.headers),
            'cookies': req_cookies,
            'query_params': query_params,
            'form_data': req_form,
            'content_type': req.headers.get('Content-Type', ''),
            'body': _try_format_json(req_body_text) if req_body_text else None,
            'body_raw': req_body_text,
            'body_size': req_body_size,
            'body_decrypted': req_body_decrypted,  # 解密后的内容（仅 weicai）
        },
        'response': None,
    }

    if resp:
        result['response'] = {
            'http_version': resp.http_version,
            'status_code': resp.status_code,
            'reason': resp.reason,
            'headers': dict(resp.headers),
            'cookies': resp_cookies,
            'content_type': resp.headers.get('Content-Type', ''),
            'body': _try_format_json(resp_body_text) if resp_body_text else None,
            'body_raw': resp_body_text,
            'body_size': resp_body_size,
            'body_decrypted': resp_body_decrypted,  # 解密后的内容（仅 weicai）
        }

    return JsonResponse(result, json_dumps_params={'ensure_ascii': False})


@login_required
@require_POST
def clear_flows(request, instance_id):
    """无感清空流量 — 只记录时间戳，不停止实例、不删除文件"""
    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)
    instance.flow_cleared_at = timezone.now()
    instance.save(update_fields=['flow_cleared_at'])
    return redirect('view_flows', instance_id=instance_id)


@login_required
def export_flows(request, instance_id):
    """导出流量为 HAR 格式（包含完整请求/响应信息，weicai 域名自动解密）"""
    from mitmproxy import io as mio, http

    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)
    flow_path = instance.get_flow_path()

    if not os.path.exists(flow_path) or os.path.getsize(flow_path) == 0:
        return JsonResponse({'error': 'No flow data'}, status=404)

    try:
        entries = []
        with open(flow_path, 'rb') as f:
            reader = mio.FlowReader(f)
            for flow in reader.stream():
                if not isinstance(flow, http.HTTPFlow):
                    continue
                if not flow.response:
                    continue
                # 跳过清空时间之前的数据
                if instance.flow_cleared_at and flow.request.timestamp_start:
                    flow_time = datetime.datetime.fromtimestamp(
                        flow.request.timestamp_start, tz=datetime.timezone.utc
                    )
                    if flow_time <= instance.flow_cleared_at:
                        continue

                req = flow.request
                resp = flow.response

                # 请求体
                req_body_text, req_body_size = _safe_body_text(
                    req.content, req.headers.get('Content-Type', '')
                )
                # 响应体
                resp_body_text, resp_body_size = _safe_body_text(
                    resp.content, resp.headers.get('Content-Type', '')
                )

                # 检查是否是 weicai 域名，尝试解密
                is_weicai = _is_weicai_url(req.pretty_url)
                app_version = req.headers.get('App-Version')

                req_body_decrypted = None
                resp_body_decrypted = None
                try:
                    if is_weicai and req_body_text:
                        req_body_decrypted = _try_decrypt_mexdin(req_body_text, app_version=app_version)
                    if is_weicai and resp_body_text:
                        resp_body_decrypted = _try_decrypt_mexdin(resp_body_text, app_version=app_version)
                except Exception as e:
                    logger.debug(f'Decrypt failed for flow: {e}')

                # 耗时计算
                started = req.timestamp_start or 0
                req_end = req.timestamp_end or started
                resp_start = resp.timestamp_start or req_end
                resp_end = resp.timestamp_end or resp_start

                total_time = int((resp_end - started) * 1000) if started and resp_end else 0
                send_time = int((req_end - started) * 1000) if started and req_end else 0
                wait_time = int((resp_start - req_end) * 1000) if req_end and resp_start else 0
                receive_time = int((resp_end - resp_start) * 1000) if resp_start and resp_end else 0

                # 时间戳处理
                started_dt = ''
                if started and started > 0:
                    try:
                        started_dt = datetime.datetime.fromtimestamp(started, tz=datetime.timezone.utc).isoformat()
                    except (ValueError, OSError):
                        started_dt = ''

                # Cookie 处理 - 响应 Cookie 是 tuple 类型 (value, attrs)
                def extract_cookie_value(v):
                    if isinstance(v, tuple):
                        return str(v[0]) if v else ''
                    if hasattr(v, 'value'):
                        return str(v.value)
                    return str(v)

                req_cookies_list = []
                for k, v in req.cookies.items():
                    try:
                        req_cookies_list.append({'name': k, 'value': extract_cookie_value(v)})
                    except Exception:
                        pass

                resp_cookies_list = []
                for k, v in resp.cookies.items():
                    try:
                        resp_cookies_list.append({'name': k, 'value': extract_cookie_value(v)})
                    except Exception:
                        pass

                # HAR 1.2 标准格式
                entry = {
                    'startedDateTime': started_dt,
                    'time': total_time,
                    'timings': {
                        'blocked': -1,
                        'dns': -1,
                        'connect': -1,
                        'send': send_time,
                        'wait': wait_time,
                        'receive': receive_time,
                        'ssl': -1,
                    },
                    'request': {
                        'method': req.method,
                        'url': req.pretty_url,
                        'httpVersion': req.http_version,
                        'headers': [{'name': k, 'value': str(v)} for k, v in req.headers.items()],
                        'queryString': [{'name': k, 'value': str(v)} for k, v in req.query.items()],
                        'cookies': req_cookies_list,
                        'headersSize': -1,
                        'bodySize': req_body_size,
                    },
                    'response': {
                        'status': resp.status_code,
                        'statusText': resp.reason or '',
                        'httpVersion': resp.http_version,
                        'headers': [{'name': k, 'value': str(v)} for k, v in resp.headers.items()],
                        'cookies': resp_cookies_list,
                        'headersSize': -1,
                        'bodySize': resp_body_size,
                        'content': {
                            'size': resp_body_size,
                            'mimeType': resp.headers.get('Content-Type', '') or 'application/octet-stream',
                            'text': resp_body_decrypted or resp_body_text or '',
                        },
                        'redirectURL': resp.headers.get('Location', '') or '',
                    },
                    'cache': {},
                    'comment': '已解密 (MexDin AES-CBC)' if is_weicai and (req_body_decrypted or resp_body_decrypted) else '',
                }

                # 添加请求体内容 (postData)
                if req_body_size > 0 and req_body_text:
                    content_type = req.headers.get('Content-Type', '') or 'application/octet-stream'
                    entry['request']['postData'] = {
                        'mimeType': content_type,
                        'text': req_body_decrypted or req_body_text,
                    }
                    # 如果是表单数据，添加 params
                    if 'application/x-www-form-urlencoded' in content_type.lower():
                        try:
                            params = []
                            if req.urlencoded_form:
                                for k in req.urlencoded_form:
                                    params.append({'name': k, 'value': str(req.urlencoded_form[k])})
                            if params:
                                entry['request']['postData']['params'] = params
                        except Exception:
                            pass
                    # 如果是 multipart，添加 params
                    elif 'multipart/form-data' in content_type.lower():
                        try:
                            params = []
                            if req.multipart_form:
                                for k, v in req.multipart_form.items():
                                    params.append({'name': k, 'value': str(v.content if hasattr(v, 'content') else v)})
                            if params:
                                entry['request']['postData']['params'] = params
                        except Exception:
                            pass

                # 如果有解密内容，添加自定义字段保存原始加密数据
                if is_weicai and req_body_text and req_body_decrypted:
                    entry['request']['_encryptedText'] = req_body_text
                if is_weicai and resp_body_text and resp_body_decrypted:
                    entry['response']['_encryptedText'] = resp_body_text

                entries.append(entry)

        # HAR 1.2 标准格式
        har = {
            'log': {
                'version': '1.2',
                'creator': {
                    'name': 'mitm_manager',
                    'version': '1.0',
                    'comment': '',
                },
                'browser': {
                    'name': 'Mitmproxy',
                    'version': '12.0',
                    'comment': '',
                },
                'pages': [],
                'entries': entries,
                'comment': f'导出时间: {datetime.datetime.now().isoformat()}',
            }
        }

        response = JsonResponse(har, json_dumps_params={'ensure_ascii': False})
        filename = instance.flow_file.replace('.mitm', '')
        response['Content-Disposition'] = f'attachment; filename="{filename}.har"'
        return response

    except Exception as e:
        logger.error(f'Export HAR error: {e}', exc_info=True)
        return JsonResponse({'error': str(e)}, status=500)


# ──────────────── 证书 ────────────────

@login_required
def download_certificate(request, instance_id=None):
    """下载 mitmproxy CA 证书"""
    cert_paths = [
        os.path.expanduser('~/.mitmproxy/mitmproxy-ca-cert.pem'),
        os.path.expanduser('~/.mitmproxy/mitmproxy-ca-cert.p12'),
    ]

    if os.name == 'nt':
        cert_paths.insert(0, os.path.join(
            os.environ.get('USERPROFILE', ''), '.mitmproxy', 'mitmproxy-ca-cert.pem'
        ))

    for cert_path in cert_paths:
        if os.path.exists(cert_path):
            return FileResponse(
                open(cert_path, 'rb'),
                as_attachment=True,
                filename='mitmproxy-ca-cert.pem',
                content_type='application/x-pem-file',
            )

    return render(request, 'certificate.html', {
        'instance': None,
        'server_ip': '127.0.0.1',
        'error': '证书文件未找到。请先启动一个代理实例来生成证书，或手动运行 mitmdump 一次。',
    })


@login_required
def certificate_guide(request, instance_id=None):
    """证书安装引导"""
    instance = None
    if instance_id:
        instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)

    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        server_ip = s.getsockname()[0]
        s.close()
    except Exception:
        server_ip = '127.0.0.1'

    return render(request, 'certificate.html', {
        'instance': instance,
        'server_ip': server_ip,
        'error': None,
    })


# ──────────────── 状态 API ────────────────

@login_required
def instance_status_api(request, instance_id):
    """实例状态 API"""
    instance = get_object_or_404(MitmInstance, id=instance_id, user=request.user)
    status = get_instance_status(instance)
    return JsonResponse({
        'id': instance.id,
        'status': status,
        'proxy_port': instance.proxy_port,
        'web_port': instance.web_port,
        'flow_size_mb': instance.get_flow_size_mb(),
    })
