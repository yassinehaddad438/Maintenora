from datetime import date, timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Equipment, Maintenance, Ticket


class MaintenancePocTests(TestCase):
    def setUp(self):
        self.equipment = Equipment.objects.create(
            name="Fraiseuse M2",
            category="Usinage",
            location="Atelier",
            status=Equipment.Status.ACTIVE,
        )

    def test_dashboard_and_detail_are_available(self):
        response = self.client.get(reverse("index"))
        self.assertEqual(response.status_code, 200)
        response = self.client.get(reverse("equipment_detail", args=[self.equipment.id]))
        self.assertContains(response, "Fraiseuse M2")
        self.assertContains(response, "100")
        self.assertContains(response, "/100")
        self.assertContains(response, "Suivi de santé")
        inventory_response = self.client.get(reverse("equipment_list"))
        self.assertContains(inventory_response, "Score santé de Fraiseuse M2")

    def test_equipment_health_score_uses_incidents_and_overdue_maintenance(self):
        Ticket.objects.create(
            equipment=self.equipment,
            title="Urgente",
            priority=Ticket.Priority.HIGH,
            status=Ticket.Status.OPEN,
        )
        Ticket.objects.create(
            equipment=self.equipment,
            title="Normale",
            priority=Ticket.Priority.NORMAL,
            status=Ticket.Status.IN_PROGRESS,
        )
        Ticket.objects.create(
            equipment=self.equipment,
            title="Faible",
            priority=Ticket.Priority.LOW,
            status=Ticket.Status.OPEN,
        )
        Ticket.objects.create(
            equipment=self.equipment,
            title="Résolue",
            priority=Ticket.Priority.HIGH,
            status=Ticket.Status.DONE,
        )
        Maintenance.objects.create(
            equipment=self.equipment,
            title="Entretien échu",
            due_date=timezone.localdate() - timedelta(days=1),
            status=Maintenance.Status.PLANNED,
        )
        Maintenance.objects.create(
            equipment=self.equipment,
            title="Entretien marqué en retard",
            due_date=timezone.localdate() + timedelta(days=10),
            status=Maintenance.Status.MISSED,
        )
        Maintenance.objects.create(
            equipment=self.equipment,
            title="Entretien futur",
            due_date=timezone.localdate() + timedelta(days=10),
            status=Maintenance.Status.PLANNED,
        )

        self.assertEqual(self.equipment.health_score, 20)
        self.assertEqual(self.equipment.health_band, "critical")
        self.assertEqual(self.equipment.highest_active_priority_display, Ticket.Priority.HIGH.label)

    def test_equipment_health_score_never_falls_below_zero(self):
        for ticket_number in range(5):
            Ticket.objects.create(
                equipment=self.equipment,
                title=f"Urgente {ticket_number}",
                priority=Ticket.Priority.HIGH,
                status=Ticket.Status.OPEN,
            )

        self.assertEqual(self.equipment.health_score, 0)

    def test_equipment_health_panel_shows_factors_without_formula(self):
        response = self.client.get(reverse("equipment_detail", args=[self.equipment.id]))

        self.assertContains(response, "Facteurs du score")
        self.assertContains(response, "Pannes non résolues")
        self.assertContains(response, "Entretiens en retard")
        self.assertNotContains(response, "Calcul:")
        self.assertNotContains(response, "Minimum: 0")

    def test_dashboard_highlights_maintenance_due_today_or_earlier(self):
        overdue = Maintenance.objects.create(
            equipment=self.equipment,
            title="Graissage en retard",
            due_date=timezone.localdate() - timedelta(days=1),
        )
        future = Maintenance.objects.create(
            equipment=self.equipment,
            title="Graissage futur",
            due_date=timezone.localdate() + timedelta(days=1),
        )
        completed = Maintenance.objects.create(
            equipment=self.equipment,
            title="Graissage terminé",
            due_date=timezone.localdate() - timedelta(days=2),
            status=Maintenance.Status.DONE,
        )

        response = self.client.get(reverse("index"))

        self.assertContains(response, "ALERTE — Entretien(s) arrivé(s) à échéance")
        self.assertContains(response, "Graissage en retard")
        self.assertEqual(list(response.context["overdue_maintenance"]), [overdue])
        self.assertNotIn(future, response.context["overdue_maintenance"])
        self.assertNotIn(completed, response.context["overdue_maintenance"])

    def test_equipment_delete_removes_equipment_and_related_records(self):
        ticket = Ticket.objects.create(equipment=self.equipment, title="Panne")
        maintenance = Maintenance.objects.create(
            equipment=self.equipment,
            title="Graissage",
            due_date=timezone.localdate(),
        )

        response = self.client.post(reverse("equipment_delete", args=[self.equipment.id]))

        self.assertRedirects(response, reverse("equipment_list"))
        self.assertFalse(Equipment.objects.filter(pk=self.equipment.pk).exists())
        self.assertFalse(Ticket.objects.filter(pk=ticket.pk).exists())
        self.assertFalse(Maintenance.objects.filter(pk=maintenance.pk).exists())

    def test_equipment_list_can_search_and_filter(self):
        Equipment.objects.create(
            name="Fraiseuse M3",
            category="Usinage",
            location="Entrepôt",
            status=Equipment.Status.DOWN,
        )

        response = self.client.get(reverse("equipment_list"), {
            "q": "Fraiseuse",
            "category": "Usinage",
            "location": "Atelier",
            "status": Equipment.Status.ACTIVE,
        })

        self.assertEqual(list(response.context["equipment"]), [self.equipment])

    def test_completing_maintenance_schedules_next_from_completion_date(self):
        maintenance = Maintenance.objects.create(
            equipment=self.equipment,
            title="Graissage",
            due_date=timezone.localdate() - timedelta(days=3),
            interval_days=30,
        )

        response = self.client.post(reverse("maintenance_status", args=[maintenance.id]), {
            "status": Maintenance.Status.DONE,
        })

        self.assertRedirects(response, reverse("maintenance_list"))
        maintenance.refresh_from_db()
        self.assertEqual(maintenance.status, Maintenance.Status.DONE)
        next_maintenance = Maintenance.objects.exclude(pk=maintenance.pk).get()
        self.assertEqual(next_maintenance.equipment, self.equipment)
        self.assertEqual(next_maintenance.title, maintenance.title)
        self.assertEqual(next_maintenance.status, Maintenance.Status.PLANNED)
        self.assertTrue(next_maintenance.is_recurring)
        self.assertEqual(next_maintenance.due_date, timezone.localdate() + timedelta(days=30))
        calendar_response = self.client.get(reverse("maintenance_list"))
        self.assertIn(next_maintenance, calendar_response.context["maintenances"])
        self.assertNotIn(maintenance, calendar_response.context["maintenances"])
        self.assertTrue(Maintenance.objects.filter(pk=maintenance.pk).exists())
        equipment_response = self.client.get(reverse("equipment_detail", args=[self.equipment.id]))
        self.assertContains(equipment_response, "Graissage")

        self.client.post(reverse("maintenance_status", args=[maintenance.id]), {
            "status": Maintenance.Status.DONE,
        })
        self.assertEqual(Maintenance.objects.filter(title="Graissage").count(), 2)

    def test_completing_maintenance_reuses_existing_planned_occurrence(self):
        maintenance = Maintenance.objects.create(
            equipment=self.equipment,
            title="Inspection annuelle",
            due_date=timezone.localdate(),
            interval_days=30,
        )
        next_due_date = timezone.localdate() + timedelta(days=30)
        existing_next = Maintenance.objects.create(
            equipment=self.equipment,
            title=maintenance.title,
            due_date=next_due_date,
            interval_days=30,
            status=Maintenance.Status.PLANNED,
        )

        response = self.client.post(reverse("maintenance_status", args=[maintenance.id]), {
            "status": Maintenance.Status.DONE,
        })

        self.assertRedirects(response, reverse("maintenance_list"))
        self.assertEqual(
            Maintenance.objects.filter(
                equipment=self.equipment,
                title=maintenance.title,
                due_date=next_due_date,
                status=Maintenance.Status.PLANNED,
            ).count(),
            1,
        )
        self.assertTrue(Maintenance.objects.filter(pk=existing_next.pk).exists())

    def test_creating_ticket_marks_equipment_down(self):
        response = self.client.post(reverse("ticket_list"), {
            "equipment": self.equipment.id,
            "title": "Coupure moteur",
            "description": "Le moteur ne démarre plus",
            "priority": Ticket.Priority.HIGH,
            "status": Ticket.Status.OPEN,
        })
        self.assertRedirects(response, reverse("ticket_list"))
        self.equipment.refresh_from_db()
        self.assertEqual(self.equipment.status, Equipment.Status.DOWN)

    def test_closing_ticket_keeps_it_in_equipment_history_and_hides_it_from_active_list(self):
        ticket = Ticket.objects.create(
            equipment=self.equipment,
            title="Lubrification",
            status=Ticket.Status.IN_PROGRESS,
        )
        response = self.client.post(reverse("ticket_status", args=[ticket.id]), {
            "status": Ticket.Status.DONE,
        })
        self.assertRedirects(response, reverse("ticket_list"))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, Ticket.Status.DONE)
        self.assertIsNotNone(ticket.resolved_at)
        self.assertContains(
            self.client.get(reverse("equipment_detail", args=[self.equipment.id])),
            "Lubrification",
        )
        self.assertNotContains(self.client.get(reverse("ticket_list")), "Lubrification")
        self.equipment.refresh_from_db()
        self.assertEqual(self.equipment.status, Equipment.Status.ACTIVE)

    def test_maintenance_can_be_planned(self):
        response = self.client.post(reverse("maintenance_list"), {
            "equipment": self.equipment.id,
            "title": "Graissage",
            "due_date": date.today().isoformat(),
            "interval_days": 30,
            "status": Maintenance.Status.PLANNED,
            "notes": "Vérifier les roulements",
        })
        self.assertRedirects(response, reverse("maintenance_list"))
        self.assertTrue(Maintenance.objects.filter(title="Graissage").exists())

    def test_planned_maintenance_stays_visible_in_calendar(self):
        maintenance = Maintenance.objects.create(
            equipment=self.equipment,
            title="Entretien planifié à afficher",
            due_date=timezone.localdate() + timedelta(days=5),
            status=Maintenance.Status.PLANNED,
        )

        response = self.client.get(reverse("maintenance_list"))
        self.assertContains(response, maintenance.title)
        self.assertIn(maintenance, response.context["maintenances"])
        self.assertTrue(Maintenance.objects.filter(pk=maintenance.pk).exists())

        equipment_response = self.client.get(reverse("equipment_detail", args=[self.equipment.id]))
        self.assertContains(equipment_response, maintenance.title)

    def test_calendar_rejects_duplicate_overdue_maintenance(self):
        maintenance_data = {
            "equipment": self.equipment,
            "title": "Contrôle sécurité",
            "due_date": timezone.localdate(),
            "status": Maintenance.Status.MISSED,
        }
        Maintenance.objects.create(**maintenance_data)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Maintenance.objects.create(**maintenance_data)
