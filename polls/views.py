from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import EquipmentForm, MaintenanceForm, ReportPanneForm, TicketForm
from .models import Equipment, Maintenance, Ticket, TicketUpdate
from .notifications import notify_new_ticket, notify_rejected

MEDICAL = "medical_staff"
TECHNICIAN = "technician"

PRIORITY_ORDER = Case(
    When(priority=Ticket.Priority.HIGH, then=Value(0)),
    When(priority=Ticket.Priority.NORMAL, then=Value(1)),
    default=Value(2),
    output_field=IntegerField(),
)


# ---------------------------------------------------------------- roles

def has_role(user, group):
    return user.is_superuser or user.groups.filter(name=group).exists()


def role_required(group):
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not has_role(request.user, group):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


def superuser_required(view):
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


@login_required
def post_login(request):
    if request.user.is_superuser:
        return redirect("index")
    if has_role(request.user, TECHNICIAN):
        return redirect("technician_inbox")
    if has_role(request.user, MEDICAL):
        return redirect("report_panne")
    logout(request)
    messages.error(request, "Votre compte n'a pas encore de rôle. Contactez l'administrateur.")
    return redirect("login")


# ---------------------------------------------------------------- existing views

@superuser_required
def dashboard(request):
    today = timezone.localdate()
    equipment = Equipment.objects.prefetch_related("tickets", "maintenances")
    open_tickets = Ticket.objects.exclude(status=Ticket.Status.DONE)
    overdue_maintenance = Maintenance.objects.filter(
        due_date__lte=today,
    ).exclude(status=Maintenance.Status.DONE).select_related("equipment").order_by("due_date")
    upcoming_maintenance = Maintenance.objects.filter(
        due_date__gt=today,
    ).exclude(status=Maintenance.Status.DONE).order_by("due_date")[:8]
    return render(request, "polls/dashboard.html", {
        "equipment": equipment,
        "open_tickets": open_tickets,
        "overdue_maintenance": overdue_maintenance,
        "upcoming_maintenance": upcoming_maintenance,
    })


@superuser_required
def equipment_list(request):
    if request.method == "POST":
        form = EquipmentForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Équipement ajouté.")
            return redirect("equipment_list")
    else:
        form = EquipmentForm()

    equipment = Equipment.objects.all()
    search = request.GET.get("q", "").strip()
    category = request.GET.get("category", "")
    location = request.GET.get("location", "")
    status = request.GET.get("status", "")
    if search:
        equipment = equipment.filter(
            Q(name__icontains=search)
            | Q(serial_number__icontains=search)
            | Q(category__icontains=search)
            | Q(location__icontains=search)
        )
    if category:
        equipment = equipment.filter(category=category)
    if location:
        equipment = equipment.filter(location=location)
    if status:
        equipment = equipment.filter(status=status)

    return render(request, "polls/equipment_list.html", {
        "equipment": equipment,
        "form": form,
        "search": search,
        "selected_category": category,
        "selected_location": location,
        "selected_status": status,
        "categories": Equipment.objects.order_by("category").values_list("category", flat=True).distinct(),
        "locations": Equipment.objects.order_by("location").values_list("location", flat=True).distinct(),
        "statuses": Equipment.Status.choices,
    })


@require_POST
@superuser_required
def equipment_delete(request, equipment_id):
    equipment = get_object_or_404(Equipment, pk=equipment_id)
    equipment_name = equipment.name
    equipment.delete()
    messages.success(request, f"Équipement « {equipment_name} » et ses données associées supprimés.")
    return redirect("equipment_list")


@role_required(TECHNICIAN)
def equipment_detail(request, equipment_id):
    equipment = get_object_or_404(
        Equipment.objects.prefetch_related("tickets", "maintenances"),
        pk=equipment_id,
    )
    return render(request, "polls/equipment_detail.html", {"equipment": equipment})


@role_required(TECHNICIAN)
def ticket_list(request):
    if request.method == "POST":
        form = TicketForm(request.POST)
        if form.is_valid():
            ticket = form.save()
            ticket.equipment.status = Equipment.Status.DOWN
            ticket.equipment.save(update_fields=["status"])
            notify_new_ticket(ticket)
            messages.success(request, "Ticket de panne créé.")
            return redirect("ticket_list")
    else:
        form = TicketForm()
    return render(request, "polls/ticket_list.html", {
        "tickets": Ticket.objects.exclude(status=Ticket.Status.DONE).select_related("equipment"),
        "form": form,
    })


