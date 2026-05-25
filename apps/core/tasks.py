import os
from datetime import timedelta
from django.utils import timezone
from django.conf import settings
from .models import MitmInstance


def cleanup_old_flows():
    """
    清理过期流量文件 - 只删除文件，不修改实例状态
    注意：不能停止用户正在运行的实例，只能由用户在网页中手动控制
    """
    cutoff = timezone.now() - timedelta(days=settings.FLOW_RETENTION_DAYS)
    instances = MitmInstance.objects.filter(created_at__lt=cutoff)

    deleted_count = 0
    for instance in instances:
        # 不再停止运行中的实例 - 只能由用户在网页中手动控制
        flow_path = instance.get_flow_path()
        if os.path.exists(flow_path):
            try:
                os.remove(flow_path)
                deleted_count += 1
            except Exception as e:
                print(f"Failed to delete {flow_path}: {e}")

        # Clean up associated throttle config
        try:
            instance.remove_throttle_config()
        except Exception:
            pass

        # Clean up instance log
        try:
            log_path = instance.get_log_path()
            if os.path.exists(log_path):
                os.remove(log_path)
        except Exception:
            pass

        # Clean up per-instance mitmproxy confdir
        import shutil
        confdir = os.path.join(settings.BASE_DIR, '.mitmproxy_conf', str(instance.id))
        if os.path.exists(confdir):
            try:
                shutil.rmtree(confdir, ignore_errors=True)
            except Exception:
                pass

    print(f"Cleaned up {deleted_count} old flow files")


def cleanup_large_flows():
    """
    清理超大流量文件 - 只删除文件，不修改实例状态
    注意：不能停止用户正在运行的实例，只能由用户在网页中手动控制
    """
    instances = MitmInstance.objects.filter(status='running')

    deleted_count = 0
    for instance in instances:
        size_mb = instance.get_flow_size_mb()
        if size_mb > settings.FLOW_MAX_SIZE_MB:
            # 不再停止实例 - 只能由用户在网页中手动控制
            # 清空流量时间戳，让视图层跳过旧数据
            instance.flow_cleared_at = timezone.now()
            instance.save(update_fields=['flow_cleared_at'])

            flow_path = instance.get_flow_path()
            if os.path.exists(flow_path):
                try:
                    os.remove(flow_path)
                    deleted_count += 1
                except Exception as e:
                    print(f"Failed to delete {flow_path}: {e}")

    print(f"Cleaned up {deleted_count} oversized flow files")


def sync_instance_status():
    """
    同步所有实例的真实运行状态
    注意：只读取状态，不自动停止实例 - 用户需在网页中手动控制
    """
    updated = 0
    for instance in MitmInstance.objects.filter(status='running'):
        old_status = instance.status
        # 使用温和模式检查，但不要自动停止实例
        instance.sync_status(aggressive=False)
        if instance.status != old_status:
            updated += 1
    print(f"Synced instance statuses, {updated} changed")
