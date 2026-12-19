"""Charge un jeu de données de démonstration (fictif) : comptes, équipements, pannes, entretiens.

    python manage.py seed_demo            # crée les données si elles n'existent pas
    python manage.py seed_demo --reset    # supprime d'abord les données de démonstration

Les équipements de démonstration ont un numéro de série « DEMO-… » : les vraies données
de la base ne sont jamais touchées.
"""
from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from polls.models import Equipment, Maintenance, TechnicianProfile, Ticket, TicketUpdate

DEMO_PASSWORD = "demo1234"  # démonstration uniquement, à ne jamais utiliser en production

USERS = [
    # username, groupe, prénom, nom, superuser
    ("admin_demo", None, "Admin", "Démo", True),
    ("infirmier1", "medical_staff", "Salma", "Ben Ali", False),
    ("infirmier2", "medical_staff", "Karim", "Trabelsi", False),
    ("tech_ahmed", "technician", "Ahmed", "Gharbi", False),
    ("tech_sara", "technician", "Sara", "Mejri", False),
]

EQUIPMENT = [
    ("Moniteur multiparamétrique", "Monitoring", "Réanimation", "DEMO-001"),
    ("Respirateur", "Ventilation", "Réanimation", "DEMO-002"),
    ("Défibrillateur", "Urgence", "Urgences", "DEMO-003"),
    ("Électrocardiographe", "Cardiologie", "Consultations", "DEMO-004"),
    ("Échographe", "Imagerie", "Radiologie", "DEMO-005"),
    ("Scialytique", "Bloc opératoire", "Bloc opératoire", "DEMO-006"),
    ("Table d'opération", "Bloc opératoire", "Bloc opératoire", "DEMO-007"),
    ("Appareil d'électrochirurgie", "Bloc opératoire", "Bloc opératoire", "DEMO-008"),
    ("Autoclave", "Stérilisation", "Stérilisation", "DEMO-009"),
    ("Pousse-seringue", "Perfusion", "Réanimation", "DEMO-010"),
    ("Oxymètre de pouls", "Monitoring", "Chambres", "DEMO-011"),
    ("Aspirateur de mucosités", "Urgence", "Urgences", "DEMO-012"),
    ("Table d'instrumentation", "Bloc opératoire", "Bloc opératoire", "DEMO-013"),
    ("Lit médicalisé électrique", "Hospitalisation", "Chambres", "DEMO-014"),
    ("Générateur d'oxygène", "Fluides médicaux", "Local technique", "DEMO-015"),
]