@role_required(TECHNICIAN)
def ticket_status(request, ticket_id):
    ticket = get_object_or_404(Ticket, pk=ticket_id)
    if request.method == "POST":
        new_status = request.POST.get("status", ticket.status)
        if new_status not in Ticket.Status.values:
            messages.error(request, "Statut de ticket invalide.")
            return redirect("ticket_list")

        if new_status == Ticket.Status.DONE:
            ticket.status = new_status
            ticket.resolved_at = timezone.now()
            ticket.save(update_fields=["status", "resolved_at"])
            ticket.equipment.status = Equipment.Status.ACTIVE
            ticket.equipment.save(update_fields=["status"])
            messages.success(request, "Ticket terminé et conservé dans l'historique de l'équipement.")
        else:
            ticket.status = new_status
            ticket.save(update_fields=["status"])
            messages.success(request, "Statut de l'intervention mis à jour.")
    return redirect("ticket_list")


@role_required(TECHNICIAN)
def maintenance_list(request):
    if request.method == "POST":
        form = MaintenanceForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Entretien planifié.")
            return redirect("maintenance_list")
    else:
        form = MaintenanceForm()
    return render(request, "polls/maintenance_list.html", {
        "maintenances": Maintenance.objects.exclude(
            status=Maintenance.Status.DONE,
        ).select_related("equipment"),
        "form": form,
    })


@require_POST
@role_required(TECHNICIAN)
def maintenance_status(request, maintenance_id):
    maintenance = get_object_or_404(Maintenance, pk=maintenance_id)
    new_status = request.POST.get("status", maintenance.status)
    if new_status not in Maintenance.Status.values:
        messages.error(request, "Statut d'entretien invalide.")
        return redirect("maintenance_list")

    completed = new_status == Maintenance.Status.DONE and maintenance.status != Maintenance.Status.DONE
    with transaction.atomic():
        maintenance.status = new_status
        maintenance.save(update_fields=["status"])
        if completed:
            Maintenance.objects.get_or_create(
                equipment=maintenance.equipment,
                title=maintenance.title,
                due_date=timezone.localdate() + timedelta(days=maintenance.interval_days),
                status=Maintenance.Status.PLANNED,
                defaults={
                    "interval_days": maintenance.interval_days,
                    "is_recurring": True,
                },
            )

    if completed:
        messages.success(request, "Entretien terminé et prochain entretien planifié.")
    else:
        messages.success(request, "Statut de l'entretien mis à jour.")
    return redirect("maintenance_list")


# ---------------------------------------------------------------- breakdown workflow

@role_required(MEDICAL)
def report_panne(request):
    if request.method == "POST":
        form = ReportPanneForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                ticket = form.save(commit=False)
                ticket.reported_by = request.user
                ticket.title = ticket.description.splitlines()[0][:80]
                ticket.save()
                TicketUpdate.objects.create(
                    ticket=ticket, author=request.user, action=TicketUpdate.Action.REPORTED,
                )
                ticket.equipment.status = Equipment.Status.DOWN
                ticket.equipment.save(update_fields=["status"])
                transaction.on_commit(lambda: notify_new_ticket(ticket))
            messages.success(request, "Panne signalée. Un technicien va être prévenu.")
            return redirect("my_reports")
    else:
        form = ReportPanneForm(initial={"equipment": request.GET.get("equipment")})
    return render(request, "polls/report_panne.html", {"form": form})


@role_required(MEDICAL)
def my_reports(request):
    tickets = Ticket.objects.filter(reported_by=request.user).select_related("equipment", "technician")
    return render(request, "polls/my_reports.html", {"tickets": tickets})


@role_required(TECHNICIAN)
def technician_inbox(request):
    rejected_by_me = TicketUpdate.objects.filter(
        author=request.user, action=TicketUpdate.Action.REJECTED,
    ).values("ticket_id")
    tickets = Ticket.objects.select_related("equipment")
    return render(request, "polls/technician_inbox.html", {
        "to_take": tickets.filter(
            status=Ticket.Status.OPEN, technician__isnull=True,
        ).exclude(pk__in=rejected_by_me).order_by(PRIORITY_ORDER, "reported_at"),
        "mine": tickets.filter(
            technician=request.user, status=Ticket.Status.IN_PROGRESS,
        ).order_by(PRIORITY_ORDER, "accepted_at"),
        "done": tickets.filter(
            technician=request.user, status=Ticket.Status.DONE,
        ).order_by("-resolved_at")[:5],
    })


