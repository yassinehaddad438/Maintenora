from django.conf import settings
from django.db import models
from django.utils import timezone


def format_duration(delta):
    if delta is None:
        return "—"
    minutes = int(delta.total_seconds() // 60)
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    if days:
        return f"{days} j {hours} h"
    if hours:
        return f"{hours} h {mins:02d} min"
    return f"{mins} min"


class Equipment(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Actif"
        DOWN = "down", "En panne"
        MAINTENANCE = "maintenance", "En maintenance"
        RETIRED = "retired", "Hors service"

    name = models.CharField("Nom", max_length=120)
    category = models.CharField("Catégorie", max_length=80)
    serial_number = models.CharField("N° de série", max_length=100, blank=True)
    location = models.CharField("Emplacement", max_length=120)
    purchase_date = models.DateField("Date d'acquisition", null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def unresolved_tickets(self):
        return [
            ticket for ticket in self.tickets.all()
            if ticket.status != Ticket.Status.DONE
        ]

    @property
    def overdue_maintenance_count(self):
        today = timezone.localdate()
        return sum(
            maintenance.status == Maintenance.Status.MISSED
            or (
                maintenance.status == Maintenance.Status.PLANNED
                and maintenance.due_date <= today
            )
            for maintenance in self.maintenances.all()
        )

    @property
    def health_score(self):
        ticket_penalties = {
            Ticket.Priority.HIGH: 25,
            Ticket.Priority.NORMAL: 15,
            Ticket.Priority.LOW: 10,
        }
        unresolved_ticket_penalty = sum(
            ticket_penalties.get(ticket.priority, 15)
            for ticket in self.unresolved_tickets
        )
        return max(0, 100 - unresolved_ticket_penalty - self.overdue_maintenance_count * 15)

    @property
    def health_band(self):
        if self.health_score >= 80:
            return "good"
        if self.health_score >= 50:
            return "watch"
        return "critical"

    @property
    def highest_active_priority_display(self):
        priorities = {ticket.priority for ticket in self.unresolved_tickets}
        if Ticket.Priority.HIGH in priorities:
            return Ticket.Priority.HIGH.label
        if Ticket.Priority.NORMAL in priorities:
            return Ticket.Priority.NORMAL.label
        if Ticket.Priority.LOW in priorities:
            return Ticket.Priority.LOW.label
        return "Aucune"


class Ticket(models.Model):
    class Priority(models.TextChoices):
        LOW = "low", "Faible"
        NORMAL = "normal", "Normale"
        HIGH = "high", "Urgente"

    class Status(models.TextChoices):
        OPEN = "open", "Ouvert"
        IN_PROGRESS = "in_progress", "En cours"
        DONE = "done", "Terminé"

    equipment = models.ForeignKey(Equipment, on_delete=models.CASCADE, related_name="tickets", verbose_name="Équipement")
    title = models.CharField("Titre", max_length=160)
    description = models.TextField("Description", blank=True)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    reported_at = models.DateTimeField("Signalée le", default=timezone.now)
    resolved_at = models.DateTimeField("Résolue le", null=True, blank=True)

    # --- breakdown workflow ---
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="reported_tickets", verbose_name="Signalée par",
    )
    technician = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="assigned_tickets", verbose_name="Technicien",
    )
    accepted_at = models.DateTimeField("Prise en charge le", null=True, blank=True)
    resolution_notes = models.TextField("Réparation effectuée", blank=True)

    class Meta:
        ordering = ["-reported_at"]

    def __str__(self):
        return self.title

    @property
    def response_time_display(self):
        if not self.accepted_at:
            return "—"
        return format_duration(self.accepted_at - self.reported_at)

    @property
    def resolution_time_display(self):
        if not self.resolved_at:
            return "—"
        return format_duration(self.resolved_at - self.reported_at)


class TicketUpdate(models.Model):
    """One line of the repair timeline: reported, accepted, refused, note, done."""

    class Action(models.TextChoices):
        REPORTED = "reported", "Signalée"
        ACCEPTED = "accepted", "Acceptée"
        REJECTED = "rejected", "Refusée"
        NOTE = "note", "Note"
        DONE = "done", "Résolue"

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="updates")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.ticket_id} · {self.action}"


class TechnicianProfile(models.Model):
    """Telegram handle used to tag a technician in the group."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="technician_profile",
    )
    telegram_username = models.CharField(
        "Username Telegram", max_length=64, blank=True, help_text="Sans le @",
    )

    def __str__(self):
        return self.user.get_username()


class Maintenance(models.Model):
    class Status(models.TextChoices):
        PLANNED = "planned", "Planifié"
        DONE = "done", "Effectué"
        MISSED = "missed", "En retard"

    equipment = models.ForeignKey(Equipment, on_delete=models.CASCADE, related_name="maintenances", verbose_name="Équipement")
    title = models.CharField("Intervention", max_length=160)
    due_date = models.DateField("Échéance")
    interval_days = models.PositiveIntegerField("Fréquence (jours)", default=30)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PLANNED)
    notes = models.TextField("Notes", blank=True)
    is_recurring = models.BooleanField(default=False)

    class Meta:
        ordering = ["due_date"]
        constraints = [
            models.UniqueConstraint(
                fields=["equipment", "title", "due_date"],
                condition=models.Q(status__in=["planned", "missed"]),
                name="unique_planned_maintenance_per_equipment_date",
            ),
        ]

    def __str__(self):
        return f"{self.title} - {self.equipment.name}"
