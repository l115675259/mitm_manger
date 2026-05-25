from django.contrib import admin
from django.contrib.auth.models import User
from .models import MitmInstance


class MitmInstanceInline(admin.StackedInline):
    model = MitmInstance
    can_delete = False
    verbose_name_plural = 'Mitmproxy实例'


class UserAdmin(admin.ModelAdmin):
    inlines = [MitmInstanceInline]


admin.site.unregister(User)
admin.site.register(User, UserAdmin)
admin.site.register(MitmInstance)