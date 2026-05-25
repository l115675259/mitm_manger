import os
import sys
import json
import subprocess
import logging
import shutil
import threading

from django.conf import settings

logger = logging.getLogger(__name__)

PID_FILE = os.path.join(settings.BASE_DIR, '.mitm_pids.json')


def _save_pid(instance_id, pid):
    """保存 mitmdump PID 到文件"""
    pids = _load_pids()
    pids[str(instance_id)] = pid
    with open(PID_FILE, 'w') as f:
        json.dump(pids, f)


def _remove_pid(instance_id):
    """移除 PID 记录"""
    pids = _load_pids()
    pids.pop(str(instance_id), None)
    with open(PID_FILE, 'w') as f:
        json.dump(pids, f)


def _load_pids():
    """加载 PID 文件"""
    if os.path.exists(PID_FILE):
        try:
            with open(PID_FILE, 'r') as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return {}
    return {}


def kill_all_remaining():
    """杀掉 PID 文件中所有残留的 mitmdump 进程"""
    pids = _load_pids()
    for inst_id, pid in pids.items():
        try:
            if sys.platform == 'win32':
                subprocess.run(
                    ['taskkill', '/F', '/T', '/PID', str(pid)],
                    capture_output=True, timeout=10,
                )
            else:
                import signal
                os.kill(pid, signal.SIGTERM)
            logger.info(f'Cleanup: killed mitmdump instance={inst_id} pid={pid}')
        except Exception:
            pass

    # 清空 PID 文件
    with open(PID_FILE, 'w') as f:
        json.dump({}, f)

    # 同步数据库状态（使用强制模式，因为是停止服务场景）
    try:
        from .models import MitmInstance
        for inst in MitmInstance.objects.filter(status='running'):
            inst.sync_status(aggressive=True)
    except Exception:
        pass

    # 清理已删除实例的遗弃 throttle 配置
    throttle_dir = os.path.join(settings.BASE_DIR, 'throttle_configs')
    if os.path.exists(throttle_dir):
        try:
            active_ids = set(
                MitmInstance.objects.values_list('id', flat=True)
            )
            for fname in os.listdir(throttle_dir):
                if fname.startswith('instance_') and fname.endswith('.json'):
                    try:
                        inst_id = int(
                            fname.replace('instance_', '').replace('.json', '')
                        )
                        if inst_id not in active_ids:
                            os.remove(os.path.join(throttle_dir, fname))
                            logger.info(
                                f'Cleaned orphan throttle config: {fname}'
                            )
                    except (ValueError, OSError):
                        pass
        except Exception:
            pass


def _find_mitmdump() -> str:
    """查找 mitmdump 可执行文件路径"""
    mitmdump = shutil.which('mitmdump')
    if mitmdump:
        return mitmdump

    scripts_dir = os.path.join(sys.prefix, 'Scripts')
    candidates = ['mitmdump.exe', 'mitmdump.cmd', 'mitmdump']
    for c in candidates:
        path = os.path.join(scripts_dir, c)
        if os.path.isfile(path):
            return path

    user_scripts = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'Programs', 'Python',
                                f'Python{sys.version_info.major}{sys.version_info.minor}', 'Scripts')
    for c in candidates:
        path = os.path.join(user_scripts, c)
        if os.path.isfile(path):
            return path

    raise FileNotFoundError('mitmdump not found. Install mitmproxy: pip install mitmproxy')


def start_instance(instance) -> bool:
    """启动 mitmdump 代理实例"""
    from .models import MitmInstance

    if not isinstance(instance, MitmInstance):
        return False

    if instance.status == 'running' and instance.is_process_alive():
        logger.warning(f'Instance {instance.id} already running (pid={instance.process_pid})')
        return False

    if instance.process_pid and not instance.is_process_alive():
        instance.process_pid = None

    mitmdump_path = _find_mitmdump()
    flow_path = instance.get_flow_path()
    flow_dir = instance.get_flow_dir()

    os.makedirs(flow_dir, exist_ok=True)

    flow_path_fwd = flow_path.replace('\\', '/')
    confdir = os.path.join(settings.BASE_DIR, '.mitmproxy_conf', str(instance.id)).replace('\\', '/')
    os.makedirs(confdir, exist_ok=True)

    cmd = [
        mitmdump_path,
        '--listen-port', str(instance.proxy_port),
        '--set', f'confdir={confdir}',
        '--set', f'flow_detail=2',
        '--set', f'save_stream_file={flow_path_fwd}',
    ]

    if instance.mitm_token:
        cmd.extend(['--set', f'proxyauth=mitm:{instance.mitm_token}'])

    # Inject bandwidth throttle addon
    addon_path = os.path.join(
        settings.BASE_DIR, 'apps', 'core', 'addons', 'bandwidth_throttle.py'
    )
    if os.path.exists(addon_path):
        config_path = instance.get_throttle_config_path()
        os.makedirs(os.path.dirname(config_path), exist_ok=True)
        instance.write_throttle_config()
        cmd.extend(['-s', addon_path, '--set', f'throttle_config_path={config_path}'])

    logger.info(f'Starting instance {instance.id}: {" ".join(cmd)}')

    log_path = instance.get_log_path()

    try:
        if sys.platform == 'win32':
            # CREATE_NEW_PROCESS_GROUP: 可以用 taskkill /T 杀进程树
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        else:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )

        # Background thread: pipe stderr to log file
        def _pipe_stderr(proc, path):
            with open(path, 'a', encoding='utf-8', errors='replace') as lf:
                for line in proc.stderr:
                    try:
                        text = line.decode('utf-8', errors='replace')
                    except Exception:
                        text = str(line)
                    lf.write(text)
                    lf.flush()

        t = threading.Thread(target=_pipe_stderr, args=(process, log_path), daemon=True)
        t.start()

        _save_pid(instance.id, process.pid)
        instance.process_pid = process.pid
        instance.status = 'running'
        from django.utils import timezone
        instance.last_started_at = timezone.now()
        instance.save(update_fields=['process_pid', 'status', 'last_started_at'])

        logger.info(f'Instance {instance.id} started with pid={process.pid}')
        return True

    except Exception as e:
        logger.error(f'Failed to start instance {instance.id}: {e}')
        instance.status = 'error'
        instance.save(update_fields=['status'])
        return False


def stop_instance(instance) -> bool:
    """停止 mitmdump 代理实例"""
    from .models import MitmInstance

    if not isinstance(instance, MitmInstance):
        return False

    if not instance.process_pid:
        instance.status = 'stopped'
        instance.save(update_fields=['status'])
        return True

    try:
        pid = instance.process_pid

        if sys.platform == 'win32':
            subprocess.run(
                ['taskkill', '/F', '/T', '/PID', str(pid)],
                capture_output=True, timeout=10,
            )
        else:
            import signal
            try:
                os.killpg(os.getpgid(pid), signal.SIGTERM)
            except ProcessLookupError:
                pass

        _remove_pid(instance.id)
        instance.process_pid = None
        instance.status = 'stopped'
        instance.save(update_fields=['process_pid', 'status'])
        logger.info(f'Instance {instance.id} stopped (was pid={pid})')
        return True

    except Exception as e:
        logger.error(f'Failed to stop instance {instance.id}: {e}')
        instance.status = 'error'
        instance.save(update_fields=['status'])
        return False


def restart_instance(instance) -> bool:
    """重启实例"""
    stop_instance(instance)
    import time
    time.sleep(1)
    return start_instance(instance)


def get_instance_status(instance) -> str:
    """获取实例真实状态（检查进程是否存活）"""
    instance.sync_status()
    return instance.status