class Command(BaseCommand):
    help = "Charge des données de démonstration fictives (comptes, équipements, pannes, entretiens)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Supprime d'abord les données de démonstration.")

    @transaction.atomic
    def handle(self, *args, **options):
        if options["reset"]:
            Equipment.objects.filter(serial_number__startswith="DEMO-").delete()
            User.objects.filter(username__in=[u[0] for u in USERS]).delete()
            self.stdout.write("Données de démonstration supprimées.")
        elif Equipment.objects.filter(serial_number__startswith="DEMO-").exists():
            self.stdout.write(self.style.WARNING(
                "Données de démonstration déjà présentes (utiliser --reset pour les recréer)."
            ))
            return

        users = self._create_users()
        equipment = self._create_equipment()
        self._create_tickets(users, equipment)
        self._create_maintenances(equipment)

        self.stdout.write(self.style.SUCCESS("Données de démonstration créées."))
        self.stdout.write(f"Mot de passe de tous les comptes : {DEMO_PASSWORD}")
        for username, group, *_ in USERS:
            self.stdout.write(f"  {username:12} {group or 'superutilisateur'}")

    # ------------------------------------------------------------------ users
    def _create_users(self):
        users = {}
        for username, group, first, last, is_super in USERS:
            if is_super:
                user = User.objects.create_superuser(username, password=DEMO_PASSWORD)
            else:
                user = User.objects.create_user(username, password=DEMO_PASSWORD)
                user.groups.add(Group.objects.get_or_create(name=group)[0])
            user.first_name, user.last_name = first, last
            user.save()
            if group == "technician":
                TechnicianProfile.objects.create(user=user, telegram_username="")  # à renseigner pour le tag Telegram
            users[username] = user
        return users

    # -------------------------------------------------------------- equipment
    def _create_equipment(self):
        today = timezone.localdate()
        items = {}
        for i, (name, category, location, serial) in enumerate(EQUIPMENT):
            items[serial] = Equipment.objects.create(
                name=name, category=category, location=location, serial_number=serial,
                purchase_date=today - timedelta(days=200 + i * 90),
            )
        return items

    # ---------------------------------------------------------------- tickets
    def _ticket(self, equipment, title, description, priority, reported_by, reported_ago):
        reported_at = timezone.now() - reported_ago
        ticket = Ticket.objects.create(
            equipment=equipment, title=title, description=description, priority=priority,
            reported_by=reported_by, reported_at=reported_at,
        )
        TicketUpdate.objects.create(
            ticket=ticket, author=reported_by, action=TicketUpdate.Action.REPORTED, created_at=reported_at,
        )
        return ticket

    def _create_tickets(self, users, eq):
        A = TicketUpdate.Action

        # 1. Urgente, personne n'a encore réagi
        t1 = self._ticket(
            eq["DEMO-002"], "Alarme de pression et écran figé",
            "Alarme de pression répétée, l'écran se fige par moments.",
            Ticket.Priority.HIGH, users["infirmier1"], timedelta(minutes=20),
        )

        # 2. Refusée par un technicien, toujours disponible
        t2 = self._ticket(
            eq["DEMO-012"], "Aspiration très faible",
            "L'aspiration est presque nulle même au maximum.",
            Ticket.Priority.NORMAL, users["infirmier2"], timedelta(hours=2),
        )
        TicketUpdate.objects.create(
            ticket=t2, author=users["tech_ahmed"], action=A.REJECTED,
            note="Déjà sur une intervention au bloc opératoire.",
            created_at=timezone.now() - timedelta(hours=1, minutes=50),
        )

        # 3. En cours, avec suivi
        t3 = self._ticket(
            eq["DEMO-006"], "Intensité instable",
            "L'intensité du scialytique varie pendant l'intervention.",
            Ticket.Priority.HIGH, users["infirmier1"], timedelta(hours=5),
        )
        accepted_at = t3.reported_at + timedelta(minutes=12)
        Ticket.objects.filter(pk=t3.pk).update(
            technician=users["tech_sara"], status=Ticket.Status.IN_PROGRESS, accepted_at=accepted_at,
        )
        TicketUpdate.objects.create(ticket=t3, author=users["tech_sara"], action=A.ACCEPTED, created_at=accepted_at)
        TicketUpdate.objects.create(
            ticket=t3, author=users["tech_sara"], action=A.NOTE,
            note="Alimentation testée, le défaut vient du variateur. Pièce commandée.",
            created_at=accepted_at + timedelta(minutes=40),
        )

        # 4. Résolue, avec temps de réponse et de résolution
        t4 = self._ticket(
            eq["DEMO-003"], "Batterie ne tient pas la charge",
            "Le défibrillateur s'éteint après quelques minutes sur batterie.",
            Ticket.Priority.HIGH, users["infirmier2"], timedelta(days=2),
        )
        accepted_at = t4.reported_at + timedelta(minutes=18)
        resolved_at = t4.reported_at + timedelta(hours=4, minutes=5)
        Ticket.objects.filter(pk=t4.pk).update(
            technician=users["tech_ahmed"], status=Ticket.Status.DONE, accepted_at=accepted_at,
            resolved_at=resolved_at, resolution_notes="Batterie remplacée, test de charge validé.",
        )
        TicketUpdate.objects.create(ticket=t4, author=users["tech_ahmed"], action=A.ACCEPTED, created_at=accepted_at)
        TicketUpdate.objects.create(ticket=t4, author=users["tech_ahmed"], action=A.DONE, created_at=resolved_at)

        # état des équipements = tickets non résolus
        for ticket in (t1, t2, t3):
            Equipment.objects.filter(pk=ticket.equipment_id).update(status=Equipment.Status.DOWN)

    # ----------------------------------------------------------- maintenances
    def _create_maintenances(self, eq):
        today = timezone.localdate()
        rows = [
            (eq["DEMO-009"], "Contrôle annuel autoclave", today - timedelta(days=3), 365, Maintenance.Status.PLANNED),
            (eq["DEMO-001"], "Vérification de calibration", today + timedelta(days=4), 90, Maintenance.Status.PLANNED),
            (eq["DEMO-008"], "Contrôle de sécurité électrique", today + timedelta(days=12), 180, Maintenance.Status.PLANNED),
            (eq["DEMO-015"], "Maintenance préventive générateur", today + timedelta(days=30), 90, Maintenance.Status.PLANNED),
            (eq["DEMO-005"], "Contrôle qualité échographe", today + timedelta(days=45), 180, Maintenance.Status.PLANNED),
            (eq["DEMO-004"], "Vérification des câbles ECG", today - timedelta(days=20), 60, Maintenance.Status.DONE),
        ]
        for equipment, title, due, interval, status in rows:
            Maintenance.objects.create(
                equipment=equipment, title=title, due_date=due, interval_days=interval,
                status=status, is_recurring=True,
            )