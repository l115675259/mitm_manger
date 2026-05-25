from django.urls import path
from . import views

urlpatterns = [
    path('', views.dashboard, name='dashboard'),

    # 认证
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),

    # 实例管理
    path('instance/create/', views.create_instance, name='create_instance'),
    path('instance/<int:instance_id>/start/', views.start_instance_view, name='start_instance'),
    path('instance/<int:instance_id>/stop/', views.stop_instance_view, name='stop_instance'),
    path('instance/<int:instance_id>/restart/', views.restart_instance_view, name='restart_instance'),
    path('instance/<int:instance_id>/delete/', views.delete_instance, name='delete_instance'),
    path('instance/<int:instance_id>/status/', views.instance_status_api, name='instance_status'),

    # 流量
    path('instance/<int:instance_id>/flows/', views.view_flows, name='view_flows'),
    path('instance/<int:instance_id>/flows/<int:flow_index>/', views.flow_detail, name='flow_detail'),
    path('instance/<int:instance_id>/flows/clear/', views.clear_flows, name='clear_flows'),
    path('instance/<int:instance_id>/flows/export/', views.export_flows, name='export_flows'),

    # 带宽限制
    path('instance/<int:instance_id>/throttle/', views.get_throttle, name='get_throttle'),
    path('instance/<int:instance_id>/throttle/set/', views.set_throttle, name='set_throttle'),
    path('instance/<int:instance_id>/throttle/status/', views.get_throttle_status, name='get_throttle_status'),
    path('instance/<int:instance_id>/log/', views.view_log, name='view_log'),

    # 证书
    path('certificate/', views.certificate_guide, name='certificate'),
    path('certificate/<int:instance_id>/', views.certificate_guide, name='certificate_for_instance'),
    path('certificate/<int:instance_id>/download/', views.download_certificate, name='download_certificate'),
    path('cert-download/', views.download_certificate, name='download_certificate'),
]
