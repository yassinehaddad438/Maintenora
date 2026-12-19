from django.contrib import admin

from .models import Equipment, Maintenance, Ticket



@admin.register(Equipment)
class EquipmentAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "location", "status")
    list_filter = ("status", "category")


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ("title", "equipment", "priority", "status", "reported_at")
    list_filter = ("status", "priority")


@admin.register(Maintenance)
class MaintenanceAdmin(admin.ModelAdmin):
    list_display = ("title", "equipment", "due_date", "status")
    list_filter = ("status",)

from .models import TechnicianProfile
admin.site.register(TechnicianProfile)