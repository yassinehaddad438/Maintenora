"""Tests automatisés du circuit de signalement de panne.

    python manage.py test polls.tests_workflow
"""
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from .models import Equipment, Maintenance, TechnicianProfile, Ticket, TicketUpdate, format_duration
from .notifications import _mention, pick_technician


def make_user(username, group=None, **extra):
    user = User.objects.create_user(username, password="x", **extra)
    if group:
        user.groups.add(Group.objects.get_or_create(name=group)[0])
    return user


class BaseCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.nurse = make_user("nurse", "medical_staff")
        cls.nurse2 = make_user("nurse2", "medical_staff")
        cls.tech1 = make_user("tech1", "technician")
        cls.tech2 = make_user("tech2", "technician")
        cls.root = make_user("root", is_superuser=True, is_staff=True)
        cls.eq = Equipment.objects.create(name="Oxymètre", category="Monitoring", location="Bloc A")

    def as_user(self, user):
        self.client.force_login(user)
        return self.client

    def report(self, description="Écran noir", priority="normal", user=None):
        self.as_user(user or self.nurse)
        with mock.patch("polls.notifications.send_telegram") as send, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post("/polls/signaler/", {
                "equipment": self.eq.id, "priority": priority, "description": description,
            })
        return response, send

    def new_ticket(self, **kw):
        defaults = dict(equipment=self.eq, title="Panne", description="x", reported_by=self.nurse)
        defaults.update(kw)
        return Ticket.objects.create(**defaults)


class ReportTests(BaseCase):
    def test_report_creates_ticket_logs_it_and_marks_equipment_down(self):
        response, _ = self.report("Écran noir au démarrage\nCâble ok", priority="high")
        self.assertRedirects(response, "/polls/mes-signalements/")
        ticket = Ticket.objects.get()
        self.assertEqual(ticket.title, "Écran noir au démarrage")
        self.assertEqual((ticket.reported_by, ticket.status, ticket.priority), (self.nurse, "open", "high"))
        self.assertEqual([u.action for u in ticket.updates.all()], ["reported"])
        self.eq.refresh_from_db()
        self.assertEqual(self.eq.status, Equipment.Status.DOWN)

    def test_report_requires_a_description(self):
        response, send = self.report("   ")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Ticket.objects.count(), 0)
        send.assert_not_called()

    def test_report_form_prefills_equipment_from_query_string(self):
        html = self.as_user(self.nurse).get(f"/polls/signaler/?equipment={self.eq.id}").content.decode()
        self.assertIn(f'value="{self.eq.id}" selected', html)

    def test_report_sends_one_telegram_message_with_link(self):
        _, send = self.report("Panne", priority="high")
        send.assert_called_once()
        text = send.call_args.args[0]
        self.assertIn("URGENT", text)
        self.assertIn(f"/polls/tickets/{Ticket.objects.get().id}/", text)

    def test_retired_equipment_is_not_offered(self):
        Equipment.objects.create(name="Ancien", category="c", location="l", status=Equipment.Status.RETIRED)
        html = self.as_user(self.nurse).get("/polls/signaler/").content.decode()
        self.assertIn("Oxymètre", html)
        self.assertNotIn("Ancien", html)


class TaggingTests(BaseCase):
    def test_mention_uses_handle_without_at_sign(self):
        TechnicianProfile.objects.create(user=self.tech1, telegram_username="@tech1_tg")
        self.assertEqual(_mention(self.tech1), "@tech1_tg")

    def test_mention_falls_back_to_name_without_profile(self):
        self.assertEqual(_mention(self.tech2), "tech2")

    def test_least_loaded_technician_is_picked(self):
        busy = self.new_ticket(technician=self.tech1, status=Ticket.Status.IN_PROGRESS)
        self.assertEqual(pick_technician(self.new_ticket()), self.tech2)
        busy.delete()
        self.assertEqual(pick_technician(self.new_ticket()), self.tech1)   # tie -> lowest id

    def test_technician_who_refused_is_skipped(self):
        ticket = self.new_ticket()
        TicketUpdate.objects.create(ticket=ticket, author=self.tech1, action="rejected", note="occupé")
        self.assertEqual(pick_technician(ticket), self.tech2)
        TicketUpdate.objects.create(ticket=ticket, author=self.tech2, action="rejected", note="occupé")
        self.assertIsNone(pick_technician(ticket))

    def test_report_tags_the_picked_technician(self):
        TechnicianProfile.objects.create(user=self.tech1, telegram_username="tech1_tg")
        _, send = self.report()
        self.assertIn("@tech1_tg, peux-tu prendre cette intervention ?", send.call_args.args[0])


