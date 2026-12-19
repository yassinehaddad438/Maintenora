import json
import logging
import threading
import urllib.request

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from django.urls import reverse

from .models import TechnicianProfile, Ticket, TicketUpdate

logger = logging.getLogger(__name__)


def _post(token, chat_id, text):
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat_id, "text": text}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        urllib.request.urlopen(request, timeout=5)
    except Exception:
        logger.exception("Échec de l'envoi Telegram")


def send_telegram(text):
    token = getattr(settings, "TELEGRAM_BOT_TOKEN", "")
    chat_id = getattr(settings, "TELEGRAM_CHAT_ID", "")
    if not (token and chat_id):
        logger.warning("Telegram non configuré, message ignoré : %s", text)
        return
    # thread so the nurse's request never waits on Telegram
    threading.Thread(target=_post, args=(token, chat_id, text), daemon=True).start()


def pick_technician(ticket):
    """Technician with the fewest ongoing interventions, skipping those who refused this ticket."""
    refused = TicketUpdate.objects.filter(
        ticket=ticket, action=TicketUpdate.Action.REJECTED,
    ).values("author_id")
    return (
        get_user_model().objects.filter(groups__name="technician", is_active=True)
        .exclude(pk__in=refused)
        .annotate(load=Count(
            "assigned_tickets",
            filter=Q(assigned_tickets__status=Ticket.Status.IN_PROGRESS),
            distinct=True,
        ))
        .order_by("load", "id")
        .first()
    )


def _name(user):
    return user.get_full_name() or user.get_username()


def _mention(user):
    profile = TechnicianProfile.objects.filter(user=user).first()
    handle = profile.telegram_username.lstrip("@") if profile else ""
    return f"@{handle}" if handle else _name(user)


def _ticket_lines(ticket):
    base = getattr(settings, "SITE_URL", "http://127.0.0.1:8000").rstrip("/")
    url = base + reverse("ticket_detail", args=[ticket.pk])
    return f"{ticket.equipment.name} ({ticket.equipment.location})\n{ticket.title}\n{url}"


def notify_new_ticket(ticket):
    flag = "🚨 URGENT — " if ticket.priority == ticket.Priority.HIGH else ""
    technician = pick_technician(ticket)
    ask = f"{_mention(technician)}, peux-tu prendre cette intervention ?\n" if technician else ""
    send_telegram(f"{flag}Nouvelle panne\n{ask}{_ticket_lines(ticket)}")


def notify_rejected(ticket, refused_by):
    technician = pick_technician(ticket)
    if technician:
        text = (
            f"{_name(refused_by)} a refusé cette panne.\n"
            f"{_mention(technician)}, peux-tu la prendre ?\n{_ticket_lines(ticket)}"
        )
    else:
        text = f"Tous les techniciens ont refusé cette panne, elle attend une décision.\n{_ticket_lines(ticket)}"
    send_telegram(text)
