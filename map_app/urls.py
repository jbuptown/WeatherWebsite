from django.urls import path
from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('api/points/', views.get_points, name='get_points'),
    path('api/points/add/', views.add_point, name='add_point'),
    path('api/points/<int:point_id>/delete/', views.delete_point, name='delete_point'),
    path('api/predict/', views.predict_trajectory, name='predict_trajectory'),
    path('api/predict/start/', views.predict_start, name='predict_start'),
    path('api/predict/status/<str:job_id>/', views.predict_status, name='predict_status'),
    path('api/airways/fpln/<str:layer>/<int:z>/<int:x>/<int:y>/', views.fpln_tile, name='fpln_tile'),
]