@login_required
def ticket_detail(request, ticket_id):
    ticket = get_object_or_404(
        Ticket.objects.select_related("equipment", "reported_by", "technician")
        .prefetch_related("updates__author"),
        pk=ticket_id,
    )
    is_tech = has_role(request.user, TECHNICIAN)
    if not is_tech and ticket.reported_by_id != request.user.id:
        raise PermissionDenied

    rejected_by_me = any(
        u.author_id == request.user.id and u.action == TicketUpdate.Action.REJECTED
        for u in ticket.updates.all()
    )
    return render(request, "polls/ticket_detail.html", {
        "ticket": ticket,
        "can_claim": (
            is_tech
            and ticket.status == Ticket.Status.OPEN
            and ticket.technician_id is None
            and not rejected_by_me
        ),
        "is_mine": (
            ticket.technician_id == request.user.id
            and ticket.status == Ticket.Status.IN_PROGRESS
        ),
    })


@require_POST
@role_required(TECHNICIAN)
def ticket_accept(request, ticket_id):
    # one UPDATE decides who gets it: if two technicians tap at once, only one row matches
    claimed = Ticket.objects.filter(
        pk=ticket_id, status=Ticket.Status.OPEN, technician__isnull=True,
    ).update(
        technician=request.user, status=Ticket.Status.IN_PROGRESS, accepted_at=timezone.now(),
    )
    if claimed:
        TicketUpdate.objects.create(
            ticket_id=ticket_id, author=request.user, action=TicketUpdate.Action.ACCEPTED,
        )
        messages.success(request, "Intervention acceptée.")
    else:
        messages.error(request, "Cette panne n'est plus disponible.")
    return redirect("ticket_detail", ticket_id=ticket_id)


@require_POST
@role_required(TECHNICIAN)
def ticket_reject(request, ticket_id):
    ticket = get_object_or_404(Ticket, pk=ticket_id)
    if ticket.status != Ticket.Status.OPEN or ticket.technician_id:
        messages.error(request, "Cette panne n'est plus disponible.")
        return redirect("ticket_detail", ticket_id=ticket.pk)
    reason = request.POST.get("note", "").strip()
    if not reason:
        messages.error(request, "Indiquez la raison du refus.")
        return redirect("ticket_detail", ticket_id=ticket.pk)
    TicketUpdate.objects.create(
        ticket=ticket, author=request.user, action=TicketUpdate.Action.REJECTED, note=reason,
    )
    notify_rejected(ticket, request.user)
    messages.success(request, "Refus enregistré. La panne reste disponible pour les autres techniciens.")
    return redirect("technician_inbox")


@require_POST
@role_required(TECHNICIAN)
def ticket_note(request, ticket_id):
    ticket = get_object_or_404(
        Ticket, pk=ticket_id, technician=request.user, status=Ticket.Status.IN_PROGRESS,
    )
    note = request.POST.get("note", "").strip()
    if note:
        TicketUpdate.objects.create(
            ticket=ticket, author=request.user, action=TicketUpdate.Action.NOTE, note=note,
        )
        messages.success(request, "Note ajoutée.")
    else:
        messages.error(request, "La note est vide.")
    return redirect("ticket_detail", ticket_id=ticket.pk)


@require_POST
@role_required(TECHNICIAN)
def ticket_resolve(request, ticket_id):
    ticket = get_object_or_404(
        Ticket.objects.select_related("equipment"),
        pk=ticket_id, technician=request.user, status=Ticket.Status.IN_PROGRESS,
    )
    notes = request.POST.get("note", "").strip()
    if not notes:
        messages.error(request, "Décrivez la réparation effectuée.")
        return redirect("ticket_detail", ticket_id=ticket.pk)

    with transaction.atomic():
        ticket.status = Ticket.Status.DONE
        ticket.resolved_at = timezone.now()
        ticket.resolution_notes = notes
        ticket.save(update_fields=["status", "resolved_at", "resolution_notes"])
        TicketUpdate.objects.create(
            ticket=ticket, author=request.user, action=TicketUpdate.Action.DONE,
        )
        equipment = ticket.equipment
        still_broken = equipment.tickets.exclude(status=Ticket.Status.DONE).exists()
        if equipment.status == Equipment.Status.DOWN and not still_broken:
            equipment.status = Equipment.Status.ACTIVE
            equipment.save(update_fields=["status"])
    messages.success(request, f"Panne résolue en {ticket.resolution_time_display}.")
    return redirect("technician_inbox")
