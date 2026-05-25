"""Django 管理命令：停止所有 mitmdump 子进程"""
from django.core.management.base import BaseCommand
from apps.core.mitm_controller import kill_all_remaining


class Command(BaseCommand):
    help = '停止所有残留的 mitmdump 代理进程'

    def handle(self, *args, **options):
        kill_all_remaining()
        self.stdout.write(self.style.SUCCESS('所有 mitmdump 进程已停止'))
