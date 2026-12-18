"""The whole API surface, in one file. Doc 04.

Base path `/api`. Guard letters from doc 04 appear beside each group:
`A` authenticated · `W` picker · `M` manager · `C` clocked in · `S` 1C secret.
"""

from django.contrib import admin
from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.accounts import views as accounts
from apps.catalog import views as catalog
from apps.integration import views as integration
from apps.notifications import views as notifications
from apps.orders import views as orders
from apps.picking import views as picking
from apps.reports import views as manager
from apps.returns import views as returns
from config.health import health_view

api = [
    # --- auth and shift — doc 04 §1 -------------------------------------
    path("api/auth/login", accounts.login_view),
    path("api/auth/logout", accounts.logout_view),
    path("api/auth/password", accounts.change_password_view),  # BR-85
    path("api/me", picking.MeView.as_view()),  # polled every 3 s — see picking.views
    # BR-51 over calendar months, for the picker's own profile. Not folded into
    # `/me`, which every phone polls every three seconds.
    path("api/me/activity", picking.my_activity_view),
    path("api/shifts/clock-in", accounts.clock_in_view),
    path("api/shifts/clock-out", accounts.clock_out_view),  # BR-04
    # --- orders and picking — doc 04 §2 (A W C) -------------------------
    path("api/orders", orders.OrderListView.as_view()),
    path("api/orders/<int:order_id>", orders.OrderDetailView.as_view()),
    path("api/positions/<int:position_id>/claim", picking.claim_view),
    path("api/positions/<int:position_id>/release", picking.release_view),  # BR-06
    path("api/positions/<int:position_id>/scan", picking.scan_view),
    path("api/positions/<int:position_id>/not-found", picking.not_found_view),
    path("api/positions/<int:position_id>/insufficient", picking.insufficient_view),
    # --- returns and return-to-shelf — doc 04 §3 (A W C) ----------------
    path("api/returns/identify", returns.identify_view),
    # BR-94: the same product, named instead of scanned, for goods that carry no
    # barcode at all — accumulators, today.
    path("api/returns/search", returns.search_products_view),
    path("api/returns/good", returns.good_return_view),
    path("api/returns/flawed", returns.flawed_return_view),
    path("api/flawed/shelf-found", returns.shelf_found_view),
    path("api/return-to-shelf", picking.ReturnToShelfView.as_view()),
    path("api/return-to-shelf/<int:task_id>/complete", picking.complete_return_task_view),
    # --- stock library — doc 04 §4 (A) ----------------------------------
    path("api/stock", orders.StockView.as_view()),
    # --- manager — doc 04 §5 (A M) --------------------------------------
    path("api/manager/dashboard", manager.DashboardView.as_view()),
    path("api/manager/pickers", manager.PickerListView.as_view()),
    path("api/manager/pickers/<int:user_id>", manager.PickerDetailView.as_view()),
    # The same months the picker sees in their own profile (BR-51).
    path("api/manager/pickers/<int:user_id>/activity", manager.picker_activity_view),
    # BR-95: somebody forgot their password, and there is no email to send a
    # link to. A manager issues a temporary one and reads it out.
    path(
        "api/manager/pickers/<int:user_id>/reset-password",
        manager.reset_password_view,
    ),
    path("api/manager/orders", manager.ManagerOrderListView.as_view()),
    # Doc 05 §3.4: expanding an order row. The picker's `/orders/:id` is guarded
    # by `IsClockedIn` and can never answer a manager.
    path("api/manager/orders/<int:order_id>", manager.ManagerOrderDetailView.as_view()),
    path("api/manager/orders/<int:order_id>/assign", manager.assign_order_view),
    path("api/manager/orders/<int:order_id>/priority", manager.set_priority_view),
    path("api/manager/positions/<int:position_id>/force-release", manager.force_release_view),
    # BR-88: the units are at the shelf and the code will not read. Not a
    # quantity override — the position closes at the quantity 1C asked for.
    path("api/manager/positions/<int:position_id>/complete", manager.manual_complete_view),
    path("api/manager/issues", manager.IssueListView.as_view()),
    path("api/manager/issues/<int:issue_id>/forward", manager.forward_issue_view),
    path("api/manager/flawed", returns.FlawedRegisterView.as_view()),
    path("api/manager/flawed/<int:item_id>/write-off", returns.write_off_view),
    # A mistaken report. D-12 rules out other *disposal* routes, not a picker
    # being wrong — see `returns.services.dismiss_flawed`.
    path("api/manager/flawed/<int:item_id>/not-flawed", returns.dismiss_flawed_view),
    path("api/manager/flawed/<int:item_id>/photo", returns.flawed_photo_view),
    path("api/manager/articles", catalog.ArticleListView.as_view()),
    path("api/manager/articles/<str:article_id>", catalog.set_department_view),
    # BR-89: 1C renumbered this product; the two numbers are one thing.
    path("api/manager/articles/<str:article_id>/renumbered", catalog.renumber_article_view),
    # Barcodes come from 1C (BR-37); nothing here adds, removes or imports one.
    # The export is the department mapping beside the codes the WMS holds.
    path("api/manager/barcodes/export", catalog.barcode_export_view),
    path("api/manager/reports", manager.report_view),
    path("api/manager/reports/export.xlsx", manager.report_xlsx_view),
    path("api/manager/reports/export.pdf", manager.report_pdf_view),
    # --- 1C — doc 04 §7 (S) ---------------------------------------------
    path("api/1c/webhook", integration.WebhookView.as_view()),
    path("api/1c/reconcile/open-orders", integration.ReconcileOpenOrdersView.as_view()),
    path("api/1c/reconcile/resync", integration.ResyncView.as_view()),
    # --- cross-cutting ---------------------------------------------------
    path("api/health", health_view),
    path("api/notifications", notifications.NotificationListView.as_view()),
    path("api/push/subscribe", notifications.push_subscribe_view),
]

urlpatterns = [
    *api,
    # doc 02 §3.4: the OpenAPI document is what generates the frontend's
    # TypeScript types, so a renamed field breaks the build instead of failing
    # silently at runtime.
    path("api/schema", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs", SpectacularSwaggerView.as_view(url_name="schema")),
    path("admin/", admin.site.urls),
]