class TechnicianFlowTests(BaseCase):
    def test_accept_assigns_ticket_and_starts_work(self):
        ticket = self.new_ticket()
        response = self.as_user(self.tech1).post(f"/polls/tickets/{ticket.id}/accepter/")
        self.assertRedirects(response, f"/polls/tickets/{ticket.id}/")
        ticket.refresh_from_db()
        self.assertEqual((ticket.technician, ticket.status), (self.tech1, "in_progress"))
        self.assertIsNotNone(ticket.accepted_at)
        self.assertEqual(ticket.updates.get().action, "accepted")

    def test_only_the_first_technician_gets_the_ticket(self):
        ticket = self.new_ticket()
        self.as_user(self.tech1).post(f"/polls/tickets/{ticket.id}/accepter/")
        self.as_user(self.tech2).post(f"/polls/tickets/{ticket.id}/accepter/")
        ticket.refresh_from_db()
        self.assertEqual(ticket.technician, self.tech1)
        self.assertEqual(ticket.updates.filter(action="accepted").count(), 1)

    def test_reject_needs_a_reason(self):
        ticket = self.new_ticket()
        self.as_user(self.tech1).post(f"/polls/tickets/{ticket.id}/refuser/", {"note": "  "})
        self.assertFalse(ticket.updates.exists())

    def test_reject_keeps_ticket_open_hidden_for_that_technician_and_retags(self):
        TechnicianProfile.objects.create(user=self.tech2, telegram_username="tech2_tg")
        ticket = self.new_ticket(title="Moteur bloqué")
        with mock.patch("polls.notifications.send_telegram") as send:
            self.as_user(self.tech1).post(f"/polls/tickets/{ticket.id}/refuser/", {"note": "En congé"})
        ticket.refresh_from_db()
        self.assertEqual((ticket.status, ticket.technician), ("open", None))
        self.assertNotIn("Moteur bloqué", self.as_user(self.tech1).get("/polls/technicien/").content.decode())
        self.assertIn("Moteur bloqué", self.as_user(self.tech2).get("/polls/technicien/").content.decode())
        self.assertIn("@tech2_tg, peux-tu la prendre ?", send.call_args.args[0])

    def test_when_everyone_refused_the_group_is_told(self):
        ticket = self.new_ticket()
        with mock.patch("polls.notifications.send_telegram") as send:
            self.as_user(self.tech1).post(f"/polls/tickets/{ticket.id}/refuser/", {"note": "non"})
            self.as_user(self.tech2).post(f"/polls/tickets/{ticket.id}/refuser/", {"note": "non"})
        self.assertIn("Tous les techniciens ont refusé", send.call_args.args[0])

    def test_progress_note_only_by_assigned_technician(self):
        ticket = self.new_ticket(technician=self.tech1, status=Ticket.Status.IN_PROGRESS)
        self.assertEqual(self.as_user(self.tech2).post(f"/polls/tickets/{ticket.id}/note/", {"note": "x"}).status_code, 404)
        self.as_user(self.tech1).post(f"/polls/tickets/{ticket.id}/note/", {"note": "Pièce commandée"})
        self.assertEqual(ticket.updates.get().note, "Pièce commandée")

    def test_resolve_needs_repair_notes(self):
        ticket = self.new_ticket(technician=self.tech1, status=Ticket.Status.IN_PROGRESS)
        self.as_user(self.tech1).post(f"/polls/tickets/{ticket.id}/resoudre/", {"note": ""})
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, "in_progress")

    def test_resolve_records_times_and_restores_equipment(self):
        self.eq.status = Equipment.Status.DOWN
        self.eq.save()
        now = timezone.now()
        ticket = self.new_ticket(
            technician=self.tech1, status=Ticket.Status.IN_PROGRESS,
            reported_at=now - timedelta(hours=3), accepted_at=now - timedelta(hours=2, minutes=40),
        )
        self.as_user(self.tech1).post(f"/polls/tickets/{ticket.id}/resoudre/", {"note": "Câble remplacé"})
        ticket.refresh_from_db(); self.eq.refresh_from_db()
        self.assertEqual((ticket.status, ticket.resolution_notes), ("done", "Câble remplacé"))
        self.assertEqual(ticket.response_time_display, "20 min")
        self.assertEqual(ticket.resolution_time_display, "3 h 00 min")
        self.assertEqual(self.eq.status, Equipment.Status.ACTIVE)

    def test_equipment_stays_down_while_another_ticket_is_open(self):
        self.eq.status = Equipment.Status.DOWN
        self.eq.save()
        self.new_ticket(title="Autre")
        ticket = self.new_ticket(technician=self.tech1, status=Ticket.Status.IN_PROGRESS)
        self.as_user(self.tech1).post(f"/polls/tickets/{ticket.id}/resoudre/", {"note": "ok"})
        self.eq.refresh_from_db()
        self.assertEqual(self.eq.status, Equipment.Status.DOWN)

    def test_format_duration(self):
        self.assertEqual(format_duration(None), "—")
        self.assertEqual(format_duration(timedelta(minutes=7)), "7 min")
        self.assertEqual(format_duration(timedelta(hours=2, minutes=5)), "2 h 05 min")
        self.assertEqual(format_duration(timedelta(days=1, hours=4)), "1 j 4 h")


