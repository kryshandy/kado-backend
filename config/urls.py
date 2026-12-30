from django.db import connection
from django.http import JsonResponse
from django.urls import include, path

from accounts import views as accounts
from activity import views as activity
from backoffice import views as backoffice
from ledger import views as ledger
from loyalty import views as loyalty
from merchants import views as merchants
from offline import views as offline
from partner import views as partner
from reminders import views as reminders
from sharing import views as sharing


def health(_request):
    connection.ensure_connection()
    return JsonResponse({'status': 'up'})


api = [
    # Connexion
    path('auth/code', accounts.SendCodeView.as_view()),
    path('auth/login', accounts.LoginView.as_view()),
    path('auth/team/code', accounts.SendTeamCodeView.as_view()),
    path('auth/team/login', accounts.TeamLoginView.as_view()),
    path('auth/refresh', accounts.RefreshView.as_view()),
    path('auth/logout', accounts.LogoutView.as_view()),
    # Client
    path('me', accounts.MeView.as_view()),
    path('me/cards', ledger.MyCardsView.as_view()),
    path('me/history', ledger.MyHistoryView.as_view()),
    path('me/devices', offline.MyDevicesView.as_view()),
    path('me/devices/<str:device_id>/revoke', offline.RevokeMyDeviceView.as_view()),
    path('me/export', ledger.ExportView.as_view()),
    path('me/shops/<uuid:merchant_id>/sharing', sharing.SharingView.as_view()),
    path('me/rewards/<uuid:reward_id>/show', ledger.ShowRewardView.as_view()),
    path('me/rewards/<uuid:reward_id>/confirm', ledger.ConfirmRewardView.as_view()),
    path('me/reminders', reminders.RemindersView.as_view()),
    path('me/reminders/browsers', reminders.SubscriptionsView.as_view()),
    path('me/activity', activity.MyActivityView.as_view()),
    path('me/receipts', partner.MyReceiptsView.as_view()),
    path('scan', ledger.ScanView.as_view()),
    path('shops', merchants.ShopsView.as_view()),
    path('merchants', merchants.CreateMerchantView.as_view()),
    # Caisse
    path('cashier/tickets', ledger.TicketView.as_view()),
    path('cashier/tickets/<uuid:ticket_id>', ledger.TicketStatusView.as_view()),
    path('cashier/rewards', ledger.ReserveRewardView.as_view()),
    path('cashier/rewards/<uuid:reward_id>', ledger.RewardStatusView.as_view()),
    path('cashier/rewards/<uuid:reward_id>/deliver', ledger.DeliverRewardView.as_view()),
    path('cashier/credits', offline.CreditClientView.as_view()),
    path('cashier/sync', offline.SyncView.as_view()),
    # Commerçant
    path('merchant', merchants.MyMerchantView.as_view()),
    path('merchant/statistics', merchants.StatisticsView.as_view()),
    path('merchant/activity', activity.MerchantActivityView.as_view()),
    path('merchant/stores', merchants.StoresView.as_view()),
    path('merchant/stores/<uuid:store_id>', merchants.StoreView.as_view()),
    path('merchant/team', merchants.TeamView.as_view()),
    path('merchant/team/<uuid:staff_id>', merchants.TeamMemberView.as_view()),
    path('merchant/transactions', ledger.ShopTransactionsView.as_view()),
    path('merchant/transactions/<uuid:transaction_id>/reverse', ledger.ReverseView.as_view()),
    path('merchant/clients', sharing.ShopClientsView.as_view()),
    path('merchant/programs', loyalty.ProgramsView.as_view()),
    path('merchant/programs/preview', loyalty.PreviewView.as_view()),
    path('merchant/programs/<uuid:program_id>', loyalty.ProgramView.as_view()),
    path('merchant/terminals', offline.TerminalsView.as_view()),
    path('merchant/terminals/<str:device_id>/revoke', offline.RevokeTerminalView.as_view()),
    path('merchant/api-keys', partner.MerchantKeysView.as_view()),
    path('merchant/api-keys/<uuid:key_id>/revoke', partner.RevokeMerchantKeyView.as_view()),
    path('merchant/sales/import', partner.MerchantImportView.as_view()),
    # Équipe Kado
    path('admin/overview', backoffice.OverviewView.as_view()),
    path('admin/activity', activity.TeamActivityView.as_view()),
    path('admin/merchants', backoffice.MerchantsView.as_view()),
    path('admin/merchants/<uuid:merchant_id>/status', backoffice.MerchantStatusView.as_view()),
    path('admin/merchants/<uuid:merchant_id>/plan', backoffice.MerchantPlanView.as_view()),
    path('admin/clients/search', backoffice.ClientSearchView.as_view()),
    path('admin/clients/<uuid:user_id>/status', backoffice.ClientStatusView.as_view()),
    path('admin/transactions', backoffice.TransactionsView.as_view()),
    path('admin/transactions/<uuid:transaction_id>/reverse', backoffice.ReverseTransactionView.as_view()),
    path('admin/alerts', backoffice.AlertsView.as_view()),
    path('admin/alerts/<uuid:alert_id>/resolve', backoffice.ResolveAlertView.as_view()),
    path('admin/devices', backoffice.DevicesView.as_view()),
    path('admin/team', backoffice.TeamView.as_view()),
    path('admin/devices/<str:device_id>/revoke', backoffice.RevokeDeviceView.as_view()),
    path('admin/api-keys', partner.AdminKeysView.as_view()),
    path('admin/api-keys/<uuid:key_id>/revoke', partner.RevokeAdminKeyView.as_view()),
    path('admin/audit', backoffice.AuditView.as_view()),
]

urlpatterns = [path('health', health), path('api/v1/', include(api)), path('api/partner/v1/', include('partner.urls'))]

handler404, handler500 = 'common.pages.not_found', 'common.pages.broken'
