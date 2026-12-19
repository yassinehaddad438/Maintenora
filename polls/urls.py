from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="index"),
    path("equipements/", views.equipment_list, name="equipment_list"),
    path("equipements/<int:equipment_id>/supprimer/", views.equipment_delete, name="equipment_delete"),
    path("equipements/<int:equipment_id>/", views.equipment_detail, name="equipment_detail"),
    path("tickets/", views.ticket_list, name="ticket_list"),
    path("tickets/<int:ticket_id>/statut/", views.ticket_status, name="ticket_status"),
    path("entretiens/", views.maintenance_list, name="maintenance_list"),
    path("entretiens/<int:maintenance_id>/statut/", views.maintenance_status, name="maintenance_status"),

    # breakdown workflow
    path("accueil/", views.post_login, name="post_login"),
    path("signaler/", views.report_panne, name="report_panne"),
    path("mes-signalements/", views.my_reports, name="my_reports"),
    path("technicien/", views.technician_inbox, name="technician_inbox"),
    path("tickets/<int:ticket_id>/", views.ticket_detail, name="ticket_detail"),
    path("tickets/<int:ticket_id>/accepter/", views.ticket_accept, name="ticket_accept"),
    path("tickets/<int:ticket_id>/refuser/", views.ticket_reject, name="ticket_reject"),
    path("tickets/<int:ticket_id>/note/", views.ticket_note, name="ticket_note"),
    path("tickets/<int:ticket_id>/resoudre/", views.ticket_resolve, name="ticket_resolve"),
]
