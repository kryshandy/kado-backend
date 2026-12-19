from django.urls import path

from . import views

# Adresse publique et stable : /api/partner/v1/. Un changement incompatible ira dans /v2/.
urlpatterns = [
    path('status', views.StatusView.as_view()),
    path('sales', views.SalesView.as_view()),
    path('sales/import', views.ImportView.as_view()),
    path('sales/signed', views.SignedSalesView.as_view()),
    path('sales/<str:reference>', views.SaleView.as_view()),
    path('sales/<str:reference>/refund', views.RefundView.as_view()),
    path('clients/lookup', views.ClientView.as_view()),
    path('rewards/redeem', views.RedeemView.as_view()),
    path('rewards/<uuid:reward_id>/deliver', views.DeliverView.as_view()),
    path('terminals', views.TerminalView.as_view()),
]
