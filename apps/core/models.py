import json
import os
import sys
from django.db import models
from django.conf import settings
from django.contrib.auth.models import User


class MitmInstance(models.Model):
    STATUS_CHOICES = [
        ('stopped', '已停止'),
        ('starting', '启动中'),
        ('running', '运行中'),
        ('error', '异常'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='mitm_instances')
    name = models.CharField('实例名称', max_length=100, default='默认实例')
    proxy_port = models.IntegerField('代理端口', unique=True)
    web_port = models.IntegerField('Web端口', unique=True)
    flow_file = models.CharField('流量文件名', max_length=255)
    process_pid = models.IntegerField('进程PID', null=True, blank=True)
    mitm_token = models.CharField('认证Token', max_length=64, null=True, blank=True)
    status = models.CharField('状态', max_length=20, choices=STATUS_CHOICES, default='stopped')
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    last_started_at = models.DateTimeField('最后启动时间', null=True, blank=True)
    flow_cleared_at = models.DateTimeField('流量清空时间', null=True, blank=True)
    throttle_enabled = models.BooleanField('带宽限制', default=False)
    throttle_upload_kbps = models.IntegerField('上行限速(Kbps)', default=0)
    throttle_download_kbps = models.IntegerField('下行限速(Kbps)', default=0)
    packet_loss_enabled = models.BooleanField('丢包模拟', default=False)
    upload_loss_rate = models.FloatField('上行丢包率', default=0.0)
    download_loss_rate = models.FloatField('下行丢包率', default=0.0)

    class Meta:
        ordering = ['-created_at']
        verbose_name = '代理实例'
        verbose_name_plural = '代理实例'

    def __str__(self):
        return f'{self.user.username}-{self.name}(:{self.proxy_port})'

    def get_flow_dir(self):
        path = os.path.join(settings.BASE_DIR, 'flows')
        os.makedirs(path, exist_ok=True)
        return path

    def get_flow_path(self):
        return os.path.join(self.get_flow_dir(), self.flow_file)

    def get_flow_size_mb(self):
        path = self.get_flow_path()
        if os.path.exists(path):
            return os.path.getsize(path) / (1024 * 1024)
        return 0

    def get_throttle_config_path(self):
        path = os.path.join(settings.BASE_DIR, 'throttle_configs')
        os.makedirs(path, exist_ok=True)
        return os.path.join(path, f'instance_{self.id}.json')

    def write_throttle_config(self):
        config_path = self.get_throttle_config_path()
        cfg = {
            'enabled': self.throttle_enabled,
            'upload_kbps': self.throttle_upload_kbps,
            'download_kbps': self.throttle_download_kbps,
            'packet_loss_enabled': self.packet_loss_enabled,
            'upload_loss_rate': self.upload_loss_rate,
            'download_loss_rate': self.download_loss_rate,
            'shape_tick_ms': 50,
            'shape_burst_kb': 0,
        }
        tmp_path = config_path + '.tmp'
        with open(tmp_path, 'w') as f:
            json.dump(cfg, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, config_path)

    def remove_throttle_config(self):
        config_path = self.get_throttle_config_path()
        if os.path.exists(config_path):
            os.remove(config_path)

    def get_log_path(self):
        path = os.path.join(settings.BASE_DIR, 'logs')
        os.makedirs(path, exist_ok=True)
        return os.path.join(path, f'instance_{self.id}.log')

    def is_process_alive(self):
        """
        检查进程是否存活，宽松检查避免误判
        优先使用 Windows tasklist 命令，更可靠
        """
        if not self.process_pid:
            return False

        # Windows 平台优先使用 tasklist 命令，更可靠
        if sys.platform == 'win32':
            import subprocess
            try:
                result = subprocess.run(
                    ['tasklist', '/FI', f'PID eq {self.process_pid}', '/NH'],
                    capture_output=True, text=True, timeout=5,
                )
                if str(self.process_pid) in result.stdout:
                    return True
            except (subprocess.TimeoutExpired, Exception):
                pass
            # tasklist 检查失败，返回 True 保持实例运行状态（保守策略）
            return True

        # 非 Windows 平台使用 psutil
        try:
            import psutil
            # 简单检查：PID 是否存在
            if not psutil.pid_exists(self.process_pid):
                return False

            # 进一步检查进程名或命令行
            try:
                proc = psutil.Process(self.process_pid)
                proc_name = proc.name().lower()
                # mitmdump 可能通过 python.exe 启动
                if 'mitmdump' in proc_name or 'python' in proc_name:
                    return True
                # 检查命令行是否包含 mitmdump
                try:
                    cmdline = ' '.join(proc.cmdline()).lower()
                    if 'mitmdump' in cmdline:
                        return True
                except (psutil.AccessDenied, psutil.NoSuchProcess):
                    pass
                # 进程存在但不是 mitmdump，可能是 PID 重用，保守返回 True
                return True
            except psutil.NoSuchProcess:
                return False
            except psutil.AccessDenied:
                # 权限不足，假设 PID 存在就是我们的进程
                return True
        except ImportError:
            # 没有 psutil，用 os.kill 检查
            try:
                os.kill(self.process_pid, 0)
                return True
            except (OSError, ProcessLookupError):
                return False

    def sync_status(self, aggressive=False):
        """
        同步实例状态。默认温和模式，避免误判导致实例状态错误变为 stopped。
        注意：系统任何动作都不能私自关闭代理服务实例状态，只能由用户在网页中开关状态。

        Args:
            aggressive: 强制模式，严格检查进程状态（用于停止服务等场景）
        """
        if self.status == 'running':
            # 温和模式：完全信任 is_process_alive 的返回结果
            # Windows 平台 tasklist 检查失败时会返回 True（保守策略）
            # 这样即使进程真的死了，也保持 running 状态，让用户在网页中手动处理
            alive = self.is_process_alive()
            if not alive and aggressive:
                # 只有强制模式下才更新状态为 stopped
                self.status = 'stopped'
                self.process_pid = None
                self.save(update_fields=['status', 'process_pid'])
            # 温和模式下，即使检查为 False 也不改变状态
        return self.status