class AccessTests(BaseCase):
    def setUp(self):
        self.ticket = self.new_ticket()
        self.maintenance = Maintenance.objects.create(equipment=self.eq, title="m", due_date=timezone.localdate())

    def test_anonymous_users_are_sent_to_login(self):
        for url in ("/polls/signaler/", "/polls/technicien/", "/polls/", "/polls/equipements/",
                    "/polls/tickets/", "/polls/entretiens/", f"/polls/tickets/{self.ticket.id}/"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertIn("/accounts/login/", response["Location"], url)

    def test_nurse_is_limited_to_reporting(self):
        self.as_user(self.nurse)
        for url in ("/polls/technicien/", "/polls/", "/polls/equipements/", "/polls/tickets/", "/polls/entretiens/"):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        self.assertEqual(self.client.post(f"/polls/tickets/{self.ticket.id}/accepter/").status_code, 403)

    def test_nurse_sees_only_her_own_tickets(self):
        self.assertEqual(self.as_user(self.nurse).get(f"/polls/tickets/{self.ticket.id}/").status_code, 200)
        self.assertEqual(self.as_user(self.nurse2).get(f"/polls/tickets/{self.ticket.id}/").status_code, 403)

    def test_manager_pages_are_superuser_only(self):
        for url in ("/polls/", "/polls/equipements/"):
            self.assertEqual(self.as_user(self.tech1).get(url).status_code, 403, url)
            self.assertEqual(self.as_user(self.root).get(url).status_code, 200, url)
        self.as_user(self.tech1).post(f"/polls/equipements/{self.eq.id}/supprimer/")
        self.assertTrue(Equipment.objects.filter(pk=self.eq.id).exists())
        self.as_user(self.root).post(f"/polls/equipements/{self.eq.id}/supprimer/")
        self.assertFalse(Equipment.objects.filter(pk=self.eq.id).exists())

    def test_technician_pages(self):
        self.as_user(self.tech1)
        for url in ("/polls/technicien/", "/polls/tickets/", "/polls/entretiens/", f"/polls/equipements/{self.eq.id}/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_navigation_hides_manager_links_from_technicians(self):
        html = self.as_user(self.tech1).get("/polls/tickets/").content.decode()
        self.assertNotIn("Tableau de bord", html)
        self.assertIn("Interventions", html)
        self.assertIn("Tableau de bord", self.as_user(self.root).get("/polls/tickets/").content.decode())

    def test_login_redirects_by_role(self):
        for user, target in ((self.nurse, "/polls/signaler/"), (self.tech1, "/polls/technicien/"), (self.root, "/polls/")):
            self.as_user(user)
            self.assertEqual(self.client.get("/polls/accueil/")["Location"], target)

    def test_user_without_role_is_logged_out_with_a_message(self):
        make_user("norole")
        response = self.client.post("/accounts/login/", {"username": "norole", "password": "x"}, follow=True)
        self.assertContains(response, "pas encore de rôle")
        self.assertFalse(response.context["user"].is_authenticated)

    def test_logout_is_post_only(self):
        self.assertEqual(self.as_user(self.nurse).get("/accounts/logout/").status_code, 405)
        self.assertEqual(self.client.post("/accounts/logout/").status_code, 302)


class DemoDataTests(TestCase):
    def test_seed_demo_creates_data_and_is_idempotent(self):
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual(Equipment.objects.filter(serial_number__startswith="DEMO-").count(), 15)
        self.assertEqual(Ticket.objects.count(), 4)
        self.assertEqual(Ticket.objects.filter(status="done").get().resolution_time_display, "4 h 05 min")
        self.assertTrue(User.objects.get(username="tech_sara").groups.filter(name="technician").exists())
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual(Ticket.objects.count(), 4)
        call_command("seed_demo", "--reset", stdout=StringIO())
        self.assertEqual(Ticket.objects.count(), 4)